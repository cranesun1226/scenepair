"""공통 검색 계획. 열람권은 SQL 필터·순위·건수에 관여하지 않는다."""

from datetime import timedelta
from decimal import Decimal, InvalidOperation
from types import SimpleNamespace

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db.models import (
    BigIntegerField,
    Case,
    Count,
    F,
    FilteredRelation,
    FloatField,
    OuterRef,
    Q,
    Subquery,
    Sum,
    Value,
    When,
    Window,
)
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import Cast, RowNumber
from django.utils import timezone

from billing.access import access_data, access_map, mask_metrics
from billing.limits import check_search_limit
from config.performance import JsonResponse
from creators.models import DiscoveryAudience

from .audience import (
    ADULT_AGES,
    audience_ready,
    current_consent_version,
    parse_target,
    report_payloads,
)
from .constants import PPL_TYPE_ORDER, PPL_TYPES
from .discovery import (
    open_offer_q,
    parse_optional_int,
    parse_page,
    parse_ppl_types,
    price_contains_q,
)
from .models import InquiryThread, MatchOffer

ORDERINGS = {
    "updated",
    "fee_asc",
    "fee_desc",
    "cpv_asc",
    "cpv_desc",
    "target_share_desc",
    "target_cpv_asc",
    "target_cpv_desc",
}


def numeric(query, key, maximum=None):
    raw = query.get(key)
    if raw in (None, ""):
        return None
    try:
        value = Decimal(str(raw))
    except (InvalidOperation, ValueError):
        raise ValidationError("수치 조건을 확인해 주세요.") from None
    if (
        not value.is_finite()
        or value < 0
        or value > (maximum if maximum is not None else Decimal("1000000000000"))
    ):
        raise ValidationError("수치 조건을 확인해 주세요.")
    return float(value)


def bounds(query, prefix, integer=False, maximum=None):
    parser = (
        (lambda key: parse_optional_int(query.get(key), "수치 조건"))
        if integer
        else (lambda key: numeric(query, key, maximum))
    )
    low, high = parser(prefix + "_min"), parser(prefix + "_max")
    if integer and any(value is not None and value > 1000000000000 for value in (low, high)):
        raise ValidationError("수치 조건의 범위를 확인해 주세요.")
    if low is not None and high is not None and low > high:
        raise ValidationError("최대값은 최소값 이상이어야 합니다.")
    return low, high


def build_prices(user, query, channel_ids=None):
    from .views import price_queryset

    ages, gender = parse_target(query)
    if not ages and gender != "all":
        ages = ADULT_AGES
    target = bool(ages)
    ordering = str(query.get("ordering") or "cpv_asc")
    if ordering not in ORDERINGS:
        raise ValidationError("정렬 조건을 확인해 주세요.")
    fee_low, fee_high = bounds(query, "fee", integer=True)
    ranges = {
        name: bounds(query, name, maximum=100 if name == "target_share" else None)
        for name in ("cpv", "target_cpv", "target_share")
    }
    sub_low, sub_high = bounds(query, "subscriber", integer=True)
    if not target and (
        ordering.startswith("target_")
        or any(v is not None for name in ("target_cpv", "target_share") for v in ranges[name])
    ):
        raise ValidationError("타깃 조건에 연령 또는 성별을 선택해 주세요.")
    if target and not settings.ADVERTISER_AUDIENCE_ENABLED:
        raise ValidationError("현재 타깃 분석을 제공하지 않습니다.")
    prices = price_queryset(user)
    if channel_ids is not None:
        prices = prices.filter(profile__channel_id__in=channel_ids)
    if query.get("channel_id"):
        prices = prices.filter(profile__channel_id=query["channel_id"])
    keyword = str(query.get("keyword", "")).strip()[:120]
    if keyword:
        prices = prices.filter(profile__channel__metadata__title__icontains=keyword)
    codes = parse_ppl_types(query)
    if codes:
        prices = prices.filter(ppl_type__in=codes)
    prices = prices.filter(price_contains_q("amount", fee_low, fee_high))
    if str(query.get("hide_contacted", "")).lower() in {"1", "true"}:
        from .inquiries import active_q

        offers = MatchOffer.objects.filter(
            open_offer_q(), advertiser__linked_business__user=user
        ).values("channel_id")
        inquiries = InquiryThread.objects.filter(
            active_q(), advertiser__linked_business__user=user
        ).values("channel_id")
        prices = prices.exclude(profile__channel_id__in=offers).exclude(
            profile__channel_id__in=inquiries
        )
    fresh = timezone.now() - timedelta(days=30)
    allowed = Q(
        profile__channel__status="CONNECTED",
        profile__consented_at__isnull=False,
        profile__analytics_consent_version=current_consent_version(),
        profile__analytics_consented_at__isnull=False,
    )
    prices = (
        prices.annotate(
            _content_type=Case(
                When(ppl_type="SHORTS", then=Value("SHORTS")), default=Value("VIDEO_ON_DEMAND")
            ),
            # (채널, 콘텐츠 유형) 유일성을 사용해 최신 지표를 한 번만 연결한다.
            # 각 지표와 타깃 수식에 같은 상관 서브쿼리를 반복 삽입하지 않는다.
        )
        .annotate(
            _metric_row=FilteredRelation(
                "profile__channel__discovery_metrics",
                condition=Q(
                    profile__channel__discovery_metrics__content_type=F("_content_type"),
                    profile__channel__discovery_metrics__generation=F(
                        "profile__channel__data_generation"
                    ),
                    profile__channel__discovery_metrics__collected_at__gt=fresh,
                    profile__channel__discovery_metrics__sample_count__gt=0,
                ),
            ),
        )
        .annotate(
            _metric_id=Case(When(allowed, then=F("_metric_row__pk"))),
            _view_sum=Case(When(allowed, then=F("_metric_row__view_sum"))),
            _sample_count=Case(When(allowed, then=F("_metric_row__sample_count"))),
            _collected_at=Case(When(allowed, then=F("_metric_row__collected_at"))),
        )
    )
    prices = prices.annotate(
        _cpv=Case(
            When(
                allowed & Q(_view_sum__gt=0),
                then=F("amount") * 1.0 * F("_sample_count") / F("_view_sum"),
            ),
            default=None,
            output_field=FloatField(),
        )
    )
    share = DiscoveryAudience.objects.filter(
        metric_id=OuterRef("_metric_id"),
        metric__audience_available=True,
        metric__audience_at__gt=fresh,
        age_group__in=ages,
    )
    if gender != "all":
        share = share.filter(gender=gender)
    totals = share.values("metric_id").annotate(
        total=Sum("percentage"),
        cells=Count("pk", filter=Q(gender__in=["female", "male"]) if gender == "all" else Q()),
    )
    shares = totals.values("total")[:1]
    if target:
        prices = prices.annotate(_target_cells=Subquery(totals.values("cells")[:1]))
    from compliance.sharing import private_channels

    consent = allowed & Q(profile__channel_id__in=private_channels(user, "target_metrics"))
    prices = prices.annotate(
        _target_share=Case(
            When(
                consent & Q(_target_cells=len(ages) * (2 if gender == "all" else 1)),
                then=Subquery(shares, output_field=FloatField()),
            ),
            default=None,
            output_field=FloatField(),
        )
        if target
        else Value(None, output_field=FloatField())
    )
    # 요청한 셀이 빠진 경우는 미제공이다. 명시적인 0% 행과 구분한다.
    if target:
        prices = prices.annotate(
            _audience_ready=Case(
                When(
                    allowed
                    & Q(_metric_row__audience_available=True, _metric_row__audience_at__gt=fresh),
                    then=F("_metric_row__pk"),
                )
            )
        ).annotate(
            _target_share=Case(
                When(_audience_ready__isnull=False, then=F("_target_share")),
                default=None,
                output_field=FloatField(),
            )
        )
    prices = prices.annotate(
        _target_cpv=Case(
            When(
                _cpv__isnull=False, _target_share__gt=0, then=F("_cpv") * 100.0 / F("_target_share")
            ),
            default=None,
            output_field=FloatField(),
        )
    )
    for name, (low, high) in ranges.items():
        if low is not None:
            prices = prices.filter(**{f"_{name}__gte": low})
        if high is not None:
            prices = prices.filter(**{f"_{name}__lte": high})
    if sub_low is not None or sub_high is not None:
        # JSON에 비공개·파손 값이 있으면 NULL로 둔다. 숫자 문자열만 cast한다.
        prices = prices.annotate(
            _subscribers=Case(
                When(
                    profile__channel__metadata__subscriber_count__regex=r"^\d{1,15}$",
                    then=Cast(
                        KeyTextTransform("subscriber_count", "profile__channel__metadata"),
                        BigIntegerField(),
                    ),
                ),
                default=None,
                output_field=BigIntegerField(),
            )
        )
        if sub_low is not None:
            prices = prices.filter(_subscribers__gte=sub_low)
        if sub_high is not None:
            prices = prices.filter(_subscribers__lte=sub_high)
    return prices, ordering, target


def order_prices(prices, ordering):
    field = {
        "fee_asc": "amount",
        "fee_desc": "amount",
        "cpv_asc": "_cpv",
        "cpv_desc": "_cpv",
        "target_cpv_asc": "_target_cpv",
        "target_cpv_desc": "_target_cpv",
        "target_share_desc": "_target_share",
    }.get(ordering)
    if field:
        direction = (
            F(field).desc(nulls_last=True)
            if ordering.endswith("_desc")
            else F(field).asc(nulls_last=True)
        )
        return prices.order_by(
            direction, "-profile__updated_at", "profile__channel_id", "ppl_type", "pk"
        )
    return prices.order_by(
        "-profile__updated_at", "amount", "profile__channel_id", "ppl_type", "pk"
    )


def representative_prices(user, query, channel_ids=None):
    prices, ordering, target = build_prices(user, query, channel_ids)
    # 먼저 같은 PPL 행에 모든 범위 조건을 적용하고 채널별 대표를 선택한다.
    ordered = order_prices(prices, ordering)
    result = order_prices(
        prices.annotate(
            _rank=Window(
                expression=RowNumber(),
                partition_by=[F("profile__channel_id")],
                order_by=list(ordered.query.order_by),
            )
        ).filter(_rank=1),
        ordering,
    )
    return result, target


def metric_status(price, target):
    if price._cpv is None:
        return "CPV_UNAVAILABLE"
    if target and price._target_cpv is None:
        return "TARGET_UNAVAILABLE"
    return "AVAILABLE"


def unpriced_channels(user, query, channel_ids=None):
    from .views import creator_queryset

    channels = creator_queryset(user).filter(collaboration__prices__isnull=True)
    if channel_ids is not None:
        channels = channels.filter(pk__in=channel_ids)
    if any(
        query.get(key) not in (None, "")
        for key in (
            "fee_min",
            "fee_max",
            "cpv_min",
            "cpv_max",
            "target_cpv_min",
            "target_cpv_max",
            "target_share_min",
            "target_share_max",
        )
    ) or parse_ppl_types(query):
        return channels.none()
    if query.get("channel_id"):
        channels = channels.filter(pk=query["channel_id"])
    if query.get("keyword"):
        channels = channels.filter(metadata__title__icontains=str(query["keyword"]).strip()[:120])
    low, high = bounds(query, "subscriber", integer=True)
    if low is not None or high is not None:
        channels = channels.annotate(
            _subscribers=Case(
                When(
                    metadata__subscriber_count__regex=r"^\d{1,15}$",
                    then=Cast(KeyTextTransform("subscriber_count", "metadata"), BigIntegerField()),
                ),
                default=None,
                output_field=BigIntegerField(),
            )
        )
        if low is not None:
            channels = channels.filter(_subscribers__gte=low)
        if high is not None:
            channels = channels.filter(_subscribers__lte=high)
    if str(query.get("hide_contacted", "")).lower() in {"1", "true"}:
        from .inquiries import active_q

        channels = channels.exclude(
            pk__in=MatchOffer.objects.filter(
                open_offer_q(), advertiser__linked_business__user=user
            ).values("channel_id")
        )
        channels = channels.exclude(
            pk__in=InquiryThread.objects.filter(
                active_q(), advertiser__linked_business__user=user
            ).values("channel_id")
        )
    return channels.order_by("-collaboration__updated_at", "pk")


def empty_price(channel):
    return SimpleNamespace(
        pk=None,
        profile=channel.collaboration,
        ppl_type=None,
        amount=None,
        _cpv=None,
        _target_cpv=None,
        _target_share=None,
        _view_sum=None,
        _sample_count=None,
        _collected_at=None,
        _metric_id=None,
    )


def candidate_page(user, query, limit=None, offset=0, channel_ids=None):
    prices, target = representative_prices(user, query, channel_ids)
    empty = unpriced_channels(user, query, channel_ids)
    priced_count, empty_count = prices.count(), empty.count()
    if limit is None:
        selected = list(prices) + [empty_price(c) for c in empty]
    else:
        selected = list(prices[offset : offset + limit]) if offset < priced_count else []
        remaining = limit - len(selected)
        empty_offset = max(0, offset - priced_count)
        if remaining:
            selected.extend(empty_price(c) for c in empty[empty_offset : empty_offset + remaining])
    return selected, priced_count + empty_count, target


def price_payload(price):
    return {
        "ppl_type": price.ppl_type,
        "ppl_type_label": PPL_TYPES[price.ppl_type]["label"] if price.ppl_type else None,
        "price": price.amount,
        "cpv": price._cpv,
        "target_cpv": price._target_cpv,
        "target_share": price._target_share,
        "avg_views": price._view_sum / price._sample_count
        if price._view_sum is not None and price._sample_count
        else None,
        "sample_count": price._sample_count,
    }


def directory(request, detail_id=None, legacy=False):
    from .directory_services import ensure_business_advertiser
    from .inquiries import directory_contacts
    from .services import creator_reputation_map
    from .views import creator_base, own_proposals, proposal_item, require_verified_business

    check_search_limit(request)
    business = require_verified_business(request.user)
    limit, offset = parse_page(request.GET)
    selected, total, target = candidate_page(
        request.user,
        request.GET,
        1 if detail_id else limit,
        0 if detail_id else offset,
        [detail_id] if detail_id else None,
    )
    if detail_id and not selected:
        # 조건 미등록·미산정 채널도 공개 기본 정보는 열 수 있다.
        from .views import creator_queryset

        channel = creator_queryset(request.user).get(pk=detail_id)
        accesses = access_map(business, [channel.pk])
        item = {
            **creator_base(channel),
            "prices": [],
            "reports": {},
            "videos": [],
            "avg_views": None,
            "target_share": None,
            "target_cpv": None,
            "metric_status": "CPV_UNAVAILABLE",
        }
        return JsonResponse({"creator": mask_metrics(item, access_data(channel.pk, accesses))})
    channels = [price.profile.channel for price in selected]
    accesses = access_map(business, [channel.pk for channel in channels])
    advertiser = ensure_business_advertiser(business)
    reputations = creator_reputation_map(channels)
    mine = own_proposals(advertiser, channels)
    contacts = directory_contacts(
        request, "business", channel_ids=[channel.pk for channel in channels]
    )
    all_prices, _, _ = build_prices(request.user, request.GET, [c.pk for c in channels])
    by_channel = {}
    for price in all_prices:
        by_channel.setdefault(price.profile.channel_id, []).append(price_payload(price))
    items = []
    for price in selected:
        channel = price.profile.channel
        access = access_data(channel.pk, accesses)
        payload = {
            **creator_base(channel, reputations.get(channel.pk)),
            **price_payload(price),
            "primary_ppl_type": price.ppl_type,
            "prices": sorted(
                by_channel.get(channel.pk, []), key=lambda p: PPL_TYPE_ORDER.index(p["ppl_type"])
            ),
            "avg_views_at": price._collected_at,
            "metric_status": metric_status(price, target),
            "my_proposal": proposal_item(mine.get(channel.pk)),
            "contact_thread": contacts.get(str(channel.pk)),
            "can_start_chat": access["state"] in {"ACTIVE", "FREE"}
            and channel.status == "CONNECTED",
        }
        if detail_id:
            payload["reports"] = (
                report_payloads(channel, user=request.user)
                if access["state"] in {"ACTIVE", "FREE"}
                else {}
            )
            payload["videos"] = (
                [
                    {
                        "youtube_id": v.youtube_id,
                        "title": v.metadata.get("title"),
                        "view_count": v.metadata.get("view_count"),
                        "published_at": v.metadata.get("published_at"),
                    }
                    for v in channel.videos.order_by("-metadata__published_at")[:8]
                ]
                if access["state"] in {"ACTIVE", "FREE"}
                and channel.status == "CONNECTED"
                and audience_ready(channel, request.user)
                else []
            )
            if (
                access["state"] in {"ACTIVE", "FREE"}
                and audience_ready(channel, request.user)
                and price._metric_id
            ):
                payload["type_audience"] = [
                    {
                        "ageGroup": a.age_group,
                        "gender": a.gender,
                        "viewerPercentage": float(a.percentage),
                    }
                    for a in DiscoveryAudience.objects.filter(
                        metric_id=price._metric_id,
                        metric__audience_available=True,
                        metric__audience_at__gt=timezone.now() - timedelta(days=30),
                    ).order_by("age_group", "gender")
                ]
                payload["type_audience_at"] = price._collected_at
        items.append(mask_metrics(payload, access))
    if detail_id:
        return JsonResponse({"creator": items[0]})
    return JsonResponse(
        {
            "creators": items,
            "total": total,
            "limit": limit,
            "offset": offset,
            "analytics_enabled": settings.ADVERTISER_AUDIENCE_ENABLED,
            "monetization_enabled": True,
        }
    )
