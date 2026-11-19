"""Count limits for follow-up AI actions, serialized so parallel requests cannot overshoot."""

from datetime import datetime, time

from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone

from .errors import ReviewError
from .models import ReviewAction

LOCK_KEY = 0x56525351


def day_start():
    return timezone.make_aware(datetime.combine(timezone.localdate(), time.min))


def limits(review, kind):
    actions = ReviewAction.objects.filter(kind=kind)
    today = actions.filter(created_at__gte=day_start())
    if kind == ReviewAction.Kind.QUESTION:
        holder = (
            (
                today.filter(owner_id=review.owner_id),
                settings.VIDEO_REVIEW_QUESTIONS_PER_ACCOUNT_DAY,
            )
            if review.owner_id
            else (
                today.filter(guest_key=review.guest_key),
                settings.VIDEO_REVIEW_QUESTIONS_PER_GUEST_DAY,
            )
        )
        return [
            (actions.filter(review_id=review.pk), settings.VIDEO_REVIEW_QUESTIONS_PER_REVIEW),
            holder,
            (today, settings.VIDEO_REVIEW_QUESTIONS_SERVICE_DAY),
        ]
    return [
        (actions.filter(review_id=review.pk), settings.VIDEO_REVIEW_REEVALUATIONS_PER_REVIEW),
        (today, settings.VIDEO_REVIEW_REEVALUATIONS_SERVICE_DAY),
    ]


def remaining(review, kind):
    return max(0, min(cap - rows.count() for rows, cap in limits(review, kind)))


def admit(review, kind):
    """Consumes one action. Failed provider calls still count, so retries cannot loop costs."""
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [LOCK_KEY])
        if remaining(review, kind) <= 0:
            raise ReviewError(
                "QUESTION_LIMIT" if kind == ReviewAction.Kind.QUESTION else "REEVALUATION_LIMIT"
            )
        return ReviewAction.objects.create(
            review_id=review.pk, owner_id=review.owner_id, guest_key=review.guest_key, kind=kind
        )
