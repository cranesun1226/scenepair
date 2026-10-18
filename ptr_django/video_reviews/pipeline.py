import math
import time
import uuid
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

from . import media, provider
from .errors import ReviewError
from .models import PROCESSING, ReviewUsage, VideoReview
from .policy import LIMITATIONS, POLICY_VERSION, SOURCES
from .storage import directory, remove_files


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
        values["lease_until"] = now + timedelta(minutes=40)
    if not review.lease_token or not VideoReview.objects.filter(
        pk=review.pk, lease_token=review.lease_token, lease_until__gt=now, expires_at__gt=now
    ).update(updated_at=now, **values):
        raise ReviewError("LEASE_LOST")
    for key, value in values.items():
        setattr(review, key, value)


def receipt(review, stage, record, **values):
    checkpoint(review, receipts={**review.receipts, stage: record}, **values)


def validate_plan(plan, review):
    requirements = plan["requirements"]
    ids = [row["id"] for row in requirements]
    if not 1 <= len(requirements) <= 60 or len(set(ids)) != len(ids):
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
    return plan


def validate_report(report, review):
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
        if row["state"] != "met" and not row["suggestion"].strip():
            raise ReviewError("INVALID_AI_RESULT")
    # These cannot be verified from a video upload alone, even if the provider says met.
    for row in report["checks"]:
        if row["category"] in {"rights", "sector"} and row["state"] == "met":
            row["state"] = "uncertain"
            if not row["suggestion"].strip():
                row["suggestion"] = (
                    "초상·개인정보·음악·저작물의 사용 허락과 증빙을 담당자가 확인하세요."
                    if row["category"] == "rights"
                    else "해당 업종의 심의·표현 제한·실증자료를 담당자가 확인하세요."
                )
    return {
        **report,
        "human_review_required": True,
        "policy_version": POLICY_VERSION,
        "sources": SOURCES,
        "limitations": LIMITATIONS,
    }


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
        if not review.guideline_text:
            checkpoint(
                review,
                guideline_text=media.document(root / ("guideline" + review.guideline_suffix)),
            )
        if not review.transcript:
            checkpoint(review, status="TRANSCRIBING")
            audio = output / "audio.mp3"
            try:
                media.audio(video, audio)
                checkpoint(review)
                transcript, record = provider.transcribe(audio)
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
        plan, record = provider.structured(
            "가이드라인의 검수 가능한 요구사항을 빠짐없이 분해하라. 각 quote는 문서의 연속된 원문을 정확히 인용하고 id는 R1, R2처럼 유일하게 부여하라. "
            "전체 자막에서 이 가이드라인 제품의 광고 구간을 찾아 start/end 초 단위로 제안하라. 여러 구간은 겹치지 않게 최대 6개, 합계 600초 이하다. "
            "확신할 수 없으면 segments=[]로 두고 reason에 수동 확인 이유를 적어라. 부정확한 광고 구간을 확정하지 마라.",
            {
                "guideline": review.guideline_text,
                "transcript": review.transcript,
                "duration": review.duration,
            },
            provider.PLAN,
        )
        plan = validate_plan(plan, review)
        receipt(
            review,
            "plan",
            record,
            proposal=plan,
            requirements=plan["requirements"],
            status="AWAITING_SEGMENT",
            lease_until=None,
            lease_token=None,
        )
        return
    if not review.frames:
        checkpoint(review, status="EXTRACTING")
        checkpoint(review, frames=media.extract(review, root, output))
    checkpoint(review, status="REVIEWING")
    report, record = provider.structured(
        "확정 광고 구간과 앞뒤 맥락을 검수하라. 모든 requirement에 대해 checklist를 정확히 하나씩, 모든 frame_id에 대해 shots를 정확히 하나씩 반환하라. "
        "checks는 flow, disclosure, claims, rights, safety, sector 각각 하나씩 반환하라. "
        "flow는 전체 자막과 광고 앞뒤 이미지로 도입·복귀·중복·말투·전개의 자연스러움을 확인하라. "
        "disclosure는 경제적 이해관계 표시의 명료성·인지 가능성을 확인하되 대표 이미지만으로 표시 유지시간 충족을 단정하지 마라. "
        "claims는 허위·과장, 부당 비교, 효능·가격·조건 누락을 점검하라. rights는 초상·개인정보·상표·저작권 확인이 필요한 부분을 제시하라. "
        "safety는 위험 행동·차별·미성년자 관련 위험을 확인하라. sector는 해당 업종의 별도 심의·실증자료·금지 표현을 사람이 확인할 항목으로 제시하라. "
        "state=met은 관찰 범위에서 충족, issue는 수정 필요, uncertain은 자료 부족이다. issue와 uncertain에는 구체적인 수정·추가 확인 방법을 suggestion에 반드시 적어라. "
        "미제공 설명란·플랫폼 설정·음악 권리·입증자료를 확인했다고 하지 마라. "
        "법적 적합성, 무위반, 공개 승인, 전문가 자격을 선언하지 마라. source_ids는 제공된 source 중 실제 관련 있는 것만 쓰고 조문을 만들지 마라. "
        "evidence에는 관찰한 자막/이미지와 한계를 구체적으로 적어라. 시각은 원본 영상 초 단위로 쓰고 suggestion에 실행 가능한 수정안을 제시하라.",
        {
            "guideline": review.guideline_text,
            "requirements": review.requirements,
            "transcript": review.transcript,
            "duration": review.duration,
            "ad_segments": review.segments,
            "category": review.category,
            "sources": SOURCES,
            "limitations": LIMITATIONS,
        },
        provider.REPORT,
        review=review,
    )
    report = validate_report(report, review)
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
        review.lease_until = now + timedelta(minutes=40)
        review.save(update_fields=["status", "lease_token", "lease_until", "updated_at"])
        return review


def run_one():
    if not settings.VIDEO_REVIEW_ENABLED or not settings.VIDEO_REVIEW_OPENAI_API_KEY:
        recover_interrupted()
        return False
    review = claim()
    if not review:
        return False
    token = review.lease_token
    try:
        process(review)
    except Exception as exc:
        # Do not log provider responses, filenames, captions or documents.
        code = exc.code if isinstance(exc, ReviewError) else "PROCESSING_FAILED"
        VideoReview.objects.filter(pk=review.pk, lease_token=token).update(
            status="FAILED",
            error_code=code,
            lease_token=None,
            lease_until=None,
            updated_at=timezone.now(),
        )
    return True


def expire():
    # Deletions trigger on-commit private-file removal. Avoid deleting files under a live lease.
    now = timezone.now()
    VideoReview.objects.filter(expires_at__lte=now).exclude(lease_until__gt=now).delete()
    ReviewUsage.objects.filter(day__lt=timezone.localdate() - timedelta(days=2)).delete()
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
