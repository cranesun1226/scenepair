import logging
import math
import shutil
import threading
import time
import traceback
import uuid
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.core.cache import cache
from django.db import close_old_connections, connections, transaction
from django.utils import timezone

from . import batching, durations, media, provider
from .errors import ReviewError
from .guidelines import check_coverage, materialize_audit, materialize_requirements, source_units
from .models import PROCESSING, ReviewAction, ReviewSpend, ReviewUsage, VideoReview
from .policy import LIMITATIONS, POLICY_VERSION, SOURCES
from .prompts import GUIDELINE_AUDIT_PROMPT, PLAN_PROMPT, PROMPT_VERSION, REPORT_PROMPT
from .storage import directory, refresh_usage, remove_files

logger = logging.getLogger(__name__)
# Billing or credential faults need an operator; other ReviewErrors are expected outcomes.
OPERATOR_CODES = {"AI_CONFIGURATION_ERROR", "AI_QUOTA_EXCEEDED"}
# A live worker renews its lease every HEARTBEAT_SECONDS, so a dead one frees its review after
# LEASE instead of after the longest stage. One FFmpeg pass or provider call can outlast any
# fixed lease that is only renewed between stages.
LEASE = timedelta(minutes=5)
HEARTBEAT_SECONDS = 60
# Set on SIGTERM: no new review is claimed and the ones this process holds are failed at once.
stopping = threading.Event()
held = {}
held_lock = threading.Lock()


def failure_location(exc):
    # File and line only: exception messages and locals can quote private input.
    frames = traceback.extract_tb(exc.__traceback__)[-3:]
    return " < ".join(f"{Path(frame.filename).name}:{frame.lineno}" for frame in frames)


def ranges(value, duration):
    if not isinstance(value, list) or not 1 <= len(value) <= 6:
        raise ReviewError("INVALID_SEGMENTS")
    cleaned = []
    for row in value:
        if not isinstance(row, dict) or set(row) != {"start", "end"}:
            raise ReviewError("INVALID_SEGMENTS")
        start, end = row["start"], row["end"]
        if any(
            isinstance(n, bool) or not isinstance(n, (int, float)) or not math.isfinite(n)
            for n in (start, end)
        ):
            raise ReviewError("INVALID_SEGMENTS")
        if not 0 <= start < end <= duration:
            raise ReviewError("INVALID_SEGMENTS")
        cleaned.append({"start": float(start), "end": float(end)})
    cleaned.sort(key=lambda item: item["start"])
    if sum(row["end"] - row["start"] for row in cleaned) > 600 or any(
        a["end"] > b["start"] for a, b in zip(cleaned, cleaned[1:])
    ):
        raise ReviewError("INVALID_SEGMENTS")
    return cleaned


def checkpoint(review, **values):
    now = timezone.now()
    if "lease_until" not in values:
        values["lease_until"] = now + LEASE
    if not review.lease_token or not VideoReview.objects.filter(
        pk=review.pk, lease_token=review.lease_token, lease_until__gt=now, expires_at__gt=now
    ).update(updated_at=now, **values):
        raise ReviewError("LEASE_LOST")
    for key, value in values.items():
        setattr(review, key, value)


def renew(pk, token):
    now = timezone.now()
    return VideoReview.objects.filter(
        pk=pk, lease_token=token, lease_until__gt=now, expires_at__gt=now
    ).update(lease_until=now + LEASE, updated_at=now)


class Heartbeat(threading.Thread):
    """Keeps the lease alive while a stage blocks inside FFmpeg or a provider call."""

    def __init__(self, review, interval=None):
        super().__init__(name="video-review-heartbeat", daemon=True)
        self.pk, self.token, self.interval = review.pk, review.lease_token, interval
        self.finished = threading.Event()

    def run(self):
        try:
            while not self.finished.wait(self.interval or HEARTBEAT_SECONDS):
                try:
                    close_old_connections()
                    if not renew(self.pk, self.token):
                        return  # released, expired or finished: nothing left to keep alive
                except Exception as exc:
                    # A transient database fault must not end the lease early; keep trying.
                    logger.warning(
                        "Video review %s lease renewal failed: type=%s",
                        self.pk,
                        type(exc).__name__,
                    )
        finally:
            connections.close_all()

    def close(self):
        self.finished.set()
        if self.ident is not None:  # start() fails when the container's pid limit is reached
            self.join(timeout=10)


def release_held(code="WORKER_RESTARTED"):
    """Fail this process's reviews now instead of leaving them leased after a stop signal.

    The stop is not the input's fault, so WORKER_RESTARTED retries are free (see views). The
    paid call in flight has no receipt yet, so the review is failed, never requeued.
    """
    with held_lock:
        leases = dict(held)
    now = timezone.now()
    for pk, token in leases.items():
        VideoReview.objects.filter(pk=pk, lease_token=token).update(
            status="FAILED",
            error_code=code,
            lease_token=None,
            lease_until=None,
            updated_at=now,
        )


def prune_runs(review, keep_current=True):
    """Delete run folders that no committed frame or overview image refers to.

    Every claim writes under its own runs/<lease>/, so retries would otherwise pile up until
    the 7-day expiry. Only the live lease holder prunes; a stale worker cannot commit anyway.
    """
    row = (
        VideoReview.objects.filter(
            pk=review.pk, lease_token=review.lease_token, lease_until__gt=timezone.now()
        )
        .values_list("frames", "proposal__overview")
        .first()
    )
    if row is None:
        return
    keep = {str(review.lease_token)} if keep_current else set()
    for image in [*(row[0] or []), *(row[1] or [])]:
        parts = Path(image.get("file", "")).parts
        if len(parts) > 2 and parts[0] == "runs":
            keep.add(parts[1])
    try:
        for child in (directory(review.pk) / "runs").iterdir():
            if child.name not in keep and child.is_dir() and not child.is_symlink():
                shutil.rmtree(child, ignore_errors=True)
    except OSError:
        pass


def receipt(review, stage, record, **values):
    if stage != "transcription":
        record = {**record, "prompt_version": PROMPT_VERSION}
    checkpoint(review, receipts={**review.receipts, stage: record}, **values)


def validate_plan(plan, review, *, complete=True):
    requirements = plan["requirements"]
    ids = [row["id"] for row in requirements]
    if len(requirements) > 60:
        # A deterministic limit, not a malformed response; retrying cannot fix it.
        raise ReviewError("TOO_MANY_REQUIREMENTS")
    if len(set(ids)) != len(ids):
        raise ReviewError("INVALID_AI_RESULT")
    for row in requirements:
        if (
            not row["id"]
            or len(row["id"]) > 30
            or not row["quote"].strip()
            or row["quote"] not in review.guideline_text
            or not row["requirement"].strip()
        ):
            raise ReviewError("UNGROUNDED_GUIDELINE")
    if len(plan["segments"]) > 6:
        raise ReviewError("INVALID_AI_RESULT")
    if plan["segments"]:
        plan["segments"] = ranges(plan["segments"], review.duration)
    if complete:
        if not requirements:
            raise ReviewError("NO_REVIEW_REQUIREMENTS")
        plan["coverage"] = check_coverage(
            requirements, review.guideline_text, plan.get("source_context", [])
        )
        plan.setdefault("source_context", [])
    return plan


def plan_payload(review):
    units, _ = source_units(review.guideline_text)
    return {
        "guideline": "\n".join(unit["text"] for unit in units),
        "source_units": units,
        "transcript": [{"index": i, **row} for i, row in enumerate(review.transcript)],
        "duration": review.duration,
    }


def report_payload(review):
    return {
        "guideline": review.guideline_text,
        "requirements": review.requirements,
        "transcript": [{"index": i, **row} for i, row in enumerate(review.transcript)],
        "duration": review.duration,
        "ad_segments": review.segments,
        "category": review.category,
        "sources": SOURCES,
        "limitations": LIMITATIONS,
    }


def audit_plan(plan, review, record_response, respond=None):
    # Independent source-to-extraction pass, followed by deterministic source coverage.
    payload = plan_payload(review)
    audited, record = (respond or provider.structured)(
        GUIDELINE_AUDIT_PROMPT,
        {
            **payload,
            "requirements": plan["requirements"],
            "category": review.category if hasattr(review, "category") else "general",
            "review_medium": "video",
            "candidate_segments": plan["segments"],
            "plan_reason": plan.get("reason", ""),
            "output_scope": "selected advertisement in submitted video",
        },
        provider.guideline_schema(payload["source_units"]),
    )
    record_response(audited, record)
    requirements, contexts = materialize_audit(
        audited["requirements"], review.guideline_text, with_context=True
    )
    return validate_plan(
        {
            **plan,
            "requirements": requirements,
            "source_context": contexts,
        },
        review,
    )


def ground_visual_plan(plan, frames, duration, transcript=()):
    """Map image classification to observed timestamps, never model-invented frame times.

    Between samples is an estimated candidate boundary, still requiring user confirmation.
    """
    observations = plan.get("visual_observations", [])
    by_id = {row["frame_id"]: row["related"] for row in observations}
    if len(observations) != len(frames) or set(by_id) != {f["id"] for f in frames}:
        raise ReviewError("INCOMPLETE_AI_RESULT")
    candidates = []
    for segment in plan["segments"]:
        segment = dict(segment)
        end = segment.get("end")
        # Models sometimes round a media duration to two decimal places. Only
        # normalize that rounding at the physical end; user-selected ranges stay strict.
        if (
            not isinstance(end, bool)
            and isinstance(end, (int, float))
            and math.isfinite(end)
            and duration < end <= duration + 0.005
        ):
            segment["end"] = duration
        candidates.extend(ranges([segment], duration))
    indices = plan.get("transcript_ad_indices", [])
    if len(set(indices)) != len(indices) or any(
        isinstance(i, bool) or not isinstance(i, int) or not 0 <= i < len(transcript)
        for i in indices
    ):
        raise ReviewError("INVALID_AI_RESULT")
    candidates.extend(
        {"start": transcript[i]["start"], "end": transcript[i]["end"]} for i in indices
    )
    for index, frame in enumerate(frames):
        if by_id[frame["id"]]:
            end = (
                frames[index + 1]["time"]
                if index + 1 < len(frames)
                else min(duration, frame["time"] + 0.25)
            )
            if end > frame["time"]:
                candidates.append({"start": frame["time"], "end": end})
    merged = []
    for row in sorted(candidates, key=lambda row: row["start"]):
        if merged and row["start"] <= merged[-1]["end"]:
            merged[-1]["end"] = max(merged[-1]["end"], row["end"])
        else:
            merged.append(dict(row))
    plan["segments"] = ranges(merged, duration) if merged else []
    if frames:
        plan["reason"] += (
            " 화면 변화 사이의 후보 경계는 추정입니다. 원본에서 광고 시작·종료를 확인하세요."
        )
    return plan


def hold_external(checks):
    """Rights and sector rules cannot be verified from a video upload alone, even if met."""
    for row in checks:
        if row["category"] in {"rights", "sector"}:
            row["state"] = "uncertain"
            row["evidence"] = (
                "영상만으로 사용 허락·증빙이나 업종별 적용 요건을 확정할 수 없습니다. 아래 관찰은 추가 확인 항목입니다.\n"
                + row["evidence"]
            )
            if not row["suggestion"].strip():
                row["suggestion"] = (
                    "초상·개인정보·음악·저작물의 사용 허락과 증빙을 담당자가 확인하세요."
                    if row["category"] == "rights"
                    else "해당 업종의 심의·표현 제한·실증자료를 담당자가 확인하세요."
                )


def validate_report(report, review):
    check_coverage(
        review.requirements, review.guideline_text, review.proposal.get("source_context", [])
    )
    if not report["summary"].strip():
        raise ReviewError("INVALID_AI_RESULT")
    required_ids = {row["id"] for row in review.requirements}
    found_ids = [row["requirement_id"] for row in report["checklist"]]
    frame_ids = {row["id"] for row in review.frames}
    found_frames = [row["frame_id"] for row in report["shots"]]
    categories = [row["category"] for row in report["checks"]]
    if (
        set(found_ids) != required_ids
        or len(found_ids) != len(required_ids)
        or set(found_frames) != frame_ids
        or len(found_frames) != len(frame_ids)
        or set(categories) != {"flow", "disclosure", "claims", "rights", "safety", "sector"}
        or len(categories) != 6
    ):
        raise ReviewError("INCOMPLETE_AI_RESULT")
    for row in report["checklist"] + report["checks"]:
        if not 0 <= row["start"] <= row["end"] <= review.duration or not row["evidence"].strip():
            raise ReviewError("INVALID_AI_RESULT")
    for row in report["shots"]:
        if not row["observation"].strip():
            raise ReviewError("INVALID_AI_RESULT")
    for row in report["checklist"] + report["checks"] + report["shots"]:
        if row["state"] not in {"met", "not_applicable"} and not row["suggestion"].strip():
            raise ReviewError("INVALID_AI_RESULT")
    hold_external(report["checks"])
    return {
        **report,
        "human_review_required": True,
        "policy_version": POLICY_VERSION,
        "sources": SOURCES,
        "limitations": LIMITATIONS,
    }


def batch_save(review, key, raw, record):
    checkpoint(
        review,
        proposal={
            **review.proposal,
            "batch_cache": {
                **review.proposal.get("batch_cache", {}),
                key: {"raw": raw, "receipt": record},
            },
        },
        receipts={**review.receipts, key: {**record, "prompt_version": PROMPT_VERSION}},
    )


def locate(review, overview):
    if len(overview) <= batching.IMAGE_BATCH_SIZE:
        return provider.structured(
            PLAN_PROMPT, plan_payload(review), provider.PLAN, review=review, frames=overview
        )
    results, record = batching.call_batches(
        review,
        "plan",
        PLAN_PROMPT,
        plan_payload(review),
        overview,
        lambda group: provider.plan_schema(group),
        lambda key, raw, receipt: batch_save(review, key, raw, receipt),
    )
    return batching.combine_plans(results), record


def cached_response(review, stage, prompt, payload, schema):
    key = stage + ":" + batching.fingerprint(review, prompt, payload, [], schema)
    cached = review.proposal.get("batch_cache", {}).get(key)
    if cached is None:
        raw, response = provider.structured(prompt, payload, schema)
        batch_save(review, key, raw, response)
    else:
        raw, response = cached["raw"], cached["receipt"]
    provider.validate(raw, schema)
    return raw, response


def inspect_video(review):
    review.frames = sorted(review.frames, key=lambda f: (f["time"], f["id"]))
    if len(review.frames) <= batching.IMAGE_BATCH_SIZE:
        return provider.structured(
            REPORT_PROMPT, report_payload(review), provider.report_schema(review), review=review
        )
    results, record = batching.call_batches(
        review,
        "review",
        REPORT_PROMPT,
        report_payload(review),
        review.frames,
        lambda group: provider.report_schema(
            type(
                "BatchReview",
                (),
                {
                    "frames": group,
                    "requirements": review.requirements,
                    "transcript": review.transcript,
                },
            )()
        ),
        lambda key, raw, receipt: batch_save(review, key, raw, receipt),
    )

    def decide(prompt, payload, schema):
        return cached_response(review, "synthesis", prompt, payload, schema)

    report, synthesis = batching.combine_reports(results, review, decide, report_payload(review))
    return report, {**record, "synthesis": synthesis}


def process(review):
    root = directory(review.pk)
    checkpoint(review)
    output = root / "runs" / str(review.lease_token)
    output.mkdir(parents=True, exist_ok=True, mode=0o700)
    video = root / ("video" + review.video_suffix)
    if not review.segments:
        checkpoint(review, status="PREPARING")
        if review.duration is None:
            checkpoint(review, duration=media.probe(video))
        if not review.media:
            # Export-only metadata: an unreadable frame rate must not stop the review.
            try:
                timing = media.timing(video)
            except ReviewError:
                timing = media.UNKNOWN_TIMING
            checkpoint(review, media=timing)
        if not review.guideline_text:
            checkpoint(
                review,
                guideline_text=media.document(root / ("guideline" + review.guideline_suffix)),
            )
        # Reject unsupported visual complexity before charging for transcription.
        overview = (
            review.proposal.get("overview")
            if review.proposal.get("overview_version") == media.VISUAL_SCAN_VERSION
            else None
        )
        if overview is None:
            overview = media.overview(review, root, output)
            checkpoint(
                review,
                proposal={
                    **review.proposal,
                    "overview": overview,
                    "overview_version": media.VISUAL_SCAN_VERSION,
                },
            )
        if not review.transcript and not review.receipts.get("transcription"):
            checkpoint(review, status="TRANSCRIBING")
            audio = output / "audio.mp3"
            try:
                has_audio = media.audio(video, audio)
                checkpoint(review)
                if has_audio is False:
                    transcript, record = [], {"skipped": "no_audio_track"}
                else:
                    transcript, record = provider.transcribe(
                        audio, language=review.proposal.get("transcription_language", "")
                    )
                if any(
                    row["end"] > review.duration + 1
                    or row["start"] >= min(row["end"], review.duration)
                    for row in transcript
                ):
                    raise ReviewError("INVALID_TRANSCRIPT")
                for row in transcript:
                    row["end"] = min(row["end"], review.duration)
                receipt(review, "transcription", record, transcript=transcript)
            finally:
                audio.unlink(missing_ok=True)
        checkpoint(review, status="LOCATING")
        if review.parent_id and not review.comparison.get("fallback"):
            from . import revision

            prepared = revision.prepare(review, output)
            if prepared is not None:
                comparison, segments, requirements, proposal = prepared
                prune_runs(review, keep_current=False)
                checkpoint(
                    review,
                    comparison=comparison,
                    requirements=requirements,
                    proposal={
                        **review.proposal,
                        **proposal,
                        "segments": segments,
                        "reason": "원본 검수의 광고 구간을 수정본의 같은 장면으로 옮겼습니다.",
                    },
                    status="AWAITING_SEGMENT",
                    lease_until=None,
                    lease_token=None,
                )
                return
            checkpoint(review, comparison={"fallback": "PARENT_UNAVAILABLE"})
        cached = review.receipts.get("plan")
        if (
            cached
            and cached.get("prompt_version") == PROMPT_VERSION
            and review.proposal.get("requirements")
            and review.proposal.get("analysis_model") == settings.VIDEO_REVIEW_MODEL
            and review.proposal.get("analysis_options") == provider.request_options()
        ):
            plan = review.proposal
        else:
            plan, record = locate(review, overview)
            receipt(
                review,
                "plan",
                record,
                proposal={
                    **review.proposal,
                    "overview": overview,
                    "overview_version": media.VISUAL_SCAN_VERSION,
                },
            )
            plan = {
                **plan,
                "requirements": materialize_requirements(
                    plan["requirements"], review.guideline_text
                ),
            }
            plan = ground_visual_plan(plan, overview, review.duration, review.transcript)
            validate_plan(plan, review, complete=False)
            checkpoint(
                review,
                proposal={
                    **review.proposal,
                    **plan,
                    "analysis_model": settings.VIDEO_REVIEW_MODEL,
                    "analysis_options": provider.request_options(),
                    "batch_cache": review.proposal.get("batch_cache", {}),
                    "overview": overview,
                    "overview_version": media.VISUAL_SCAN_VERSION,
                },
            )
        # Keep overview and paid batch checkpoints through a successful audit, too.
        plan = review.proposal
        plan = audit_plan(
            plan,
            review,
            lambda response, record: receipt(review, "guideline_audit", record),
            respond=lambda prompt, payload, schema: cached_response(
                review, "audit", prompt, payload, schema
            ),
        )
        prune_runs(review, keep_current=False)
        checkpoint(
            review,
            proposal={**plan, "batch_cache": review.proposal.get("batch_cache", {})},
            requirements=plan["requirements"],
            status="AWAITING_SEGMENT",
            lease_until=None,
            lease_token=None,
        )
        return
    check_coverage(
        review.requirements, review.guideline_text, review.proposal.get("source_context", [])
    )
    if not review.frames:
        checkpoint(review, status="EXTRACTING")
        checkpoint(review, frames=media.extract(review, root, output))
    frames = sorted(review.frames, key=lambda f: (f["time"], f["id"]))
    for frame in frames:
        index = next(
            (i for i, s in enumerate(review.segments) if s["start"] <= frame["time"] < s["end"]), -1
        )
        frame.update(scope="ad" if index >= 0 else "context", segment=index)
    checkpoint(review, status="REVIEWING", frames=frames)
    if review.comparison.get("mapping"):
        from . import revision

        partial = revision.inspect(review)
        if partial is not None:
            report, record = partial
            report = durations.check(review, report)
            prune_runs(review, keep_current=False)
            receipt(
                review,
                "review",
                record,
                result=report,
                status="COMPLETED",
                error_code="",
                lease_until=None,
                lease_token=None,
            )
            return
        checkpoint(review, comparison={**review.comparison, "fallback": "PARENT_UNAVAILABLE"})
    report, record = inspect_video(review)
    receipt(review, "review", record)
    report = validate_report(provider.normalize_report(report, review), review)
    report = durations.check(review, report)
    prune_runs(review, keep_current=False)
    receipt(
        review,
        "review",
        record,
        result=report,
        status="COMPLETED",
        error_code="",
        lease_until=None,
        lease_token=None,
    )


def recover_interrupted():
    now = timezone.now()
    # A crashed paid call is not replayed automatically; user explicitly retries.
    VideoReview.objects.filter(status__in=PROCESSING).exclude(lease_until__gt=now).update(
        status="FAILED",
        error_code="WORKER_INTERRUPTED",
        lease_token=None,
        lease_until=None,
        updated_at=now,
    )


def claim():
    recover_interrupted()
    now = timezone.now()
    with transaction.atomic():
        review = (
            VideoReview.objects.select_for_update(skip_locked=True)
            .filter(status__in=["QUEUED", "QUEUED_REVIEW"], expires_at__gt=now)
            .order_by("created_at")
            .first()
        )
        if not review:
            return None
        review.status = "EXTRACTING" if review.segments else "PREPARING"
        review.lease_token = uuid.uuid4()
        review.lease_until = now + LEASE
        review.save(update_fields=["status", "lease_token", "lease_until", "updated_at"])
        return review


def run_one():
    if not settings.VIDEO_REVIEW_ENABLED or not settings.VIDEO_REVIEW_OPENAI_API_KEY:
        recover_interrupted()
        return False
    if stopping.is_set():
        return False
    review = claim()
    if not review:
        return False
    token = review.lease_token
    with held_lock:
        held[review.pk] = token
    heartbeat = Heartbeat(review)
    try:
        heartbeat.start()
        if stopping.is_set():
            # Stop arrived between the claim and registration; nothing has run or been paid.
            release_held()
        else:
            process(review)
    except Exception as exc:
        # Do not log provider responses, filenames, captions or documents.
        code = exc.code if isinstance(exc, ReviewError) else "PROCESSING_FAILED"
        logger.log(
            logging.WARNING
            if isinstance(exc, ReviewError) and code not in OPERATOR_CODES
            else logging.ERROR,
            "Video review %s failed: code=%s type=%s at=%s",
            review.pk,
            code,
            type(exc).__name__,
            failure_location(exc),
        )
        try:
            # Partial output of a failed run is never reused; retries write to a new folder.
            prune_runs(review, keep_current=False)
        except Exception as cleanup:
            logger.warning(
                "Video review %s run cleanup failed: type=%s", review.pk, type(cleanup).__name__
            )
        VideoReview.objects.filter(pk=review.pk, lease_token=token).update(
            status="FAILED",
            error_code=code,
            lease_token=None,
            lease_until=None,
            updated_at=timezone.now(),
        )
    finally:
        heartbeat.close()
        with held_lock:
            held.pop(review.pk, None)
    return True


def expire():
    # Deletions trigger on-commit private-file removal. Avoid deleting files under a live lease.
    now = timezone.now()
    VideoReview.objects.filter(expires_at__lte=now).exclude(lease_until__gt=now).delete()
    ReviewUsage.objects.filter(day__lt=timezone.localdate() - timedelta(days=2)).delete()
    ReviewSpend.objects.filter(created_at__lt=now - timedelta(days=30)).delete()
    ReviewAction.objects.filter(created_at__lt=now - timedelta(days=30)).delete()
    # The walk is too slow for a request; the web tier admits uploads from this measurement.
    if cache.add("video-review-usage-refresh", True, timeout=600):
        refresh_usage()
    root = directory(uuid.uuid4()).parent
    if root.exists() and cache.add("video-review-orphan-sweep", True, timeout=3600):
        for child in root.iterdir():
            try:
                review_id = uuid.UUID(child.name)
                if (
                    child.is_dir()
                    and child.stat().st_mtime < time.time() - 3600
                    and not VideoReview.objects.filter(pk=review_id).exists()
                ):
                    remove_files(review_id)
            except (ValueError, OSError):
                continue
