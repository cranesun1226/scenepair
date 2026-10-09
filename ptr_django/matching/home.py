"""인플루언서 홈: 포투런이 새로 확인한 PPL과 광고주 흐름.

모든 수치는 포투런이 확인한 시각 기준이며 YouTube 전체 광고를 뜻하지 않는다.
"""

from datetime import timedelta

from django.db.models import Count, DateTimeField, Max, Min, Q
from django.db.models.functions import Cast, Coalesce
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_GET

from creators.views import require_verified_creator

from .advertisers import evidence_data, logo_url, visible_advertisers, visible_ppl_q
from .api import surface_api
from .models import CompanyAdvertisingEvidence
from .search import evidence_match_q, search_terms, weekly_keywords

FEED_LIMIT = 9
RANK_LIMIT = 5
NEW_BRAND_LIMIT = 4
WINDOW_DAYS = 7


def advertiser_brief(entry):
    return {"id": str(entry.pk), "name": entry.name, "logo_url": logo_url(entry)}


def last_collection():
    from automation.models import CollectionJob

    job = (
        CollectionJob.objects.filter(kind="automatic", status__in=["COMPLETE", "PARTIAL"])
        .order_by("-updated_at")
        .only("updated_at")
        .first()
    )
    return job.updated_at if job else None


def feed_evidence(entries):
    """표시 가능한 YouTube PPL 근거를 포투런이 확인한 시각의 최신순으로."""
    return (
        CompanyAdvertisingEvidence.objects.filter(
            visible_ppl_q(prefix=""), entry__in=entries.values("pk")
        )
        .select_related("entry__logo", "research_context", "candidate", "automatic_context__brand")
        .defer("entry__logo__content")
        # 자동 확인은 검증 시각, 사람 검수는 검수 시각, 그 밖에는 확인일로 정렬한다.
        .annotate(
            confirmed_at=Coalesce(
                "automatic_context__verified_at",
                "research_context__reviewed_at",
                Cast("checked_on", DateTimeField()),
            )
        )
        .order_by("-confirmed_at", "-pk")
    )


def video_item(item):
    from .search import KEYWORD_CHIPS

    data = evidence_data(item)
    return {
        **data,
        "keywords": data.get("keywords", [])[:KEYWORD_CHIPS],
        "confirmed_at": item.confirmed_at,
        "advertiser": advertiser_brief(item.entry),
    }


def recent_confirmation(now):
    """최근 24시간 확인. 확인일만 있는 근거는 오늘 확인한 경우만 센다."""
    cut = now - timedelta(hours=24)
    return (
        Q(automatic_context__verified_at__gte=cut)
        | Q(automatic_context__isnull=True, research_context__reviewed_at__gte=cut)
        | Q(
            automatic_context__isnull=True,
            research_context__isnull=True,
            checked_on__gte=timezone.localdate(now),
        )
    )


def home_data(user):
    now = timezone.now()
    since = timezone.localdate() - timedelta(days=WINDOW_DAYS - 1)
    entries = visible_advertisers(summary=True).exclude(linked_business__user=user)
    evidence = feed_evidence(entries)
    recent = visible_ppl_q() & Q(evidence__checked_on__gte=since)
    brands = (
        entries.annotate(
            recent_videos=Count("evidence", filter=recent, distinct=True),
            recent_channels=Count(
                "evidence__channel_name",
                filter=recent & ~Q(evidence__channel_name=""),
                distinct=True,
            ),
            last_checked_on=Max("evidence__checked_on", filter=visible_ppl_q()),
        )
        .filter(recent_videos__gt=0)
        .order_by("-recent_videos", "-recent_channels", "-last_checked_on", "pk")[:RANK_LIMIT]
    )
    newcomers = (
        entries.annotate(first_checked_on=Min("evidence__checked_on", filter=visible_ppl_q()))
        .filter(first_checked_on__gte=since)
        .order_by("-first_checked_on", "-published_at", "pk")[:NEW_BRAND_LIMIT]
    )
    return {
        "updated_at": last_collection(),
        "window_days": WINDOW_DAYS,
        "feed": {
            "new_24h": evidence.filter(recent_confirmation(now)).count(),
            "items": [video_item(item) for item in evidence[:FEED_LIMIT]],
        },
        "brands": [
            {
                "advertiser": advertiser_brief(entry),
                "videos": entry.recent_videos,
                "channels": entry.recent_channels,
                "last_checked_on": entry.last_checked_on,
            }
            for entry in brands
        ],
        "keywords": {
            "days": WINDOW_DAYS,
            **weekly_keywords(entries, now - timedelta(days=WINDOW_DAYS)),
        },
        "new_brands": [
            {"advertiser": advertiser_brief(entry), "first_checked_on": entry.first_checked_on}
            for entry in newcomers
        ],
    }


@surface_api("creator")
@require_GET
def home_view(request):
    require_verified_creator(request.user)
    return JsonResponse(home_data(request.user))


@surface_api("creator")
@require_GET
def video_search_view(request):
    """키워드·제품·브랜드·영상 제목으로 찾은 PPL 영상. 확인 시각의 최신순이다."""
    from .discovery import parse_page

    require_verified_creator(request.user)
    limit, offset = parse_page(request.GET)
    term, compact = search_terms(request.GET.get("q", ""))
    entries = visible_advertisers(summary=True).exclude(linked_business__user=request.user)
    evidence = feed_evidence(entries)
    if term:
        evidence = evidence.filter(evidence_match_q(term, compact) | Q(entry__name__icontains=term))
    total = evidence.count()
    return JsonResponse(
        {
            "videos": [video_item(item) for item in evidence[offset : offset + limit]],
            "total": total,
            "limit": limit,
            "offset": offset,
        }
    )
