"""양방향 탐색(광고주·인플루언서·캠페인) 목록의 공통 필터·정렬·페이지네이션."""

from django.core.exceptions import ValidationError
from django.db.models import Case, F, FloatField, Q, When
from django.utils import timezone

from .constants import PPL_TYPES
from .models import BusinessAccount, MatchOffer
from .services import ACTIVE_CAMPAIGNS, business_reputation

CLOSED_OFFER_STATUSES = {"DECLINED", "WITHDRAWN", "EXPIRED"}
EXPIRING_OFFER_STATUSES = {"APPLIED", "SENT", "COUNTER", "INTERESTED"}

CREATOR_ORDERINGS = {
    "updated",
    "fee_asc",
    "fee_desc",
    "subscribers_desc",
    "cpv_asc",
    "cpv_desc",
}
DISCOVER_ORDERINGS = {"recent", "budget_desc"}

OPEN_CAMPAIGN_LIMIT = 5

# 파이썬 정렬 구간의 후보 상한. 전체 테이블 스캔을 막는다.
DIRECTORY_SCAN_LIMIT = 2000
DISCOVER_SCAN_LIMIT = 2000


def parse_page(params):
    """limit/offset을 검증한다. 기존 탐색 API와 같은 범위를 사용한다."""
    try:
        limit = min(max(int(params.get("limit", 20)), 1), 50)
        offset = max(int(params.get("offset", 0)), 0)
    except (TypeError, ValueError):
        raise ValidationError("목록 위치를 확인해 주세요.") from None
    return limit, offset


def exclude_blocked(query, user, field="user_id"):
    """양방향 차단을 지연 서브쿼리로 제외한다. 목록 쿼리에 합쳐지므로 별도 쿼리가 없다."""
    from .models import Block

    blocked_by_me = Block.objects.filter(user=user).values("blocked_user_id")
    blocked_me = Block.objects.filter(blocked_user=user).values("user_id")
    return query.exclude(**{f"{field}__in": blocked_by_me}).exclude(
        **{f"{field}__in": blocked_me}
    )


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


def parse_discover_params(params):
    """통합 탐색 피드의 검색 조건. 캠페인이든 광고주든 같은 조건으로 건다."""
    keyword = str(params.get("keyword", "")).strip()[:120]
    budget_min = parse_optional_int(params.get("budget_min"), "최소 예산")
    budget_max = parse_optional_int(params.get("budget_max"), "최대 예산")
    if budget_min is not None and budget_max is not None and budget_max < budget_min:
        raise ValidationError("최대 예산은 최소 예산 이상으로 입력해 주세요.")
    ppl_types = parse_ppl_types(params)
    hide_contacted = str(params.get("hide_contacted", "")).lower() in ("1", "true")
    ordering = str(params.get("ordering", "") or "recent").strip()
    if ordering not in DISCOVER_ORDERINGS:
        raise ValidationError("정렬 조건을 확인해 주세요.")
    limit, offset = parse_page(params)
    return {
        "keyword": keyword,
        "budget_min": budget_min,
        "budget_max": budget_max,
        "ppl_types": ppl_types,
        "hide_contacted": hide_contacted,
        "ordering": ordering,
        "limit": limit,
        "offset": offset,
    }


def open_offer_q():
    """목록에서 접촉 중으로 취급할 오퍼. 화면의 상태 뱃지 계산과 같은 기준이다."""
    return ~Q(status__in=CLOSED_OFFER_STATUSES) & ~Q(
        status__in=EXPIRING_OFFER_STATUSES, expires_at__lte=timezone.now()
    )


def is_open_offer(offer):
    if offer.status in CLOSED_OFFER_STATUSES:
        return False
    return not (
        offer.status in EXPIRING_OFFER_STATUSES and offer.expires_at <= timezone.now()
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


def rank_python(channels, min_subscribers, ordering):
    """구독자 기준은 JSON 메타데이터라 파이썬 단계에서 걸러 정렬한다.

    DB 필터로 후보를 먼저 줄인 뒤 호출하므로 현 규모에서 부담이 없다.
    채널이 수만 단위로 늘면 Channel에 구독자 수 컬럼을 비정규화한다.
    """
    ranked = list(channels)
    if min_subscribers is not None:
        ranked = [
            channel
            for channel in ranked
            if (count := subscriber_count(channel.metadata)) is not None
            and count >= min_subscribers
        ]
    if ordering == "subscribers_desc":
        ranked.sort(
            key=lambda c: (
                subscriber_count(c.metadata) is None,
                -(subscriber_count(c.metadata) or 0),
            )
        )
    return ranked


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


def company_queryset(user):
    """승인된 전체 광고주의 공개 디렉터리. 본인과 차단 관계만 제외한다."""
    query = BusinessAccount.objects.select_related("logo").defer("logo__content").filter(
        status=BusinessAccount.Status.REVIEW_APPROVED
    ).exclude(user=user)
    return exclude_blocked(query, user)


def is_open_campaign(campaign):
    """피드에 노출되는 공개 직접 거래 캠페인. 시장 목록과 같은 기준이다."""
    return (
        campaign.mode == "DIRECT"
        and campaign.published_at is not None
        and campaign.status in ACTIVE_CAMPAIGNS
    )


def company_item(business, campaigns, my_pitch=None, reputation=None):
    """광고주 디렉터리 1행. 담당자 연락처는 절대 싣지 않는다."""
    live = [c for c in campaigns if is_open_campaign(c)]
    open_campaigns = [
        {
            "id": str(c.pk),
            "title": c.title or c.brand,
            "budget_min": c.budget_min,
            "budget_max": c.budget_max,
        }
        for c in live
    ][:OPEN_CAMPAIGN_LIMIT]
    from .logos import logo_url

    return {
        "logo_url": logo_url(business),
        "id": business.pk,
        "name": business.name,
        "website": business.website,
        "verification": business.get_status_display(),
        "reputation": reputation
        if reputation is not None
        else business_reputation(business),
        "budget_min": min((c.budget_min for c in live), default=None),
        "budget_max": max((c.budget_max for c in live), default=None),
        "open_campaigns": open_campaigns,
        "my_pitch": (
            {
                "offer_id": str(my_pitch.pk),
                "channel_id": str(my_pitch.channel_id),
                "status": my_pitch.status,
                "status_label": my_pitch.get_status_display(),
                "expires_at": my_pitch.expires_at,
            }
            if my_pitch
            else None
        ),
    }


def own_pitches(user, businesses):
    """광고주별 최신 역제안 1건. 채널이 달라도 광고주당 1스레드로 본다."""
    pitches = {}
    for offer in (
        MatchOffer.objects.filter(
            channel__user=user,
            campaign__business__in=businesses,
            source="CREATOR_PITCHED",
        )
        .order_by("-created_at")
        .select_related("campaign")
    ):
        pitches.setdefault(offer.campaign.business_id, offer)
    return pitches
