"""양방향 탐색(기업·크리에이터·캠페인) 목록의 공통 필터·정렬·페이지네이션."""

from django.core.exceptions import ValidationError
from django.db.models import Count, Max, Q
from django.utils import timezone

from creators.models import Channel

from .constants import CATEGORIES, CONTENT_FORMATS
from .models import BusinessAccount, MatchOffer
from .services import ACTIVE_CAMPAIGNS, business_reputation

CLOSED_OFFER_STATUSES = {"DECLINED", "WITHDRAWN", "EXPIRED"}
EXPIRING_OFFER_STATUSES = {"APPLIED", "SENT", "COUNTER", "INTERESTED"}

CREATOR_ORDERINGS = {"updated", "fee_asc", "fee_desc", "subscribers_desc"}
CAMPAIGN_ORDERINGS = {"published", "budget_asc", "budget_desc"}
COMPANY_ORDERINGS = {"recent_campaign", "completed_desc", "name"}

OPEN_CAMPAIGN_LIMIT = 5


def parse_page(params):
    """limit/offset을 검증한다. 기존 탐색 API와 같은 범위를 사용한다."""
    try:
        limit = min(max(int(params.get("limit", 20)), 1), 50)
        offset = max(int(params.get("offset", 0)), 0)
    except (TypeError, ValueError):
        raise ValidationError("목록 위치를 확인해 주세요.") from None
    return limit, offset


def blocked_user_ids(user):
    """어느 한쪽이라도 차단한 상대의 회원 ID. 디렉터리 노출 제외에 쓴다."""
    from .models import Block

    return set(
        Block.objects.filter(user=user).values_list("blocked_user_id", flat=True)
    ) | set(Block.objects.filter(blocked_user=user).values_list("user_id", flat=True))


def split_choices(raw):
    return [item.strip() for item in str(raw or "").split(",") if item.strip()]


def validate_categories(values):
    if any(item not in CATEGORIES for item in values):
        raise ValidationError("업종을 목록에서 선택해 주세요.")
    return values


def validate_formats(values):
    if any(item not in CONTENT_FORMATS for item in values):
        raise ValidationError("콘텐츠 형식을 목록에서 선택해 주세요.")
    return values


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


def company_queryset(user):
    """승인된 전체 기업의 공개 디렉터리. 본인과 차단 관계만 제외한다."""
    return (
        BusinessAccount.objects.filter(status=BusinessAccount.Status.REVIEW_APPROVED)
        .exclude(user=user)
        .exclude(user_id__in=blocked_user_ids(user))
    )


def company_item(business, campaigns, my_pitch=None):
    """기업 디렉터리 1행. 담당자 연락처는 절대 싣지 않는다."""
    live = [c for c in campaigns if c.status != "DRAFT"]
    categories = sorted({c.category for c in live if c.category})
    formats = sorted({c.format for c in live if c.format})
    open_campaigns = [
        {
            "id": str(c.pk),
            "title": c.title or c.brand,
            "category": c.category,
            "format": c.format,
            "budget_min": c.budget_min,
            "budget_max": c.budget_max,
        }
        for c in campaigns
        if c.mode == "DIRECT"
        and c.published_at
        and c.status in ACTIVE_CAMPAIGNS
    ][:OPEN_CAMPAIGN_LIMIT]
    return {
        "id": business.pk,
        "name": business.name,
        "website": business.website,
        "verification": business.get_status_display(),
        "reputation": business_reputation(business),
        "categories": categories,
        "formats": formats,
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


def annotate_companies(query):
    return query.annotate(
        _last_published=Max("campaigns__published_at"),
        _completed=Count("campaigns", filter=Q(campaigns__status="COMPLETED")),
    )


def order_companies(query, ordering):
    if ordering == "completed_desc":
        return query.order_by("-_completed", "-_last_published", "name")
    if ordering == "name":
        return query.order_by("name")
    return query.order_by("-_last_published", "-_completed", "name")


def own_pitches(user, businesses):
    """기업별 최신 역제안 1건. 채널이 달라도 기업당 1스레드로 본다."""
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


def creator_public_queryset():
    """협업 참여에 동의한 연결 채널. 호출자가 본인·차단 제외를 덧붙인다."""
    return Channel.objects.select_related("collaboration").filter(
        status="CONNECTED",
        collaboration__available=True,
        collaboration__consented_at__isnull=False,
    )
