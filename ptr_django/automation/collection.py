"""운영자 요청 작업과 수집 전용 API. 기계는 미검수 자료만 등록한다."""

import base64
import hashlib
import json
import re
import secrets
import uuid
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from compliance.advertiser_policy import advertiser_write
from matching.directory_services import require_directory_manager
from matching.models import OperationLog

from .bundles import import_bundle, read_bundle, research_url
from .models import BrandSuggestion, CollectionBatch, CollectionJob, CollectorState
from .ppl_policy import POLICY_VERSION
from .ppl_policy import REASONS as FILTER_REASONS
from .research_defaults import RESEARCH_TERMS as TERMS

LEASE_SECONDS = 180
REASONS = {
    "",
    "budget_exhausted",
    "quotaExceeded",
    "dailyLimitExceeded",
    "network_error",
    "api_error",
    "keyInvalid",
    "accessNotConfigured",
    "forbidden",
    "authError",
    "insufficientPermissions",
    "company_pending",
    "worker_error",
    "operator_stopped",
    "policy_changed",
}


def require_manager(actor):
    require_directory_manager(actor)
    for permission in (
        "matching.add_advertisingcandidate",
        "advertiser_research.add_brandsuggestion",
        "advertiser_research.change_brandsuggestion",
    ):
        if not actor.has_perm(permission):
            raise PermissionDenied


def collector_readiness():
    state = CollectorState.objects.filter(pk=1).first()
    if not state or state.seen_at <= timezone.now() - timedelta(seconds=240):
        return False, "수집기의 준비 상태를 확인할 수 없습니다. 잠시 후 다시 확인해 주세요."
    if state.policy_version != POLICY_VERSION:
        return False, "수집기를 새 유료 PPL 판정 버전으로 갱신해 주세요."
    return True, ""


def supports_automatic(body):
    return (
        isinstance(body, dict)
        and body.get("automatic_ready") is True
        and type(body.get("video_links_version")) is int
        and body["video_links_version"] == 2
        and type(body.get("refresh_feed_version")) is int
        and body["refresh_feed_version"] == 1
    )


def report_capabilities(body):
    version = body.get("policy_version")
    if type(version) is not int or not 0 <= version <= 10000:
        raise ValidationError("수집기 준비 상태를 확인해 주세요.")
    CollectorState.objects.update_or_create(
        pk=1,
        defaults={
            "policy_version": version,
            "automatic_ready": supports_automatic(body),
            "seen_at": timezone.now(),
        },
    )


@advertiser_write()
def start_job(actor, days=30, terms=None, suggestion=None):
    require_manager(actor)
    if not settings.ADVERTISER_RESEARCH_ENABLED:
        raise ValidationError("운영 수집 기능이 비활성 상태입니다.")
    terms = TERMS if terms is None else terms
    if (
        type(days) is not int
        or not 1 <= days <= 90
        or not terms
        or not isinstance(terms, list)
        or any(t not in TERMS for t in terms)
    ):
        raise ValidationError("기간과 업종을 확인해 주세요.")
    options = {"days": days, "terms": list(dict.fromkeys(terms)), "policy_version": POLICY_VERSION}
    kind = "research"
    if suggestion:
        if not suggestion.research_website:
            raise ValidationError("보완 조사할 공식 사이트를 입력해 주세요.")
        research_url(suggestion.research_website)
        snapshot = getattr(suggestion.candidate, "research_snapshot", None)
        if not snapshot or snapshot.expires_at <= timezone.now():
            raise ValidationError("영상 원문을 먼저 갱신해 주세요.")
        kind, options = "enrich", {"suggestion_id": str(suggestion.pk)}
    if kind == "research":
        ready, reason = collector_readiness()
        if not ready:
            raise ValidationError(reason)
    try:
        with transaction.atomic():
            job = CollectionJob.objects.create(requested_by=actor, options=options, kind=kind)
            OperationLog.objects.create(
                actor=actor,
                action="광고주 수집 요청" if kind == "research" else "기업 보완 조사 요청",
            )
            return job
    except IntegrityError:
        raise ValidationError("이미 진행 중인 수집 또는 보완 작업이 있습니다.") from None


@transaction.atomic
@advertiser_write()
def control_job(actor, job_id, action):
    require_manager(actor)
    job = CollectionJob.objects.select_for_update().get(pk=job_id)
    if action == "stop":
        if job.status == "QUEUED":
            job.status, job.active_key = "STOPPED", None
        elif job.status == "RUNNING":
            job.stop_requested = True
        else:
            raise ValidationError("진행 중인 작업만 중단할 수 있습니다.")
    elif action == "resume":
        if not settings.ADVERTISER_RESEARCH_ENABLED or job.status not in {
            "PARTIAL",
            "STOPPED",
            "FAILED",
        }:
            raise ValidationError("이 작업은 이어갈 수 없습니다.")
        if job.kind == "research":
            if job.options.get("policy_version") != POLICY_VERSION:
                raise ValidationError(
                    "이전 수집 기준의 작업입니다. 새 유료 PPL 수집을 시작해 주세요."
                )
            ready, reason = collector_readiness()
            if not ready:
                raise ValidationError(reason)
        job.status, job.active_key = "QUEUED", 1
        job.stop_requested, job.reason = False, ""
        job.lease_token, job.lease_until = None, None
    else:
        raise ValidationError("지원하지 않는 작업입니다.")
    try:
        with transaction.atomic():
            job.save()
    except IntegrityError:
        raise ValidationError("다른 작업이 실행 중입니다.") from None
    OperationLog.objects.create(actor=actor, action="광고주 수집 " + action)
    return job


def public_job(job):
    return {
        "id": str(job.pk),
        "kind": job.kind,
        "options": job.options,
        "lease_token": str(job.lease_token),
        "checkpoint": job.checkpoint,
    }


@transaction.atomic
@advertiser_write()
def claim(automatic_capabilities=None):
    now = timezone.now()
    job = CollectionJob.objects.select_for_update(skip_locked=True).filter(active_key=1).first()
    if not job or job.status == "RUNNING" and job.lease_until and job.lease_until > now:
        return None
    if job.kind == "research" and job.options.get("policy_version") != POLICY_VERSION:
        job.status, job.reason, job.active_key = "FAILED", "policy_changed", None
        job.lease_token, job.lease_until = None, None
        job.save()
        return None
    if job.kind == "research" and not collector_readiness()[0]:
        return None
    if job.kind == "automatic":
        from .automatic_contract import VERSION
        from .automatic_services import enabled

        if (
            not supports_automatic(automatic_capabilities)
            or not enabled()
            or not CollectorState.objects.filter(
                pk=1, automatic_ready=True, seen_at__gt=now - timedelta(seconds=240)
            ).exists()
        ):
            return None
        if job.options.get("version") != VERSION:
            job.status, job.reason, job.active_key = "FAILED", "policy_changed", None
            job.save()
            return None
    try:
        require_manager(job.requested_by)
    except PermissionDenied:
        job.status, job.reason, job.active_key = "FAILED", "forbidden", None
        job.save()
        return None
    if job.stop_requested:
        job.status, job.active_key, job.reason = "STOPPED", None, "operator_stopped"
        job.save()
        return None
    if job.kind == "automatic":
        job.options.update(video_links_version=2, refresh_feed_version=1)
    job.status, job.lease_token = "RUNNING", uuid.uuid4()
    job.lease_until = now + timedelta(seconds=LEASE_SECONDS)
    job.save()
    value = public_job(job)
    if job.kind == "enrich":
        suggestion = BrandSuggestion.objects.select_related(
            "candidate", "candidate__research_snapshot"
        ).get(pk=job.options["suggestion_id"])
        snapshot = suggestion.candidate.research_snapshot
        if snapshot.expires_at <= now:
            job.status, job.reason, job.active_key = "FAILED", "company_pending", None
            job.save()
            return None
        proposed = dict(suggestion.proposed)
        proposed.update(
            id=str(suggestion.pk),
            video_id=suggestion.candidate.video_id,
            brand=suggestion.brand,
            kind=suggestion.kind,
            status="NEW",
            evidence={
                "url": suggestion.candidate.url,
                "excerpt": "",
                "checked_at": snapshot.fetched_at.isoformat(),
            },
        )
        proposed.setdefault("company", {})
        proposed.setdefault("sources", [])
        value["enrichment"] = {
            "version": 1,
            "suggestions": [
                {
                    "candidate": snapshot.payload,
                    "suggestion": proposed,
                    "website": suggestion.research_website,
                }
            ],
        }
    return value


def owned_job(body):
    job = CollectionJob.objects.select_for_update().get(pk=body["job_id"])
    if (
        job.status != "RUNNING"
        or str(job.lease_token) != body["lease_token"]
        or not job.lease_until
        or job.lease_until <= timezone.now()
    ):
        raise ValidationError("작업 점유가 만료되었습니다.")
    require_manager(job.requested_by)
    if job.kind == "automatic":
        from .automatic_services import enabled

        if not enabled():
            raise ValidationError("자동 수집이 중지되었습니다.")
    return job


def clean_stats(value):
    allowed = {
        "search_calls",
        "api_calls",
        "videos",
        "created",
        "updated",
        "jobs",
        "finished_jobs",
        "channels",
        "ppl_videos",
        "llm_calls",
        "llm_search_calls",
        "completed",
        "held",
        *("rejected_" + reason for reason in FILTER_REASONS),
    }
    if not isinstance(value, dict) or any(
        k not in allowed or type(v) is not int or not 0 <= v <= 1000000 for k, v in value.items()
    ):
        raise ValidationError("진행 정보 형식을 확인해 주세요.")
    return value


@csrf_exempt
def internal_view(request, operation):
    if operation not in {
        "ready",
        "claim",
        "heartbeat",
        "batches",
        "automatic-results",
        "refresh-videos",
        "finish",
    }:
        return JsonResponse({"error": "not_found"}, status=404)
    token = settings.ADVERTISER_RESEARCH_TOKEN
    if not settings.ADVERTISER_RESEARCH_ENABLED or len(token) < 32:
        return JsonResponse({"error": "disabled"}, status=404)
    if request.method != "POST":
        return JsonResponse({"error": "method"}, status=405)
    if not secrets.compare_digest(request.headers.get("Authorization", ""), "Bearer " + token):
        return JsonResponse({"error": "unauthorized"}, status=403)
    try:
        raw_body = request.read(15 * 1024 * 1024 + 1)
        if len(raw_body) > 15 * 1024 * 1024:
            raise ValidationError("요청이 너무 큽니다.")
        body = json.loads(raw_body)
        if not isinstance(body, dict):
            raise ValidationError("형식을 확인해 주세요.")
        if operation == "ready":
            if body:
                report_capabilities(body)
            return JsonResponse({"ready": True})
        if operation == "claim":
            report_capabilities(body)
            import io

            from django.core.cache import cache
            from django.core.management import call_command

            if cache.add("automatic-ppl:expiry", True, timeout=3600):
                call_command("expire_advertiser_research", stdout=io.StringIO())
            from .automatic_services import schedule_if_due

            schedule_if_due()
            value = claim(body)
            return JsonResponse(value or {}, status=200 if value else 204)
        with advertiser_write():
            job = owned_job(body)
            if operation == "refresh-videos":
                if job.kind != "automatic":
                    raise ValidationError("자동 갱신 작업을 확인해 주세요.")
                cursor = body.get("cursor", "")
                if (
                    not isinstance(cursor, str)
                    or cursor
                    and not re.fullmatch(r"[A-Za-z0-9_-]{11}", cursor)
                ):
                    raise ValidationError("갱신 커서를 확인해 주세요.")
                from matching.models import AdvertisingCandidate

                query = AdvertisingCandidate.objects.filter(automatic_observation__isnull=False)
                if cursor:
                    query = query.filter(video_id__gt=cursor)
                ids = list(query.order_by("video_id").values_list("video_id", flat=True)[:51])
                return JsonResponse(
                    {"video_ids": ids[:50], "next_cursor": ids[49] if len(ids) > 50 else ""}
                )
            if operation == "automatic-results":
                from .automatic_services import ingest

                return JsonResponse(ingest(job, body))
            if operation == "heartbeat":
                report_capabilities(body)
                checkpoint = body.get("checkpoint", job.checkpoint)
                if not isinstance(checkpoint, dict) or set(checkpoint) - {"run_id"}:
                    raise ValidationError("체크포인트 형식을 확인해 주세요.")
                if checkpoint:
                    if not isinstance(checkpoint.get("run_id"), str):
                        raise ValidationError("체크포인트 형식을 확인해 주세요.")
                    uuid.UUID(checkpoint["run_id"])
                job.checkpoint = checkpoint
                job.stats = {**job.stats, **clean_stats(body.get("stats", {}))}
                job.lease_until = timezone.now() + timedelta(seconds=LEASE_SECONDS)
                job.save()
                return JsonResponse({"stop": job.stop_requested})
            if operation == "batches":
                if job.kind == "research" and (
                    job.options.get("policy_version") != POLICY_VERSION
                    or body.get("policy_version") != POLICY_VERSION
                    or not collector_readiness()[0]
                ):
                    raise ValidationError("수집 판정 버전이 다릅니다.")
                key = uuid.UUID(body["key"])
                raw = base64.b64decode(body["bundle"], validate=True)
                digest = hashlib.sha256(raw).hexdigest()
                if digest != body["digest"]:
                    raise ValidationError("해시를 확인해 주세요.")
                prior = CollectionBatch.objects.filter(job=job, key=key).first()
                if prior:
                    if prior.digest != digest:
                        raise ValidationError("같은 배치의 내용이 달라졌습니다.")
                    return JsonResponse(prior.counts)
                data = read_bundle(raw)
                counts = import_bundle(job.requested_by, data, automatic=True, collection_job=job)
                CollectionBatch.objects.create(job=job, key=key, digest=digest, counts=counts)
                job.stats = {
                    **job.stats,
                    **{
                        "created": job.stats.get("created", 0) + counts["created"],
                        "updated": job.stats.get("updated", 0) + counts["updated"],
                    },
                }
                job.save(update_fields=["stats", "updated_at"])
                return JsonResponse(counts)
            if operation == "finish":
                status = "STOPPED" if job.stop_requested else body["status"]
                if (
                    status not in {"PARTIAL", "COMPLETE", "STOPPED", "FAILED"}
                    or body.get("reason", "") not in REASONS
                ):
                    raise ValidationError("종료 정보 형식을 확인해 주세요.")
                job.status, job.active_key, job.reason = status, None, body.get("reason", "")
                job.lease_token, job.lease_until = None, None
                job.stats = {**job.stats, **clean_stats(body.get("stats", {}))}
                job.save()
                return JsonResponse({"status": job.status})
        return JsonResponse({"error": "operation"}, status=404)
    except PermissionDenied:
        return JsonResponse({"error": "forbidden"}, status=403)
    except (
        ValidationError,
        ValueError,
        TypeError,
        KeyError,
        CollectionJob.DoesNotExist,
        IntegrityError,
    ):
        return JsonResponse({"error": "invalid_or_expired"}, status=409)
