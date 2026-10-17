"""인플루언서 홈: 게시일순 PPL 영상과 현재 공개 표본의 브랜드·주제.

집계는 포투런의 공개 가능한 표본이며 YouTube 전체 광고를 뜻하지 않는다.
"""

from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db.models import Case, DateTimeField, F, Q, When
from django.db.models.expressions import RawSQL
from django.db.models.functions import Cast, Coalesce
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_GET

from automation.ppl_categories import CLASSIFICATION_VERSION, PREFIX, classify_relation
from creators.views import require_verified_creator

from .advertisers import (
    evidence_data,
    logo_url,
    public_advertiser_ids,
    visible_advertisers,
    visible_ppl_q,
)
from .api import surface_api
from .home_market import category_counts, market_data, ranking_page, topic_match_q
from .models import CompanyAdvertisingEvidence, CompanyDirectoryEntry
from .ppl import canonical_evidence, current_video_page_ids, video_membership_plan, video_page_plan
from .search import evidence_match_q, search_terms, title_visible_q
from .video_identity import canonical_video_id

FEED_LIMIT = 12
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
    from automation.models import CollectionBatch

    receipt = (
        CollectionBatch.objects.filter(job__kind="automatic")
        .filter(
            Q(counts__newly_public_videos__gt=0)
            | Q(counts__updated_public_videos__gt=0)
            | Q(counts__videos__gt=0)
        )
        .order_by("-received_at")
        .only("received_at")
        .first()
    )
    # 작업의 heartbeat/종료 상태와 공개 데이터 반영은 별개다.
    # 결과 반영 후 작업이 실패해도 이미 접수된 갱신 시각을 유지한다.
    return receipt.received_at if receipt else None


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
        "view_count": getattr(first, "view_count", None),
        "advertiser": advertiser_brief(first.entry),
        "advertisers": rows,
    }


def home_entries(user):
    # Keep eligibility in SQL; do not send thousands of company IDs back as parameters.
    eligible = public_advertiser_ids(user=user)
    sql, parameters = eligible.query.get_compiler(using=eligible.db).as_sql()
    return CompanyDirectoryEntry.objects.using(eligible.db).filter(
        pk__in=RawSQL(
            f"WITH eligible_advertisers(pk) AS MATERIALIZED ({sql}) SELECT pk FROM eligible_advertisers",
            parameters,
        )
    )


def recent_home_feed(user):
    """최근 구간의 정렬된 짧은 후보만으로 첫 화면이 확정되는 경우 전체 집계를 미룬다."""
    from .home_candidates import current_video_groups, remember_candidates

    since = timezone.localdate() - timedelta(days=WINDOW_DAYS - 1)
    candidates = list(
        feed_evidence()
        .filter(published_on__gte=since, visible_published_on__gte=since)
        .values_list("entry_id", "url")[:FEED_CANDIDATE_LIMIT]
    )
    # Only membership is needed here. Avoid wrapping the public UNION in another
    # company scan; that can repeat eligibility work for each candidate company.
    visible_ids = set(
        public_advertiser_ids(
            entry_ids={entry_id for entry_id, _ in candidates}, user=user
        ).values_list("pk", flat=True)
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


def home_feed(evidence, *, user, cache_candidates=False):
    from .home_candidates import current_video_groups, remember_candidates

    plan = video_page_plan(evidence, limit=FEED_LIMIT)
    total = plan["total"]
    metadata = {
        "updated_at": last_collection(),
        "window_days": WINDOW_DAYS,
        "total": total,
    }
    # 선택한 기업이 집계 이후 비공개/탈퇴한 경우에도 원문 직전에 같은 정책을 검증한다.
    groups = current_video_groups(user, plan["video_ids"])
    if cache_candidates:
        metadata["has_more"] = bool(groups) and total > len(groups)
        remember_candidates(user, groups, metadata)
    return feed_response(metadata, groups)


def feed_response(metadata, groups):
    return {
        **{key: value for key, value in metadata.items() if key != "new_24h"},
        "feed": {"items": [video_item(items) for items in groups]},
    }


def home_insights(evidence, *, user, include_topics=False):
    return {"market": market_data(evidence, user=user, include_topics=include_topics)}


def home_data(user, section=""):
    if section in {"topics", "analysis"}:
        from .home_cache import shared_discovery

        def compute():
            evidence = canonical_evidence(feed_evidence(home_entries(user)))
            if section == "topics":
                return {
                    "categories": category_counts(evidence),
                    "category_version": CLASSIFICATION_VERSION,
                }
            return market_data(evidence, user=user, include_topics=False, hydrate=False)

        data = shared_discovery(user, section, {}, compute)
        if section == "topics":
            return data
        rows = [row for page in data["rankings"].values() for row in page["items"]]
        briefs = visible_briefs(user, {row["entry_id"] for row in rows})
        return {
            "market": {
                **data,
                "rankings": {
                    sort: {**page, "items": hydrate_ranking_rows(page["items"], briefs)}
                    for sort, page in data["rankings"].items()
                },
            }
        }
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
        return home_feed(evidence, user=user, cache_candidates=True)
    if section == "insights":
        # Existing open clients still request insights and read its topic fields.
        return home_insights(evidence, user=user, include_topics=section == "insights")
    return {
        **home_feed(evidence, user=user),
        **home_insights(evidence, user=user, include_topics=True),
    }


@surface_api("creator")
@require_GET
def home_view(request):
    require_verified_creator(request.user)
    return JsonResponse(home_data(request.user, request.GET.get("section", "")))


@surface_api("creator")
@require_GET
def home_topics_view(request):
    require_verified_creator(request.user)
    return JsonResponse(home_data(request.user, "topics"))


@surface_api("creator")
@require_GET
def home_rankings_view(request):
    from .discovery import parse_page
    from .home_cache import shared_discovery
    from .home_market import public_rankings

    require_verified_creator(request.user)
    sort = request.GET.get("sort", "channels")
    if sort not in {"channels", "videos"}:
        raise ValidationError("광고주 순위 기준을 확인해 주세요.")
    _, offset = parse_page(request.GET)

    def compute():
        evidence = feed_evidence(home_entries(request.user))
        return ranking_page(evidence, user=request.user, sort=sort, offset=offset, hydrate=False)

    data = shared_discovery(request.user, "rankings", {"sort": sort, "offset": offset}, compute)
    return JsonResponse({**data, "items": public_rankings(data["items"], request.user)})


def hydrate_ranking_rows(rows, briefs):
    return [
        {
            "advertiser": briefs[row["entry_id"]],
            **{key: value for key, value in row.items() if key != "entry_id"},
        }
        for row in rows
        if row["entry_id"] in briefs
    ]


@surface_api("creator")
@require_GET
def video_search_view(request):
    """키워드·제품·브랜드·채널로 찾은 PPL. 분야 선택은 집계와 같은 광고 관계 분류다."""
    from .discovery import parse_page
    from .home_cache import shared_discovery
    from .home_candidates import current_video_groups
    from .home_video_filters import publication_window, video_filters

    require_verified_creator(request.user)
    limit, offset = parse_page(request.GET)
    term, compact = search_terms(request.GET.get("q", ""))
    topic = request.GET.get("topic", "")[:120]
    ordering, days = video_filters(request.GET)

    def compute():
        evidence = canonical_evidence(feed_evidence(home_entries(request.user)))
        matches = {}
        if term:
            matches["search_match"] = (
                evidence_match_q(term, compact)
                | Q(entry__name__icontains=term)
                | Q(channel_name__icontains=term) & title_visible_q()
            )
        if topic:
            matches["topic_match"] = topic_match_q(evidence, topic)
        return video_membership_plan(
            evidence, matches=matches, publication_window=publication_window(days)
        )

    plan = shared_discovery(
        request.user,
        "videos",
        {"q": term, "topic": topic, "days": days},
        compute,
    )
    if request.GET.get("counts_only") == "1":
        return JsonResponse({"total": plan["total"]})
    video_ids = current_video_page_ids(plan, offset=offset, limit=limit, ordering=ordering)
    category = topic[len(PREFIX) :] if topic.startswith(PREFIX) else ""
    groups = current_video_groups(request.user, video_ids, category=category)
    return JsonResponse(
        {
            "videos": [video_item(items, category) for items in groups],
            "total": plan["total"],
            "limit": limit,
            "offset": offset,
            "ordering": ordering,
            "days": days,
        }
    )
