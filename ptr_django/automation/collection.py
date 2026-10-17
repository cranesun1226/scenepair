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

from .models import CollectionBatch, CollectionJob, CollectorState
from .ppl_policy import POLICY_VERSION
from .ppl_policy import REASONS as FILTER_REASONS

LEASE_SECONDS = 180
REASONS = {
    "",
    "budget_exhausted",
    "llm_rate_limited",
    "llm_quota_exceeded",
    "llm_auth_failed",
    "llm_model_unavailable",
    "llm_not_configured",
    "analysis_pending",
    "quotaExceeded",
    "dailyLimitExceeded",
    "network_error",
    "circuit_open",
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
    "retired_workflow",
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
        and type(body.get("advertiser_identity_version")) is int
        and body["advertiser_identity_version"] == 2
        and type(body.get("refresh_feed_version")) is int
        and body["refresh_feed_version"] == 1
        and type(body.get("paid_discovery_version")) is int
        and body["paid_discovery_version"] == 1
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


MANUAL_RETIRED = "기업 웹 보완 조사와 키워드 수동 수집은 종료되었습니다. 영상 원문 자동 수집 결과를 사용해 주세요."


def start_job(actor, suggestion=None):
    require_manager(actor)
    raise ValidationError(MANUAL_RETIRED)


@transaction.atomic
@advertiser_write()
def control_job(actor, job_id, action):
    require_manager(actor)
    job = CollectionJob.objects.select_for_update().get(pk=job_id)
    if action == "stop":
        if job.status == "QUEUED":
            job.status, job.active_key, job.reason = "STOPPED", None, "operator_stopped"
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
        if job.kind != "automatic":
            raise ValidationError(MANUAL_RETIRED)
        job.status, job.active_key = "QUEUED", 1
        job.stop_requested, job.reason = False, ""
        job.lease_token, job.lease_until = None, None
    elif action in {"pause_analysis", "resume_analysis"}:
        if job.kind != "automatic" or job.status not in {"QUEUED", "RUNNING"}:
            raise ValidationError("진행 중인 자동 분석 작업만 변경할 수 있습니다.")
        job.options = {
            **job.options,
            "analysis_paused": action == "pause_analysis",
            "analysis_control_id": str(uuid.uuid4()),
        }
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
        "options": {**job.options, "publication_status_version": 1}
        if job.kind == "automatic"
        else job.options,
        "lease_token": str(job.lease_token),
        "checkpoint": job.checkpoint,
        "stats": job.stats,
    }


@transaction.atomic
@advertiser_write()
def claim(automatic_capabilities=None):
    now = timezone.now()
    job = CollectionJob.objects.select_for_update(skip_locked=True).filter(active_key=1).first()
    if not job:
        return None
    if job.kind != "automatic":
        job.status, job.reason, job.active_key = "STOPPED", "retired_workflow", None
        job.lease_token, job.lease_until = None, None
        job.save()
        OperationLog.objects.create(
            actor=job.requested_by,
            action="수집 작업 종료",
            reason="기업 웹 조사·키워드 수동 수집 종료",
        )
        return None
    if job.status == "RUNNING" and job.lease_until and job.lease_until > now:
        return None
    if job.kind == "automatic":
        from .automatic_services import enabled
        from .youtube_advertiser_contract import VERSION

        if (
            not supports_automatic(automatic_capabilities)
            or not enabled()
            or not CollectorState.objects.filter(
                pk=1, automatic_ready=True, seen_at__gt=now - timedelta(seconds=240)
            ).exists()
        ):
            return None
        if job.options.get("version") not in {1, VERSION}:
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
    job.options.update(version=VERSION, advertiser_identity_version=VERSION, refresh_feed_version=1)
    if job.kind == "automatic":
        job.options.pop("channel_discovery_version", None)
        job.options["paid_discovery_version"] = 1
        job.options["source_collection_version"] = 2
        job.options["title_source_version"] = 1
    job.status, job.lease_token = "RUNNING", uuid.uuid4()
    job.lease_until = now + timedelta(seconds=LEASE_SECONDS)
    job.save()
    return public_job(job)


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
        "advertisers",
        "partial",
        "analysis_failed",
        "analysis_retrying",
        "discovered",
        "analysis_pending",
        "analysis_concurrency",
        "analysis_inflight",
        "analysis_peak_inflight",
        "batch_pending",
        "batch_submitted",
        "batch_completed",
        "batch_failed",
        "llm_input_tokens",
        "llm_output_tokens",
        "web_search_calls",
        "llm_failed_calls",
        "llm_initial_calls",
        "llm_repair_calls",
        "llm_cache_hits",
        "analysis_limited",
        "llm_cached_tokens",
        "llm_cache_write_tokens",
        "llm_reasoning_tokens",
        "llm_usage_unknown",
        "discovery_steps",
        "uploads_candidates",
        "uploads_detail_cache_hits",
        "uploads_pages",
        "uploads_channels",
        "channel_seed_inflight",
        "channel_seed_completed",
        "channel_search_results",
        "uploads_backfill_completed",
        "uploads_backfill_pending",
        "transcript_calls",
        *("rejected_" + reason for reason in FILTER_REASONS),
    }
    if not isinstance(value, dict) or any(
        k not in allowed or type(v) is not int or v < 0 for k, v in value.items()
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
        "publication-status",
        "channel-candidates",
        "discovered-channels",
        "channel-progress",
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
            if operation == "publication-status":
                ids = body.get("video_ids")
                if (
                    job.kind != "automatic"
                    or not isinstance(ids, list)
                    or not 1 <= len(ids) <= 500
                    or any(
                        not isinstance(v, str) or not re.fullmatch(r"[A-Za-z0-9_-]{11}", v)
                        for v in ids
                    )
                ):
                    raise ValidationError("공개 확인 영상 식별자를 확인해 주세요.")
                from matching.advertisers import visible_advertisers, visible_ppl_q
                from matching.models import CompanyAdvertisingEvidence

                public_ids = list(
                    CompanyAdvertisingEvidence.objects.filter(
                        visible_ppl_q(prefix=""),
                        candidate__video_id__in=ids,
                        entry_id__in=visible_advertisers().values("pk"),
                    )
                    .values_list("candidate__video_id", flat=True)
                    .distinct()
                )
                return JsonResponse({"public_video_ids": public_ids})
            if operation in {"channel-candidates", "discovered-channels", "channel-progress"}:
                if job.kind != "automatic":
                    raise ValidationError("자동 채널 수집 작업을 확인해 주세요.")
                from .channel_candidates import claim_channels, complete_channel, register

                if operation == "channel-candidates":
                    from .models import YouTubeChannelCandidate

                    channels = claim_channels(body.get("limit", 50), body.get("exclude", []))
                    pending = (
                        YouTubeChannelCandidate.objects.filter(
                            language_hint__in=("ko", "unknown"),
                            last_backfill_at__isnull=True,
                        )
                        .exclude(status="UNAVAILABLE")
                        .exists()
                    )
                    return JsonResponse({"channels": channels, "backfill_pending": pending})
                if operation == "discovered-channels":
                    return JsonResponse(
                        {"accepted": register(body.get("channels"), "youtube-search", limit=50)}
                    )
                return JsonResponse({"updated": complete_channel(body)})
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
                selective = body.get("selection_version") == 2
                if selective:
                    from django.db.models import Exists, OuterRef, Q

                    from .models import AutomaticEvidence

                    now = timezone.now()
                    positive = (
                        AutomaticEvidence.objects.filter(
                            candidate_id=OuterRef("pk"),
                            expires_at__gte=now - timedelta(days=7),
                        )
                        .filter(Q(active=True) | Q(expires_at__lte=now))
                        .filter(
                            Q(
                                evidence__published_on__gte=timezone.localdate()
                                - timedelta(days=29),
                                evidence__published_on__lte=timezone.localdate(),
                            )
                            | Q(expires_at__lte=now + timedelta(days=3))
                        )
                    )
                    query = query.filter(
                        Exists(positive), automatic_observation__state__in=("VERIFIED", "PARTIAL")
                    ).exclude(status="IGNORED")
                if cursor:
                    query = query.filter(video_id__gt=cursor)
                ids = list(query.order_by("video_id").values_list("video_id", flat=True)[:51])
                data = {"video_ids": ids[:50], "next_cursor": ids[49] if len(ids) > 50 else ""}
                if selective:
                    data["selection_version"] = 2
                return JsonResponse(data)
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
                return JsonResponse(
                    {
                        "stop": job.stop_requested,
                        "analysis_paused": bool(job.options.get("analysis_paused")),
                        "analysis_control_id": job.options.get("analysis_control_id", ""),
                    }
                )
            if operation == "batches":
                # 이전 배치의 동일 영수증만 재전송할 수 있다. 웹 보완 조사 신규 접수는 끝났다.
                key = uuid.UUID(body["key"])
                raw = base64.b64decode(body["bundle"], validate=True)
                digest = hashlib.sha256(raw).hexdigest()
                if digest != body["digest"]:
                    raise ValidationError("해시를 확인해 주세요.")
                prior = CollectionBatch.objects.filter(job=job, key=key).first()
                if prior and prior.digest == digest:
                    return JsonResponse(prior.counts)
                raise ValidationError(MANUAL_RETIRED)
            if operation == "finish":
                interrupted = body.get("interrupted", False)
                if (
                    type(interrupted) is not bool
                    or interrupted
                    and (
                        job.kind != "automatic"
                        or body["status"] != "PARTIAL"
                        or body.get("reason") != "network_error"
                    )
                ):
                    raise ValidationError("인계 정보 형식을 확인해 주세요.")
                status = "STOPPED" if job.stop_requested else body["status"]
                if (
                    status not in {"PARTIAL", "COMPLETE", "STOPPED", "FAILED"}
                    or body.get("reason", "") not in REASONS
                ):
                    raise ValidationError("종료 정보 형식을 확인해 주세요.")
                handoff = interrupted and not job.stop_requested
                job.status = "QUEUED" if handoff else status
                job.active_key = 1 if handoff else None
                job.reason = (
                    ""
                    if handoff
                    else ("operator_stopped" if job.stop_requested else body.get("reason", ""))
                )
                job.lease_token, job.lease_until = None, None
                job.stats = {**job.stats, **clean_stats(body.get("stats", {}))}
                job.save()
                if handoff:
                    OperationLog.objects.create(
                        actor=job.requested_by, action="수집 작업 인계", reason="worker_shutdown"
                    )
                elif job.kind == "automatic":
                    from .models import AutomaticSchedule

                    AutomaticSchedule.objects.filter(pk=1).update(
                        next_run_at=timezone.now()
                        + timedelta(minutes=5 if status == "PARTIAL" else 60)
                    )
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
