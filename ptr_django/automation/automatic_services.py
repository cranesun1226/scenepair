"""기계 판정의 서버 검증·기업 누적·공개. 사람 검수 필드를 기계로 채우지 않는다."""

import base64
import re
import uuid
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from compliance.advertiser_policy import advertiser_write
from matching.directory_services import transition_entries
from matching.directory_validation import company_dedup_key
from matching.logo_integrity import validate_stored_logo
from matching.models import (
    AdvertisingCandidate,
    CompanyAdvertisingEvidence,
    CompanyDirectoryEntry,
    CompanyDirectoryLogo,
    OperationLog,
)

from .automatic_contract import (
    MODEL,
    VERSION,
    brand_identity_matches,
    canonical,
    clean_keywords,
    company_source_identity,
    fingerprint,
    identity,
    korean_video,
    legal_name_variants,
    official_host_matches,
    relationship_attributes,
    valid_video,
    validate_relations,
)
from .bundles import parsed_time, research_url
from .collection import require_manager
from .models import (
    AutomaticBrand,
    AutomaticDecision,
    AutomaticEvidence,
    AutomaticObservation,
    AutomaticSchedule,
    CollectionBatch,
    CollectionJob,
    CollectorState,
    VideoSnapshot,
)


def enabled():
    return settings.ADVERTISER_AUTOMATIC_ENABLED


@transaction.atomic
def schedule_if_due():
    if not enabled():
        return
    state = CollectorState.objects.filter(
        pk=1, automatic_ready=True, seen_at__gt=timezone.now() - timedelta(seconds=240)
    ).first()
    if not state:
        return
    schedule, _ = AutomaticSchedule.objects.get_or_create(pk=1)
    schedule = AutomaticSchedule.objects.select_for_update().get(pk=schedule.pk)
    now = timezone.now()
    if schedule.next_run_at > now or CollectionJob.objects.filter(active_key=1).exists():
        return
    actor = get_user_model().objects.filter(pk=settings.ADVERTISER_AUTOMATIC_ACTOR_ID).first()
    if actor is None:
        return
    require_manager(actor)
    # 부분 수집은 같은 체크포인트로 재개하며 새 영상 구간은 worker가 우선 추가한다.
    prior = CollectionJob.objects.filter(kind="automatic").order_by("-created_at").first()
    if (
        prior
        and prior.status == "FAILED"
        and prior.reason
        in {
            "keyInvalid",
            "accessNotConfigured",
            "forbidden",
            "authError",
            "insufficientPermissions",
        }
    ):
        return
    checkpoint = prior.checkpoint if prior and prior.status in {"PARTIAL", "FAILED"} else {}
    options = {
        "version": VERSION,
        "video_links_version": 2,
        "refresh_feed_version": 1,
        "days": settings.ADVERTISER_AUTOMATIC_LOOKBACK_DAYS,
        "min_views": settings.ADVERTISER_AUTOMATIC_MIN_VIEWS,
        "target_language": settings.ADVERTISER_AUTOMATIC_TARGET_LANGUAGE,
    }
    CollectionJob.objects.create(
        requested_by=actor, kind="automatic", options=options, checkpoint=checkpoint
    )
    schedule.next_run_at = now + timedelta(hours=1)
    schedule.last_started_at = now
    schedule.save()


def validate_company(brand, result):
    if not isinstance(result, dict):
        raise ValidationError("기업 조사 형식을 확인해 주세요.")
    for key, limit in (
        ("legal_name", 120),
        ("website", 1000),
        ("source_url", 1000),
        ("brand_excerpt", 1000),
        ("legal_excerpt", 1000),
        ("proof_text", 40000),
    ):
        if not isinstance(result.get(key), str) or not 0 < len(result[key]) <= limit:
            raise ValidationError("기업 공식 근거가 부족합니다.")
    research_url(result["website"])
    research_url(result["source_url"])

    if not official_host_matches(result["source_url"], result["website"]):
        raise ValidationError("공식 도메인 관계를 확인해 주세요.")
    proof = canonical(result["proof_text"])
    if (
        any(canonical(result[k]) not in proof for k in ("brand_excerpt", "legal_excerpt"))
        or not brand_identity_matches(brand, result)
        or canonical(result["legal_name"]) not in canonical(result["legal_excerpt"])
    ):
        raise ValidationError("기업 원문과 제안이 일치하지 않습니다.")
    checked = parsed_time(result["checked_at"])
    if checked <= timezone.now() - timedelta(days=30):
        raise ValidationError("기업 원문이 만료되었습니다.")
    return checked


@transaction.atomic
@advertiser_write()
def ingest(job, body):
    if not enabled() or job.kind != "automatic" or job.options.get("version") != VERSION:
        raise ValidationError("자동 조사 기능이 비활성 상태입니다.")
    require_manager(job.requested_by)
    payload = body["result"]
    if (
        not isinstance(payload, dict)
        or payload.get("version") != VERSION
        or payload.get("model") != MODEL
    ):
        raise ValidationError("자동 판정 계약이 다릅니다.")
    digest = fingerprint(payload)
    key = uuid.UUID(body["key"])
    receipt = CollectionBatch.objects.filter(job=job, key=key).first()
    if receipt:
        if receipt.digest != digest:
            raise ValidationError("재전송 내용이 다릅니다.")
        return receipt.counts
    record = payload["record"]
    if (
        not isinstance(record, dict)
        or not isinstance(record.get("video_id"), str)
        or not re.fullmatch(r"[A-Za-z0-9_-]{11}", record["video_id"])
        or record.get("url") != "https://www.youtube.com/watch?v=" + record["video_id"]
    ):
        raise ValidationError("영상 식별자가 올바르지 않습니다.")
    refresh = AdvertisingCandidate.objects.filter(video_id=record["video_id"]).exists()
    if not valid_video(record) and not refresh:
        raise ValidationError("영상 표시·조회수를 확인해 주세요.")
    for field, limit in (
        ("title", 300),
        ("description", 10000),
        ("channel_name", 200),
        ("channel_id", 64),
    ):
        if not isinstance(record.get(field, ""), str) or len(record.get(field, "")) > limit:
            raise ValidationError("영상 원문 크기를 확인해 주세요.")
    fetched = parsed_time(record["fetched_at"])
    if fetched <= timezone.now() - timedelta(days=30):
        raise ValidationError("영상 원문이 만료되었습니다.")
    sources = record.get("supplemental_sources", [])
    if not isinstance(sources, list) or len(sources) > 4:
        raise ValidationError("보완 원문 크기를 확인해 주세요.")
    from .automatic_contract import relation_source

    for index, source in enumerate(sources):
        if (
            not isinstance(source, dict)
            or relation_source(record, str(source.get("kind")) + ":" + str(index)) is None
        ):
            raise ValidationError("보완 원문 출처를 확인해 주세요.")
    if "video_links" in record:
        from .video_link_contract import checked_link

        if (
            job.options.get("video_links_version") not in {1, 2}
            or not isinstance(record["video_links"], list)
            or len(record["video_links"]) > 6
        ):
            raise ValidationError("영상 연결 계약이 다릅니다.")
        try:
            for index in range(len(record["video_links"])):
                if (
                    record["video_links"][index].get("link_basis") == "VIDEO_FLAG_PROMOTION"
                    and job.options.get("video_links_version") != 2
                ):
                    raise ValueError("unsupported_promotion_contract")
                checked_link(record, index)
        except (ValueError, TypeError, KeyError, AttributeError):
            raise ValidationError("영상 연결 원문이 일치하지 않습니다.") from None
    relations = payload.get("relations", [])
    if not isinstance(relations, list) or not valid_video(record) and relations:
        raise ValidationError("유효하지 않은 영상에 광고주를 연결할 수 없습니다.")
    try:
        validate_relations(record, [r["relation"] for r in relations])
    except (ValueError, KeyError, TypeError):
        raise ValidationError("광고 관계 원문이 일치하지 않습니다.") from None
    if len(relations) > 10:
        raise ValidationError("광고 관계가 너무 많습니다.")
    candidate, created = AdvertisingCandidate.objects.get_or_create(
        video_id=record["video_id"],
        defaults={"url": record["url"], "imported_by": job.requested_by},
    )
    candidate = AdvertisingCandidate.objects.select_for_update().get(pk=candidate.pk)
    old = VideoSnapshot.objects.filter(candidate=candidate).first()
    if old and old.fetched_at > fetched:
        counts = {"preserved": 1}
        CollectionBatch.objects.create(job=job, key=key, digest=digest, counts=counts)
        return counts
    expires = fetched + timedelta(days=30)
    # 사람이 편집한 값은 보존하고 기계 관측과 API 원문을 갱신한다.
    machine_owned = created or bool(
        old and old.automatic_created and hasattr(candidate, "automatic_observation")
    )
    if machine_owned and candidate.status == AdvertisingCandidate.Status.NEW:
        for field in ("title", "channel_name", "published_on"):
            setattr(
                candidate, field, record.get(field) or (None if field == "published_on" else "")
            )
    candidate.collected_at = fetched
    candidate.full_clean()
    candidate.save()
    VideoSnapshot.objects.update_or_create(
        candidate=candidate,
        defaults={
            "channel_id": record.get("channel_id", ""),
            "paid_promotion": record.get("paid_promotion"),
            "fetched_at": fetched,
            "expires_at": expires,
            "available": record.get("available", False),
            "payload": record,
            "automatic_created": machine_owned,
            "collection_job": job,
        },
    )
    AutomaticEvidence.objects.filter(candidate=candidate).update(active=False)
    completed = 0
    for item in relations:
        relation, result = item["relation"], item.get("company")
        if (
            candidate.status == AdvertisingCandidate.Status.IGNORED
            or relation["kind"] not in {"PAID", "AD_LINK"}
            or not result
            or record.get("views", 0) < job.options["min_views"]
            or job.options.get("target_language", "ko") == "ko"
            and not korean_video(record)
        ):
            continue
        checked = validate_company(relation["brand"], result)
        logo = result.get("logo", {})
        if not item.get("logo_base64"):
            continue
        content = base64.b64decode(item["logo_base64"], validate=True)
        validate_stored_logo(content)
        research_url(logo["url"])
        research_url(logo["source_url"])
        company_key = identity(result["legal_name"], result["website"])
        brand_key = fingerprint([company_key, canonical(relation["brand"])])
        brand = AutomaticBrand.objects.select_for_update().filter(identity_key=brand_key).first()
        if brand:
            entry = CompanyDirectoryEntry.objects.select_for_update().get(pk=brand.company_id)
        else:
            dedup = company_dedup_key(result["legal_name"], result["website"])
            entry = (
                CompanyDirectoryEntry.objects.select_for_update().filter(dedup_key=dedup).first()
            )
            if entry is None:
                source_key = company_source_identity(result)
                # 경로가 다른 공유 입점자를 host만으로 합치지 않는다. 새 승인·조회가
                # 아니라 이미 검증·저장한 동일 운영 법인 출처로 재사용 여부만 판단한다.
                names = Q()
                for variant in legal_name_variants(result["legal_name"]):
                    names |= Q(name__iexact=variant)
                for existing in (
                    CompanyDirectoryEntry.objects.select_for_update()
                    .filter(names)
                    .order_by("created_at", "pk")
                ):
                    if (
                        identity(existing.name, existing.website) == company_key
                        or source_key
                        and any(
                            company_source_identity(peer.payload) == source_key
                            for peer in existing.automatic_brands.filter(
                                expires_at__gt=timezone.now()
                            )
                        )
                    ):
                        entry = existing
                        break
            if entry is None:
                entry = CompanyDirectoryEntry(
                    name=result["legal_name"],
                    website=result["website"],
                    created_by=job.requested_by,
                    updated_by=job.requested_by,
                )
                entry.full_clean()
                entry.save()
        brand, _ = AutomaticBrand.objects.update_or_create(
            identity_key=brand_key,
            defaults={
                "brand": relation["brand"],
                "company": entry,
                "website": result["website"],
                "payload": result,
                "logo": content,
                "verified_at": checked,
                "expires_at": checked + timedelta(days=30),
            },
        )
        previous = AutomaticEvidence.objects.filter(candidate=candidate, brand=brand).first()
        evidence = (
            previous.evidence
            if previous
            else CompanyAdvertisingEvidence(
                entry=entry, candidate=candidate, url=candidate.url, source="YOUTUBE"
            )
        )
        evidence.title, evidence.channel_name, evidence.published_on = (
            record.get("title", ""),
            record.get("channel_name", ""),
            record.get("published_on") or None,
        )
        evidence.checked_on = fetched.date()
        evidence.full_clean()
        evidence.save()
        defaults = {
            "evidence": evidence,
            "product": relation["product"],
            "excerpt": relation["excerpt"],
            "verified_at": fetched,
            "expires_at": expires,
            "active": relation["kind"] in {"PAID", "AD_LINK"},
        }
        # 선택 필드다. 보내지 않은 수집기(이전 슬롯·키워드 이전 캐시)는 저장된 키워드를 지우지 않고,
        # 형식이 다르면 비워 두며 근거 저장은 막지 않는다.
        if "keywords" in item:
            defaults["keywords"] = clean_keywords(item["keywords"], relation["brand"])
        AutomaticEvidence.objects.update_or_create(
            candidate=candidate, brand=brand, defaults=defaults
        )
        if (relation["kind"] in {"PAID", "AD_LINK"}) and not CompanyDirectoryLogo.objects.filter(
            entry=entry
        ).exists():
            CompanyDirectoryLogo.objects.create(entry=entry, content=content)
        if (
            relation["kind"] in {"PAID", "AD_LINK"}
            and settings.ADVERTISER_AUTOMATIC_PUBLISH_ENABLED
            and entry.status == "DRAFT"
            and not hasattr(entry, "official_source_candidate")
        ):
            transition_entries(
                job.requested_by,
                CompanyDirectoryEntry.objects.filter(pk=entry.pk),
                "publish",
                reason="자동 PPL 공식 근거·로고 검증",
            )
        completed += int(relation["kind"] in {"PAID", "AD_LINK"})
    reason = payload.get("reason", "")
    if not isinstance(reason, str) or len(reason) > 64:
        raise ValidationError("자동 보류 사유가 올바르지 않습니다.")
    # 검증된 AD_LINK도 광고 근거다. 구 수집기의 관계 보류 표시는 완료 결과에서
    # 제거하되 실제 기업 조사 오류는 보존한다.
    if completed and reason in {"relationship_unconfirmed", "relationship_review_required"}:
        reason = ""
    elif not completed and reason in {
        "",
        "relationship_unconfirmed",
        "relationship_review_required",
    }:
        if any(r["relation"]["kind"] in {"PAID", "AD_LINK"} for r in relations):
            reason = "company_verification_incomplete"
    if candidate.status == AdvertisingCandidate.Status.IGNORED:
        reason = "operator_ignored"
    state = "VERIFIED" if completed else "HELD"
    clean_payload = {
        **payload,
        "relations": [
            {
                **{k: v for k, v in r.items() if k not in {"logo_base64", "relationship"}},
                "relationship": relationship_attributes(r["relation"]["kind"]),
            }
            for r in relations
        ],
    }
    AutomaticObservation.objects.update_or_create(
        candidate=candidate,
        defaults={
            "state": state,
            "reason": reason,
            "digest": digest,
            "payload": clean_payload,
            "checked_at": fetched,
            "expires_at": expires,
        },
    )
    OperationLog.objects.create(
        actor=job.requested_by,
        action="자동 PPL 판정",
        reason=f"v{VERSION} · {state} · {completed}건",
    )
    counts = {"completed": completed, "held": int(not completed)}
    receipt = CollectionBatch.objects.create(job=job, key=key, digest=digest, counts=counts)
    AutomaticDecision.objects.create(
        receipt=receipt, candidate=candidate, state=state, reason=reason, checked_at=fetched
    )
    return counts
