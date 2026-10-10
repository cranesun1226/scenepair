"""인플루언서 홈: 게시일순 PPL 영상과 현재 공개 표본의 브랜드·주제.

집계는 포투런의 공개 가능한 표본이며 YouTube 전체 광고를 뜻하지 않는다.
"""

from datetime import timedelta

from django.db.models import Case, Count, DateTimeField, F, Max, Min, Q, When
from django.db.models.functions import Cast, Coalesce
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_GET

from creators.views import require_verified_creator

from .advertisers import evidence_data, logo_url, visible_advertisers, visible_ppl_q
from .api import surface_api
from .home_market import market_data, topic_video_ids
from .models import CompanyAdvertisingEvidence
from .ppl import distinct_video_counts, grouped_evidence, video_index
from .search import evidence_match_q, search_terms, title_visible_q, weekly_keywords
from .video_identity import canonical_video_id

FEED_LIMIT = 9
RANK_LIMIT = 5
NEW_BRAND_LIMIT = 4
WINDOW_DAYS = 7


def advertiser_brief(entry):
    return {
        "id": str(entry.pk),
        "name": entry.name,
        "logo_url": logo_url(entry),
        "origin": entry.origin,
    }


def last_collection():
    from automation.models import CollectionJob

    job = (
        CollectionJob.objects.filter(
            kind="automatic", status__in=["RUNNING", "COMPLETE", "PARTIAL"]
        )
        .order_by("-updated_at")
        .only("updated_at")
        .first()
    )
    return job.updated_at if job else None


def feed_evidence(entries):
    """공개 가능한 PPL을 게시일순으로. 만료되어 숨기는 게시일은 정렬에도 쓰지 않는다."""
    return (
        CompanyAdvertisingEvidence.objects.filter(
            visible_ppl_q(prefix=""), entry__in=entries.values("pk")
        )
        .select_related(
            "entry__logo",
            "research_context",
            "candidate",
            "automatic_context__brand",
            "candidate__research_snapshot",
        )
        .defer(
            "entry__logo__content",
            "automatic_context__brand__payload",
            "automatic_context__brand__logo",
            "candidate__research_snapshot__payload",
        )
        # 자동 확인은 검증 시각, 사람 검수는 검수 시각, 그 밖에는 확인일로 정렬한다.
        .annotate(
            confirmed_at=Coalesce(
                "automatic_context__verified_at",
                "research_context__reviewed_at",
                Cast("checked_on", DateTimeField()),
            )
        )
        .annotate(
            visible_published_on=Case(
                When(title_visible_q(), then=F("published_on")), default=None
            ),
            metadata_current=Case(When(title_visible_q(), then=True), default=False),
        )
        .order_by(F("visible_published_on").desc(nulls_last=True), "-confirmed_at", "-pk")
    )


def video_item(items):
    """한 영상의 공개 광고주를 전부 보존하되 같은 기업의 여러 홍보명은 한 행으로."""
    from .search import KEYWORD_CHIPS

    first = items[0]
    data = evidence_data(first)
    advertisers = {}
    for item in items:
        relation = evidence_data(item)
        row = advertisers.setdefault(
            str(item.entry_id),
            {
                **advertiser_brief(item.entry),
                "promoted_names": [],
                "products": [],
                "keywords": [],
                "source_links": [],
            },
        )
        names = relation.get("promoted_names", []) or [relation.get("brand") or item.entry.name]
        for key, values in (
            ("promoted_names", names),
            ("products", [relation.get("product", "")]),
            ("keywords", relation.get("keywords", [])),
            ("source_links", relation.get("source_links", [])),
        ):
            for value in values:
                if value and value not in row[key]:
                    row[key].append(value)
    rows = list(advertisers.values())
    keywords = list(dict.fromkeys(value for row in rows for value in row["keywords"]))
    video_id = canonical_video_id(first.url)
    return {
        **data,
        "video_id": video_id,
        "url": f"https://www.youtube.com/watch?v={video_id}",
        "keywords": keywords[:KEYWORD_CHIPS],
        "confirmed_at": first.confirmed_at,
        "advertiser": advertiser_brief(first.entry),
        "advertisers": rows,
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
    groups = video_index(evidence)
    recent = visible_ppl_q() & Q(evidence__checked_on__gte=since)
    counts = distinct_video_counts(
        CompanyAdvertisingEvidence.objects.filter(
            visible_ppl_q(prefix=""), entry__in=entries.values("pk"), checked_on__gte=since
        )
    )
    brands = entries.annotate(
        recent_channels=Count(
            "evidence__channel_name",
            filter=recent & ~Q(evidence__channel_name=""),
            distinct=True,
        ),
        last_checked_on=Max("evidence__checked_on", filter=visible_ppl_q()),
    )
    brands = sorted(
        (entry for entry in brands if counts.get(entry.pk)),
        key=lambda entry: (
            -counts[entry.pk],
            -entry.recent_channels,
            -(entry.last_checked_on.toordinal() if entry.last_checked_on else 0),
            str(entry.pk),
        ),
    )[:RANK_LIMIT]
    for entry in brands:
        entry.recent_videos = counts[entry.pk]
    newcomers = (
        entries.annotate(first_checked_on=Min("evidence__checked_on", filter=visible_ppl_q()))
        .filter(first_checked_on__gte=since)
        .order_by("-first_checked_on", "-published_at", "pk")[:NEW_BRAND_LIMIT]
    )
    return {
        "updated_at": last_collection(),
        "market": market_data(evidence),
        "window_days": WINDOW_DAYS,
        "feed": {
            "new_24h": len(video_index(evidence.filter(recent_confirmation(now)))),
            "items": [
                video_item(items)
                for items in grouped_evidence(evidence, groups, list(groups)[:FEED_LIMIT])
            ],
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
    """키워드·제품·브랜드·채널로 찾은 PPL. 주제 선택은 집계와 같은 정확한 키워드 일치다."""
    from .discovery import parse_page

    require_verified_creator(request.user)
    limit, offset = parse_page(request.GET)
    term, compact = search_terms(request.GET.get("q", ""))
    entries = visible_advertisers(summary=True).exclude(linked_business__user=request.user)
    evidence = feed_evidence(entries)
    groups = video_index(evidence)
    if term:
        matched = video_index(
            evidence.filter(
                evidence_match_q(term, compact)
                | Q(entry__name__icontains=term)
                | Q(channel_name__icontains=term) & title_visible_q()
            )
        )
        keys = [video_id for video_id in groups if video_id in matched]
    else:
        keys = list(groups)
    topic = request.GET.get("topic", "")[:120]
    if topic:
        matched_topic = topic_video_ids(evidence, topic)
        keys = [video_id for video_id in keys if video_id in matched_topic]
    total = len(keys)
    return JsonResponse(
        {
            "videos": [
                video_item(items)
                for items in grouped_evidence(evidence, groups, keys[offset : offset + limit])
            ],
            "total": total,
            "limit": limit,
            "offset": offset,
        }
    )
