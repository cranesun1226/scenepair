"""인플루언서 홈: 게시일순 PPL 영상과 현재 공개 표본의 브랜드·주제.

집계는 포투런의 공개 가능한 표본이며 YouTube 전체 광고를 뜻하지 않는다.
"""

from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db.models import Case, Count, DateTimeField, F, Max, Min, Q, When
from django.db.models.functions import Cast, Coalesce
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_GET

from automation.ppl_categories import CLASSIFICATION_VERSION, PREFIX, classify_relation
from creators.views import require_verified_creator

from .advertisers import evidence_data, logo_url, visible_advertisers, visible_ppl_q
from .api import surface_api
from .home_market import market_data, ranking_page, topic_video_ids
from .models import CompanyAdvertisingEvidence, CompanyDirectoryEntry
from .ppl import canonical_evidence, video_count, video_page_ids
from .search import evidence_match_q, search_terms, title_visible_q, weekly_keywords
from .video_identity import canonical_video_id

FEED_LIMIT = 9
RANK_LIMIT = 5
NEW_BRAND_LIMIT = 4
WINDOW_DAYS = 7
FEED_CANDIDATE_LIMIT = 128


def advertiser_brief(entry):
    return {
        "id": str(entry.pk),
        "name": entry.name,
        "logo_url": logo_url(entry),
        "origin": entry.origin,
    }


def visible_briefs(user, entry_ids):
    """집계에서 선택한 기업도 이름·로고를 읽을 때 현재 공개/자기 계정 정책을 확인한다."""
    return {
        entry.pk: advertiser_brief(entry)
        for entry in visible_advertisers(summary=True, entry_ids=entry_ids)
        .exclude(linked_business__user=user)
        .prefetch_related(None)
        .select_related(None)
        .select_related("logo")
        .only("name", "origin", "logo__version")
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


def feed_evidence(entries=None):
    """공개 가능한 PPL을 게시일순으로. 만료되어 숨기는 게시일은 정렬에도 쓰지 않는다."""
    evidence = CompanyAdvertisingEvidence.objects.filter(visible_ppl_q(prefix=""))
    if entries is not None:
        evidence = evidence.filter(entry__in=entries.values("pk"))
    return (
        evidence.select_related(
            "entry__logo",
            "research_context",
            "candidate",
            "automatic_context__brand",
        )
        .only(
            "entry_id",
            "entry__name",
            "entry__origin",
            "entry__logo__version",
            "source",
            "url",
            "video_id",
            "title",
            "channel_name",
            "published_on",
            "checked_on",
            "candidate_id",
            "candidate__collected_at",
            "research_context__evidence_id",
            "research_context__product",
            "research_context__timestamp_seconds",
            "research_context__api_metadata_expires_at",
            "automatic_context__evidence_id",
            "automatic_context__brand_id",
            "automatic_context__brand__brand",
            "automatic_context__product",
            "automatic_context__excerpt",
            "automatic_context__keywords",
            "automatic_context__source_links",
            "automatic_context__promoted_names",
            "automatic_context__category_version",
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


def video_item(items, category=""):
    """한 영상의 공개 광고주를 전부 보존하되 같은 기업의 여러 홍보명은 한 행으로."""
    from .search import KEYWORD_CHIPS

    if category:

        def matches(item):
            automatic = getattr(item, "automatic_context", None)
            if automatic and automatic.category_version == CLASSIFICATION_VERSION:
                return bool(item.metadata_current and item.category_match)
            return bool(
                item.metadata_current
                and automatic
                and category
                in classify_relation(
                    product=automatic.product,
                    keywords=automatic.keywords,
                    excerpt=automatic.excerpt,
                    brand=automatic.brand.brand,
                    promoted_names=automatic.promoted_names,
                )
            )

        items = sorted(items, key=lambda item: not matches(item))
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


def home_entries(user):
    # 공개 여부의 상관 서브쿼리는 요청당 한 번만 평가한다. 원문이나 계정 정보 없이
    # ID만 메모리에 두고 이후 영상/집계 쿼리가 동일한 공개 집합을 재사용한다.
    ids = list(
        visible_advertisers(summary=True)
        .exclude(linked_business__user=user)
        .order_by()
        .values_list("pk", flat=True)
    )
    return CompanyDirectoryEntry.objects.filter(pk__in=ids)


def recent_home_feed(user):
    """최근 구간의 정렬된 짧은 후보만으로 첫 화면이 확정되는 경우 전체 집계를 미룬다."""
    from .home_candidates import current_video_groups, remember_candidates

    since = timezone.localdate() - timedelta(days=WINDOW_DAYS - 1)
    candidates = list(
        feed_evidence()
        .filter(published_on__gte=since, visible_published_on__gte=since)
        .values_list("entry_id", "url")[:FEED_CANDIDATE_LIMIT]
    )
    visible_ids = set(
        visible_advertisers(entry_ids={entry_id for entry_id, _ in candidates})
        .exclude(linked_business__user=user)
        .values_list("pk", flat=True)
    )
    video_ids = list(
        dict.fromkeys(
            video_id
            for entry_id, url in candidates
            if entry_id in visible_ids and (video_id := canonical_video_id(url))
        )
    )
    if len(video_ids) <= FEED_LIMIT:
        return None
    groups = current_video_groups(user, video_ids[:FEED_LIMIT])
    if len(groups) != FEED_LIMIT:
        return None
    metadata = {"updated_at": last_collection(), "window_days": WINDOW_DAYS, "has_more": True}
    remember_candidates(user, groups, metadata)
    return feed_response(metadata, groups)


def home_feed(evidence, now, *, user, cache_candidates=False):
    from .home_candidates import current_video_groups, remember_candidates

    counts = evidence.order_by().aggregate(
        total=Count("_video_id", distinct=True),
        recent=Count("_video_id", distinct=True, filter=recent_confirmation(now)),
    )
    metadata = {
        "updated_at": last_collection(),
        "window_days": WINDOW_DAYS,
        "total": counts["total"],
        "new_24h": counts["recent"],
    }
    # 선택한 기업이 집계 이후 비공개/탈퇴한 경우에도 원문 직전에 같은 정책을 검증한다.
    groups = current_video_groups(user, video_page_ids(evidence, limit=FEED_LIMIT))
    if cache_candidates:
        metadata["has_more"] = bool(groups) and counts["total"] > len(groups)
        remember_candidates(user, groups, metadata)
    return feed_response(metadata, groups)


def feed_response(metadata, groups):
    return {
        **{key: value for key, value in metadata.items() if key != "new_24h"},
        "feed": {
            **({"new_24h": metadata["new_24h"]} if "new_24h" in metadata else {}),
            "items": [video_item(items) for items in groups],
        },
    }


def home_insights(entries, evidence, now, *, user):
    since = timezone.localdate() - timedelta(days=WINDOW_DAYS - 1)
    recent = Q(checked_on__gte=since)
    ranked = list(
        evidence.order_by()
        .values("entry_id")
        .annotate(
            videos=Count("_video_id", filter=recent, distinct=True),
            channels=Count("channel_name", filter=recent & ~Q(channel_name=""), distinct=True),
            last_checked_on=Max("checked_on"),
        )
        .filter(videos__gt=0)
        .order_by("-videos", "-channels", "-last_checked_on", "entry_id")[:RANK_LIMIT]
    )
    newcomers = list(
        evidence.order_by()
        .values("entry_id")
        .annotate(first_checked_on=Min("checked_on"))
        .filter(first_checked_on__gte=since)
        .order_by("-first_checked_on", "-entry__published_at", "entry_id")[:NEW_BRAND_LIMIT]
    )
    briefs = visible_briefs(user, {row["entry_id"] for row in ranked + newcomers})
    return {
        "market": market_data(evidence, user=user),
        "brands": [
            {
                "advertiser": briefs[row["entry_id"]],
                "videos": row["videos"],
                "channels": row["channels"],
                "last_checked_on": row["last_checked_on"],
            }
            for row in ranked
            if row["entry_id"] in briefs
        ],
        "keywords": {
            "days": WINDOW_DAYS,
            **weekly_keywords(entries, now - timedelta(days=WINDOW_DAYS)),
        },
        "new_brands": [
            {"advertiser": briefs[row["entry_id"]], "first_checked_on": row["first_checked_on"]}
            for row in newcomers
            if row["entry_id"] in briefs
        ],
    }


def home_data(user, section=""):
    now = timezone.now()
    if section == "feed":
        from .home_candidates import current_candidates

        current = current_candidates(user)
        if current is not None:
            return feed_response(*current)
        recent = recent_home_feed(user)
        if recent is not None:
            return recent
    entries = home_entries(user)
    evidence = canonical_evidence(feed_evidence(entries))
    if section == "feed":
        return home_feed(evidence, now, user=user, cache_candidates=True)
    if section == "insights":
        return home_insights(entries, evidence, now, user=user)
    return {
        **home_feed(evidence, now, user=user),
        **home_insights(entries, evidence, now, user=user),
    }


@surface_api("creator")
@require_GET
def home_view(request):
    require_verified_creator(request.user)
    return JsonResponse(home_data(request.user, request.GET.get("section", "")))


@surface_api("creator")
@require_GET
def home_rankings_view(request):
    from .discovery import parse_page

    require_verified_creator(request.user)
    sort = request.GET.get("sort", "channels")
    if sort not in {"channels", "videos"}:
        raise ValidationError("광고주 순위 기준을 확인해 주세요.")
    _, offset = parse_page(request.GET)
    evidence = feed_evidence(home_entries(request.user))
    return JsonResponse(ranking_page(evidence, user=request.user, sort=sort, offset=offset))


@surface_api("creator")
@require_GET
def video_search_view(request):
    """키워드·제품·브랜드·채널로 찾은 PPL. 분야 선택은 집계와 같은 광고 관계 분류다."""
    from .discovery import parse_page
    from .home_candidates import current_video_groups

    require_verified_creator(request.user)
    limit, offset = parse_page(request.GET)
    term, compact = search_terms(request.GET.get("q", ""))
    evidence = canonical_evidence(feed_evidence(home_entries(request.user)))
    if term:
        matched = evidence.filter(
            evidence_match_q(term, compact)
            | Q(entry__name__icontains=term)
            | Q(channel_name__icontains=term) & title_visible_q()
        )
        # 비싼 키워드/제목 일치는 요청당 한 번만 실행하고 집계·페이지 조회에서 재사용한다.
        matched_ids = list(matched.order_by().values_list("_video_id", flat=True).distinct())
        evidence = evidence.filter(_video_id__in=matched_ids)
    topic = request.GET.get("topic", "")[:120]
    if topic:
        matched_topic = topic_video_ids(evidence, topic)
        evidence = evidence.filter(_video_id__in=matched_topic)
    total = video_count(evidence)
    category = topic[len(PREFIX) :] if topic.startswith(PREFIX) else ""
    groups = current_video_groups(
        request.user, video_page_ids(evidence, offset=offset, limit=limit), category=category
    )
    return JsonResponse(
        {
            "videos": [video_item(items, category) for items in groups],
            "total": total,
            "limit": limit,
            "offset": offset,
        }
    )
