"""현재 공개 가능한 PPL 표본의 관계·키워드 집계. 임의의 기간이나 업종을 추정하지 않는다."""

from collections import defaultdict

from django.core.exceptions import EmptyResultSet
from django.db import connections
from django.db.models import Case, CharField, Count, Exists, F, OuterRef, Q, When
from django.utils import timezone

from automation.automatic_contract import keyword_key
from automation.ppl_categories import (
    CATEGORIES,
    CATEGORY_IDS,
    CLASSIFICATION_VERSION,
    PREFIX,
    classify_relation,
)

from .ppl import canonical_evidence
from .search import keyword_spelling

RANKING_PAGE_SIZE = 20


def public_rankings(rows, user):
    from .home import visible_briefs

    briefs = visible_briefs(user, {row["entry_id"] for row in rows})
    return [
        {
            "advertiser": briefs[row["entry_id"]],
            **{key: value for key, value in row.items() if key != "entry_id"},
        }
        for row in rows
        if row["entry_id"] in briefs
    ]


def current_channel_q():
    return Q(
        metadata_current=True,
        candidate__research_snapshot__available=True,
        candidate__research_snapshot__expires_at__gt=timezone.now(),
        candidate__research_snapshot__channel_id__isnull=False,
    ) & ~Q(candidate__research_snapshot__channel_id="")


def ranking_page(evidence, *, user, sort, offset=0, hydrate=True):
    """분류·원문 분석 없이 공개 관계를 DB에서 집계하고 요청한 20개만 전달한다."""
    valid_channel = current_channel_q()
    rows = (
        canonical_evidence(evidence)
        .filter(_video_id__isnull=False)
        .order_by()
        .values("entry_id")
        .annotate(
            videos=Count("_video_id", distinct=True),
            channels=Count(
                "candidate__research_snapshot__channel_id", filter=valid_channel, distinct=True
            ),
            known_videos=Count("_video_id", filter=valid_channel, distinct=True),
        )
    )
    total = rows.count()
    other = "videos" if sort == "channels" else "channels"
    selected = list(
        rows.order_by(f"-{sort}", f"-{other}", "entry_id")[offset : offset + RANKING_PAGE_SIZE]
    )
    for row in selected:
        row["unknown_channel_videos"] = row["videos"] - row.pop("known_videos")
    return {
        "items": public_rankings(selected, user) if hydrate else selected,
        "total": total,
        "next_offset": offset + RANKING_PAGE_SIZE if offset + RANKING_PAGE_SIZE < total else None,
    }


def topic_video_ids(evidence, topic):
    if topic.startswith(PREFIX):
        category = topic[len(PREFIX) :]
        if category not in CATEGORY_IDS:
            return set()
        # Old slots and bulk writes mark only changed inputs unclassified. Preserve
        # their results without rereading/reclassifying the ready public dataset.
        pending = {
            row[0]
            for row in category_relations(unclassified_relations(evidence))
            if category
            in classify_relation(
                product=row[1],
                keywords=row[2] or [],
                excerpt=row[3] or "",
                brand=row[4] or "",
                promoted_names=row[5] or [],
            )
        }
        matched = evidence.filter(
            metadata_current=True,
            automatic_context__category_version=CLASSIFICATION_VERSION,
            automatic_context__category_rows__category=category,
        )
        if pending:
            matched = evidence.filter(
                Q(
                    metadata_current=True,
                    automatic_context__category_version=CLASSIFICATION_VERSION,
                    automatic_context__category_rows__category=category,
                )
                | Q(_video_id__in=pending)
            )
        # SQL subquery: do not materialize all matching video IDs in Python.
        return matched.order_by().values_list("_video_id", flat=True)
    key = keyword_key(topic)
    return {
        video_id
        for video_id, keywords in canonical_evidence(evidence)
        .filter(metadata_current=True, automatic_context__isnull=False)
        .order_by()
        .values_list("_video_id", "automatic_context__keywords")
        if video_id and any(keyword_key(word) == key for word in keywords)
    }


def topic_match_q(evidence, topic):
    """Row membership for a materialized public relation set, preserving video-level matches."""
    if not topic.startswith(PREFIX):
        return Q(_video_id__in=topic_video_ids(evidence, topic))
    category = topic[len(PREFIX) :]
    if category not in CATEGORY_IDS:
        return Q(pk__in=[])
    from automation.models import AutomaticEvidenceCategory

    pending = {
        row[0]
        for row in category_relations(unclassified_relations(evidence))
        if category
        in classify_relation(
            product=row[1],
            keywords=row[2] or [],
            excerpt=row[3] or "",
            brand=row[4] or "",
            promoted_names=row[5] or [],
        )
    }
    current = Q(metadata_current=True) & Q(
        Exists(
            AutomaticEvidenceCategory.objects.filter(
                evidence__evidence_id=OuterRef("pk"),
                evidence__category_version=CLASSIFICATION_VERSION,
                category=category,
            )
        )
    )
    return current | Q(_video_id__in=pending) if pending else current


def category_relations(evidence):
    return (
        canonical_evidence(evidence)
        .filter(metadata_current=True, automatic_context__isnull=False)
        .order_by()
        .values_list(
            "_video_id",
            "automatic_context__product",
            "automatic_context__keywords",
            "automatic_context__excerpt",
            "automatic_context__brand__brand",
            "automatic_context__promoted_names",
            "candidate__research_snapshot__channel_id",
        )
        .iterator(chunk_size=1000)
    )


def unclassified_relations(evidence):
    return evidence.filter(metadata_current=True, automatic_context__isnull=False).exclude(
        automatic_context__category_version=CLASSIFICATION_VERSION
    )


def category_counts(evidence, *, ready_counts=None):
    current = canonical_evidence(evidence).filter(
        metadata_current=True,
        automatic_context__category_version=CLASSIFICATION_VERSION,
        automatic_context__category_rows__isnull=False,
    )
    counts = (
        ready_counts
        if ready_counts is not None
        else {
            row["category"]: row
            for row in current.order_by()
            .values(category=F("automatic_context__category_rows__category"))
            .annotate(
                videos=Count("_video_id", distinct=True),
                channels=Count(
                    "candidate__research_snapshot__channel_id",
                    filter=~Q(candidate__research_snapshot__channel_id=""),
                    distinct=True,
                ),
            )
        }
    )
    # A changed relation may share its video/channel with another ready relation.
    # Merge only these small overlap sets, preserving distinct-count semantics.
    videos = defaultdict(set)
    channels = defaultdict(set)
    for video_id, product, keywords, excerpt, brand, names, channel in category_relations(
        unclassified_relations(evidence)
    ):
        for category in classify_relation(
            product=product or "",
            keywords=keywords or [],
            excerpt=excerpt or "",
            brand=brand or "",
            promoted_names=names or [],
        ):
            videos[category].add(video_id)
            if channel:
                channels[category].add(channel)
    for category, pending_videos in videos.items():
        pending_channels = channels[category]
        overlaps = current.filter(
            automatic_context__category_rows__category=category,
        ).filter(
            Q(_video_id__in=pending_videos)
            | Q(candidate__research_snapshot__channel_id__in=pending_channels)
        )
        existing = list(
            overlaps.order_by()
            .values_list("_video_id", "candidate__research_snapshot__channel_id")
            .distinct()
        )
        row = counts.setdefault(category, {"videos": 0, "channels": 0})
        row["videos"] += len(pending_videos - {video_id for video_id, _ in existing})
        row["channels"] += len(pending_channels - {channel for _, channel in existing})
    return [
        {
            "id": row["id"],
            "label": row["label"],
            "default": row["default"],
            "videos": counts.get(row["id"], {}).get("videos", 0),
            "channels": counts.get(row["id"], {}).get("channels", 0),
        }
        for row in CATEGORIES
    ]


def market_summary(evidence, *, user, hydrate=True):
    """Aggregate one public relation set; return only totals and two top-20 lists."""
    from .home import visible_briefs

    relations = (
        canonical_evidence(evidence)
        .filter(_video_id__isnull=False)
        .order_by()
        .values(
            video_key=F("_video_id"),
            advertiser_id=F("entry_id"),
            channel_key=Case(
                When(current_channel_q(), then=F("candidate__research_snapshot__channel_id")),
                default=None,
                output_field=CharField(),
            ),
        )
    )
    totals = {"videos": 0, "advertisers": 0, "channels": 0}
    ranked = {"channels": [], "videos": []}
    try:
        sql, parameters = relations.query.get_compiler(using=evidence.db).as_sql()
    except EmptyResultSet:
        rows = []
    else:
        statement = f"""
            WITH eligible AS MATERIALIZED ({sql}),
            brands AS MATERIALIZED (
                SELECT advertiser_id, count(DISTINCT video_key) AS videos,
                    count(DISTINCT channel_key) AS channels,
                    count(DISTINCT video_key)
                        - count(DISTINCT video_key) FILTER (WHERE channel_key IS NOT NULL)
                        AS unknown_channel_videos
                FROM eligible GROUP BY advertiser_id
            )
            SELECT 'totals' AS section, NULL AS entry_id,
                count(DISTINCT video_key) AS videos, count(DISTINCT channel_key) AS channels,
                0 AS unknown_channel_videos, count(DISTINCT advertiser_id) AS advertisers
            FROM eligible
            UNION ALL
            (SELECT 'channels', advertiser_id, videos, channels, unknown_channel_videos, 0
             FROM brands ORDER BY channels DESC, videos DESC, advertiser_id LIMIT %s)
            UNION ALL
            (SELECT 'videos', advertiser_id, videos, channels, unknown_channel_videos, 0
             FROM brands ORDER BY videos DESC, channels DESC, advertiser_id LIMIT %s)
        """
        with connections[evidence.db].cursor() as cursor:
            cursor.execute(statement, (*parameters, RANKING_PAGE_SIZE, RANKING_PAGE_SIZE))
            rows = cursor.fetchall()
    for section, entry_id, videos, channels, unknown, advertisers in rows:
        if section == "totals":
            totals = {"videos": videos, "advertisers": advertisers, "channels": channels}
        else:
            ranked[section].append(
                {
                    "entry_id": entry_id,
                    "videos": videos,
                    "channels": channels,
                    "unknown_channel_videos": unknown,
                }
            )
    briefs = (
        visible_briefs(user, {row["entry_id"] for page in ranked.values() for row in page})
        if hydrate
        else {}
    )
    rankings = {}
    for sort, selected in ranked.items():
        other = "videos" if sort == "channels" else "channels"
        # UNION ALL does not promise subquery order; only these <=20 rows are sorted.
        selected.sort(key=lambda row: (-row[sort], -row[other], str(row["entry_id"])))
        rankings[sort] = {
            "items": [
                {
                    "advertiser": briefs[row["entry_id"]],
                    **{key: value for key, value in row.items() if key != "entry_id"},
                }
                for row in selected
                if row["entry_id"] in briefs
            ]
            if hydrate
            else selected,
            "total": totals["advertisers"],
            "next_offset": RANKING_PAGE_SIZE if totals["advertisers"] > RANKING_PAGE_SIZE else None,
        }
    return {**totals, "rankings": rankings}


def market_data(evidence, *, user, include_topics=True, hydrate=True):
    if not include_topics:
        return market_summary(evidence, user=user, hydrate=hydrate)

    from .home import visible_briefs

    now = timezone.now()
    brands = {}
    videos = set()
    channels = set()
    topics = defaultdict(set)
    spellings = defaultdict(set)
    fields = [
        "_video_id",
        "entry_id",
        "metadata_current",
        "candidate__research_snapshot__channel_id",
        "candidate__research_snapshot__available",
        "candidate__research_snapshot__expires_at",
    ]
    if include_topics:
        fields.append("automatic_context__keywords")
    # Current analysis needs totals/rankings only. Keyword rows are read solely
    # for existing clients using the legacy combined/insights response.
    for (
        video_id,
        entry_id,
        metadata_current,
        channel_id,
        channel_available,
        channel_expires_at,
        *keyword_values,
    ) in canonical_evidence(evidence).order_by().values_list(*fields):
        if not video_id:
            continue
        videos.add(video_id)
        brand = brands.setdefault(
            entry_id,
            {
                "entry_id": entry_id,
                "videos": set(),
                "channels": set(),
                "unknown": set(),
                "known": set(),
            },
        )
        brand["videos"].add(video_id)
        # 이름 변경·동명이인 채널을 잘못 합치지 않는다. 만료된 원문도 집계하지 않는다.
        channel_id = (
            channel_id
            if channel_available and channel_expires_at > now and metadata_current
            else ""
        )
        if channel_id:
            channels.add(channel_id)
            brand["channels"].add(channel_id)
            brand["known"].add(video_id)
        else:
            brand["unknown"].add(video_id)
        keywords = keyword_values[0] if keyword_values else []
        for word in keywords if metadata_current and isinstance(keywords, list) else []:
            key = keyword_key(word)
            if not key:
                continue
            topics[key].add(video_id)
            spellings[key].add(word)
    rows = [
        {
            "entry_id": row["entry_id"],
            "videos": len(row["videos"]),
            "channels": len(row["channels"]),
            "unknown_channel_videos": len(row["unknown"] - row["known"]),
        }
        for row in brands.values()
    ]
    by_channels = sorted(
        rows, key=lambda row: (-row["channels"], -row["videos"], str(row["entry_id"]))
    )[:RANKING_PAGE_SIZE]
    by_videos = sorted(
        rows, key=lambda row: (-row["videos"], -row["channels"], str(row["entry_id"]))
    )[:RANKING_PAGE_SIZE]
    briefs = (
        visible_briefs(user, {row["entry_id"] for row in by_channels + by_videos})
        if hydrate
        else {}
    )

    def public_rows(ranked):
        if not hydrate:
            return ranked
        return [
            {
                "advertiser": briefs[row["entry_id"]],
                **{key: value for key, value in row.items() if key != "entry_id"},
            }
            for row in ranked
            if row["entry_id"] in briefs
        ]

    result = {
        "videos": len(videos),
        "advertisers": len(brands),
        "channels": len(channels),
        "rankings": {
            sort: {
                "items": public_rows(ranked),
                "total": len(rows),
                "next_offset": RANKING_PAGE_SIZE if len(rows) > RANKING_PAGE_SIZE else None,
            }
            for sort, ranked in [("channels", by_channels), ("videos", by_videos)]
        },
    }
    if include_topics:
        result.update(
            brands=public_rows(by_channels[:5]),
            brands_by_videos=public_rows(by_videos[:5]),
            topics=sorted(
                (
                    {
                        "keyword": min(
                            (keyword_spelling(word) for word in spellings[key]),
                            key=lambda word: (len(word), word.casefold(), word),
                        ),
                        "videos": len(found),
                    }
                    for key, found in topics.items()
                ),
                key=lambda row: (-row["videos"], row["keyword"]),
            )[:12],
            categories=category_counts(evidence),
            category_version=CLASSIFICATION_VERSION,
        )
    return result
