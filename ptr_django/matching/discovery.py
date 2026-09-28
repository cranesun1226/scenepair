"""인플루언서 탐색 목록의 공통 필터·정렬·페이지네이션."""

from django.core.exceptions import ValidationError
from django.db.models import Case, F, FloatField, Q, When
from django.utils import timezone

from .constants import PPL_TYPES

CLOSED_OFFER_STATUSES = {"DECLINED", "WITHDRAWN", "EXPIRED"}
EXPIRING_OFFER_STATUSES = {"APPLIED", "SENT", "COUNTER", "INTERESTED"}

CREATOR_ORDERINGS = {
    "updated",
    "fee_asc",
    "fee_desc",
    "cpv_asc",
    "cpv_desc",
}


# 파이썬 정렬 구간의 후보 상한. 전체 테이블 스캔을 막는다.
DISCOVER_SCAN_LIMIT = 2000


def parse_page(params):
    """limit/offset을 검증한다. 기존 탐색 API와 같은 범위를 사용한다."""
    try:
        limit = min(max(int(params.get("limit", 20)), 1), 50)
        offset = max(int(params.get("offset", 0)), 0)
    except (TypeError, ValueError):
        raise ValidationError("목록 위치를 확인해 주세요.") from None
    return limit, offset


def parse_optional_int(raw, label):
    if raw is None or str(raw).strip() == "":
        return None
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise ValidationError(f"{label}을(를) 확인해 주세요.") from None
    if value < 0:
        raise ValidationError(f"{label}을(를) 확인해 주세요.")
    return value


def open_offer_q():
    """목록에서 접촉 중으로 취급할 오퍼. 화면의 상태 뱃지 계산과 같은 기준이다."""
    return (
        Q(closed_at=None)
        & ~Q(progress="SETTLED")
        & ~Q(status__in=CLOSED_OFFER_STATUSES)
        & ~Q(status__in=EXPIRING_OFFER_STATUSES, expires_at__lte=timezone.now())
    )


def is_open_offer(offer):
    if offer.closed_at or offer.progress == "SETTLED" or offer.status in CLOSED_OFFER_STATUSES:
        return False
    return not (
        offer.status in EXPIRING_OFFER_STATUSES
        and offer.expires_at is not None
        and offer.expires_at <= timezone.now()
    )


def subscriber_count(metadata):
    """YouTube 공개 구독자 수. 비공개·미제공·파손값은 None이다."""
    try:
        value = int((metadata or {}).get("subscriber_count"))
    except (TypeError, ValueError):
        return None
    return value if value >= 0 else None


def channel_stats(channel):
    metadata = channel.metadata or {}
    return {
        "thumbnail": metadata.get("thumbnail") or "",
        "country": metadata.get("country") or "",
        "subscriber_count": metadata.get("subscriber_count"),
        "video_count": metadata.get("video_count"),
        "view_count": metadata.get("view_count"),
    }


def fee_overlap_q(min_field, max_field, fee_min, fee_max, open_max=True):
    """보수·예산 범위와 탐색 창이 겹치는 조건. 상한 미설정은 무한대로 본다."""
    query = Q()
    if fee_max is not None:
        query &= Q(**{f"{min_field}__lte": fee_max})
    if fee_min is not None:
        overlap = Q(**{f"{max_field}__gte": fee_min})
        if open_max:
            overlap |= Q(**{f"{max_field}__isnull": True})
        query &= overlap
    return query


def price_contains_q(field, fee_min, fee_max):
    """단일 확정가가 탐색 창 안에 들어오는 조건."""
    query = Q()
    if fee_min is not None:
        query &= Q(**{f"{field}__gte": fee_min})
    if fee_max is not None:
        query &= Q(**{f"{field}__lte": fee_max})
    return query


def parse_ppl_types(params):
    """`?ppl_type=BRANDED&ppl_type=SHORTS` 다중 선택을 검증한다. 비어 있으면 전체다."""
    codes = [code for code in params.getlist("ppl_type") if code]
    unknown = [code for code in codes if code not in PPL_TYPES]
    if unknown:
        raise ValidationError("PPL 유형을 확인해 주세요.")
    return codes


def cpv_order(amount_field, avg_field):
    """확정가 ÷ 평균 조회수 정렬식. 평균 0·미집계는 NULL로 뒤에 둔다."""
    return Case(
        When(
            Q(**{f"{avg_field}__gt": 0}),
            then=F(amount_field) * 1.0 / F(avg_field),
        ),
        default=None,
        output_field=FloatField(),
    )
