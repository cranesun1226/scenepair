"""운영자의 사전 점검과 동일 지문 확인 후 미검수 자동 후보만 정리한다."""

import hashlib
import json
from collections import Counter

from django.contrib.admin.models import LogEntry
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Max

from matching.models import AdvertisingCandidate, OperationLog

from .collection import require_manager
from .models import BrandSuggestion, CollectionJob
from .ppl_policy import POLICY_VERSION, classify


def candidate_protected(candidate):
    if (
        candidate.status != "NEW"
        or candidate.estimated_advertisers
        or candidate.excerpt
        or candidate.evidence.exists()
    ):
        return True
    snapshot = getattr(candidate, "research_snapshot", None)
    if snapshot and snapshot.payload:
        for field in ("title", "channel_name", "published_on"):
            actual = getattr(candidate, field)
            actual = actual.isoformat() if field == "published_on" and actual else actual or ""
            if actual != (snapshot.payload.get(field) or ""):
                return True
    rows = list(candidate.brand_suggestions.all())
    for row in rows:
        if (
            row.reviewed_at
            or row.reviewed_by_id
            or row.company_id
            or row.status in {"CONFIRMED", "IGNORED"}
        ):
            return True
        if any(
            getattr(row, key)
            for key in (
                "evidence_excerpt",
                "timestamp_seconds",
                "product",
                "research_website",
                "legal_name",
                "business_contact",
                "company_products",
                "review_note",
                "company_verified_source",
                "company_verified_excerpt",
                "logo_usage_confirmed",
            )
        ):
            return True
    types = ContentType.objects.get_for_models(AdvertisingCandidate, BrandSuggestion)
    return (
        LogEntry.objects.filter(
            content_type=types[AdvertisingCandidate], object_id=str(candidate.pk)
        ).exists()
        or LogEntry.objects.filter(
            content_type=types[BrandSuggestion], object_id__in=[str(row.pk) for row in rows]
        ).exists()
    )


def legacy_origin(candidate, snapshot, job, end):
    if (
        not job
        or not end
        or candidate.imported_by_id != job.requested_by_id
        or not job.created_at <= candidate.created_at <= end
    ):
        return False
    payload = snapshot.payload
    routes = payload.get("discovery_details", [])
    return (
        payload.get("candidate_exported") is True
        and isinstance(routes, list)
        and bool(routes)
        and all(
            isinstance(route, dict) and route.get("stage") in {"search", "channel"}
            for route in routes
        )
    )


@transaction.atomic
def clean_candidates(actor, *, legacy_job=None, apply=False, expected_digest=None):
    require_manager(actor)
    job = CollectionJob.objects.get(pk=legacy_job) if legacy_job else None
    end = job.collectionbatch_set.aggregate(end=Max("received_at"))["end"] if job else None
    if job and (job.kind != "research" or not end):
        raise ValidationError("자동 배치 수신 기록이 있는 수집 작업만 지정할 수 있습니다.")
    if (
        job
        and OperationLog.objects.filter(
            actor_id=job.requested_by_id,
            created_at__gte=job.created_at,
            created_at__lte=end,
            action__contains="가져오기",
        ).exists()
    ):
        raise ValidationError(
            "같은 기간의 수동 가져오기가 있어 구버전 자동 출처를 확정할 수 없습니다."
        )
    report, fingerprint, decisions = Counter(), hashlib.sha256(), []
    fingerprint.update(f"{POLICY_VERSION}:{job.pk if job else ''}".encode())
    candidates = AdvertisingCandidate.objects.order_by("pk")
    if apply:
        candidates = candidates.select_for_update()
    for candidate in candidates:
        snapshot = getattr(candidate, "research_snapshot", None)
        rows = list(candidate.brand_suggestions.order_by("pk"))
        if apply:
            # 검수 서비스와 같은 후보 -> 제안 순서로 잠근다.
            rows = list(
                BrandSuggestion.objects.select_for_update()
                .filter(candidate=candidate)
                .order_by("pk")
            )
        origin = bool(
            snapshot
            and (snapshot.automatic_created or legacy_origin(candidate, snapshot, job, end))
        )
        protected = candidate_protected(candidate)
        decision = (
            classify(snapshot.payload)
            if snapshot
            else {"allowed": False, "reason": "no_disclosure"}
        )
        action = (
            "protected"
            if protected or not origin
            else "kept_paid"
            if decision["allowed"]
            else "removed"
        )
        report[action] += 1
        if action == "removed":
            report["reason_" + decision["reason"]] += 1
        fingerprint.update(
            json.dumps(
                {
                    "candidate": str(candidate.pk),
                    "fields": {
                        key: str(getattr(candidate, key))
                        for key in (
                            "title",
                            "channel_name",
                            "published_on",
                            "status",
                            "estimated_advertisers",
                            "excerpt",
                        )
                    },
                    "action": action,
                    "snapshot": snapshot.payload if snapshot else None,
                    "rows": [
                        {
                            key: str(getattr(row, key))
                            for key in (
                                "pk",
                                "revision",
                                "reviewed_at",
                                "brand",
                                "kind",
                                "status",
                                "company_id",
                            )
                        }
                        for row in rows
                    ],
                },
                sort_keys=True,
            ).encode()
        )
        decisions.append((candidate, snapshot, rows, action, decision))
    digest = fingerprint.hexdigest()
    result = {"policy_version": POLICY_VERSION, **dict(report), "digest": digest, "applied": apply}
    if not apply:
        return result
    if not expected_digest or expected_digest != digest:
        raise ValidationError("후보 상태가 변경되었습니다. 사전 점검을 다시 실행해 주세요.")
    for candidate, snapshot, rows, action, decision in decisions:
        if action == "removed":
            candidate.delete()
        elif action == "kept_paid":
            snapshot.automatic_created = True
            if not snapshot.collection_job_id and job:
                snapshot.collection_job = job
            snapshot.save(update_fields=["automatic_created", "collection_job"])
            for row in rows:
                proof = next(
                    (proof for proof in decision["disclosures"] if proof["brand"] == row.brand),
                    decision["disclosures"][0],
                )
                row.kind = "PAID"
                if not row.brand and len(decision["disclosures"]) == 1:
                    row.brand = proof["brand"]
                row.proposed = {
                    **row.proposed,
                    "evidence": {
                        "url": candidate.url,
                        "checked_at": snapshot.fetched_at.isoformat(),
                        "policy_version": POLICY_VERSION,
                        **{key: proof[key] for key in ("source_field", "excerpt", "offset")},
                    },
                }
                row.revision += 1
                row.save(update_fields=["brand", "kind", "proposed", "revision"])
    OperationLog.objects.create(
        actor=actor,
        action=f"유료 PPL 미검수 정리: 삭제 {report['removed']}개, 유지 {report['kept_paid']}개, 보호 {report['protected']}개",
    )
    return result
