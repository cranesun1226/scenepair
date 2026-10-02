"""저장된 계약·세부단계를 세 그룹으로 읽는 호환 어댑터. 저장값은 변경하지 않는다."""

from django.db.models import Case, Q, Value, When
from django.utils import timezone

CLOSED_OFFER_STATUSES = {"DECLINED", "WITHDRAWN", "EXPIRED"}
EXPIRING_OFFER_STATUSES = {"APPLIED", "SENT", "COUNTER", "INTERESTED"}


def closed_offer_q(now=None):
    now = timezone.now() if now is None else now
    return (
        Q(closed_at__isnull=False)
        | Q(progress="SETTLED")
        | Q(status__in=CLOSED_OFFER_STATUSES)
        | Q(status__in=EXPIRING_OFFER_STATUSES, expires_at__lte=now)
    )


def is_closed_offer(offer, now=None):
    now = timezone.now() if now is None else now
    return bool(
        offer.closed_at is not None
        or offer.progress == "SETTLED"
        or offer.status in CLOSED_OFFER_STATUSES
        or (
            offer.status in EXPIRING_OFFER_STATUSES
            and offer.expires_at is not None
            and offer.expires_at <= now
        )
    )


def offer_group(offer, now=None):
    if is_closed_offer(offer, now):
        return "history"
    return "active" if offer.status == "CONFIRMED" else "before"


def offer_group_expression(now=None):
    """기존 API 그룹 키를 유지한다. 메시지는 계약 확정을 대신하지 않는다."""
    return Case(
        When(closed_offer_q(now), then=Value("history")),
        When(status="CONFIRMED", then=Value("active")),
        default=Value("before"),
    )


def history_label(offer):
    if offer.status == "CONFIRMED":
        return "완료" if offer.progress == "SETTLED" else "중단"
    if offer.status in CLOSED_OFFER_STATUSES:
        return offer.get_status_display()
    if offer.status in EXPIRING_OFFER_STATUSES and offer.closed_at is None:
        return "응답 기한 만료"
    return "제안 종료"


def history_label_expression():
    return Case(
        When(status="CONFIRMED", progress="SETTLED", then=Value("완료")),
        When(status="CONFIRMED", then=Value("중단")),
        When(status="DECLINED", then=Value("거절")),
        When(status="WITHDRAWN", then=Value("제안 종료")),
        When(status="EXPIRED", then=Value("응답 기한 만료")),
        When(
            status__in=EXPIRING_OFFER_STATUSES, closed_at__isnull=True, then=Value("응답 기한 만료")
        ),
        default=Value("제안 종료"),
    )
