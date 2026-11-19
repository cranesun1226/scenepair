"""Queue for questions and re-judge requests. Web requests only enqueue; the worker calls AI."""

import logging
import uuid
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from . import agent, quotas, reevaluation
from .errors import ReviewError
from .models import ReviewAction, VideoReview

logger = logging.getLogger(__name__)
STALE = timedelta(minutes=10)
OPEN = {"PENDING", "RUNNING"}


def enqueue_question(row, text):
    text = " ".join(str(text or "").split())
    if not text or len(text) > agent.QUESTION_LENGTH:
        raise ReviewError("INVALID_QUESTION")
    return enqueue(row, ReviewAction.Kind.QUESTION, {"kind": "question", "question": text})


def enqueue_reevaluation(row, requirement_ids, reason, actor):
    if not isinstance(requirement_ids, list) or not all(
        isinstance(i, str) for i in requirement_ids
    ):
        raise ReviewError("INVALID_REQUIREMENT")
    reevaluation.validate_request(row, requirement_ids, reason)
    return enqueue(
        row,
        ReviewAction.Kind.REEVALUATION,
        {
            "kind": "reevaluation",
            "requirement_ids": requirement_ids,
            "reason": " ".join(str(reason).split())[:500],
            "actor": actor,
        },
    )


def enqueue(row, kind, values):
    """Caller holds the review row lock, so one open item per review is enforced."""
    if row.status != VideoReview.Status.COMPLETED:
        raise ReviewError("REVIEW_NOT_COMPLETED")
    if any(item["status"] in OPEN for item in row.conversation):
        raise ReviewError("FOLLOWUP_BUSY")
    quotas.admit(row, kind)
    item = {
        "id": uuid.uuid4().hex,
        "status": "PENDING",
        "created_at": timezone.now().isoformat(),
        **values,
    }
    row.conversation = [*row.conversation, item]
    row.save(update_fields=["conversation", "updated_at"])
    return item


def update(pk, item_id, **values):
    with transaction.atomic():
        row = VideoReview.objects.select_for_update().filter(pk=pk).first()
        if row is None:
            return
        row.conversation = [
            {**item, **values} if item["id"] == item_id else item for item in row.conversation
        ]
        row.save(update_fields=["conversation", "updated_at"])


def recover():
    cutoff = timezone.now() - STALE
    for pk in VideoReview.objects.filter(
        conversation__contains=[{"status": "RUNNING"}]
    ).values_list("pk", flat=True):
        with transaction.atomic():
            row = VideoReview.objects.select_for_update(skip_locked=True).filter(pk=pk).first()
            if row is None:
                continue
            changed = False
            for item in row.conversation:
                started = item.get("started_at")
                if item["status"] == "RUNNING" and (not started or started < cutoff.isoformat()):
                    item.update(status="FAILED", error_code="WORKER_INTERRUPTED")
                    changed = True
            if changed:
                row.save(update_fields=["conversation", "updated_at"])


def claim():
    with transaction.atomic():
        row = (
            VideoReview.objects.select_for_update(skip_locked=True)
            .filter(status="COMPLETED", conversation__contains=[{"status": "PENDING"}])
            .order_by("updated_at")
            .first()
        )
        if row is None:
            return None, None
        item = next(item for item in row.conversation if item["status"] == "PENDING")
        item.update(status="RUNNING", started_at=timezone.now().isoformat())
        row.save(update_fields=["conversation", "updated_at"])
        return row, dict(item)


def run_pending():
    if not settings.VIDEO_REVIEW_ENABLED or not settings.VIDEO_REVIEW_OPENAI_API_KEY:
        return False
    recover()
    row, item = claim()
    if row is None:
        return False
    try:
        if item["kind"] == "question":
            result = agent.answer(row, item["id"], item["question"])
            update(
                row.pk, item["id"], status="DONE", finished_at=timezone.now().isoformat(), **result
            )
        else:
            revised = reevaluation.reevaluate(
                row,
                item["requirement_ids"],
                reason=item["reason"],
                actor=item["actor"],
                scope=item["id"],
                admit=False,
            )
            update(
                row.pk,
                item["id"],
                status="DONE",
                finished_at=timezone.now().isoformat(),
                revision_id=revised.revisions[-1]["id"],
            )
    except Exception as exc:
        code = exc.code if isinstance(exc, ReviewError) else "PROCESSING_FAILED"
        logger.log(
            logging.WARNING if isinstance(exc, ReviewError) else logging.ERROR,
            "Video review follow-up failed: code=%s type=%s",
            code,
            type(exc).__name__,
        )
        update(row.pk, item["id"], status="FAILED", error_code=code)
    return True


def public(row, base):
    """Conversation items for the browser: file paths become owner-checked URLs."""
    items = []
    for item in row.conversation:
        shown = {k: v for k, v in item.items() if k not in {"sample_files", "actor", "started_at"}}
        if item.get("sample_files"):
            shown["samples"] = {
                ref: {**value, "url": f"{base}agent-{item['id']}-{ref}/"}
                for ref, value in item.get("samples", {}).items()
            }
        items.append(shown)
    return items
