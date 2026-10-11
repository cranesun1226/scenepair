"""현재 공개 가능한 PPL 표본의 관계·키워드 집계. 임의의 기간이나 업종을 추정하지 않는다."""

from collections import defaultdict

from django.utils import timezone

from automation.automatic_contract import keyword_key
from automation.ppl_categories import CATEGORIES, CATEGORY_IDS, PREFIX, classify_relation

from .ppl import canonical_evidence
from .search import keyword_spelling


def topic_video_ids(evidence, topic):
    if topic.startswith(PREFIX):
        category = topic[len(PREFIX) :]
        if category not in CATEGORY_IDS:
            return set()
        return {
            row[0]
            for row in category_relations(evidence)
            if category
            in classify_relation(
                product=row[1],
                keywords=row[2] or [],
                excerpt=row[3] or "",
                brand=row[4] or "",
                promoted_names=row[5] or [],
            )
        }
    key = keyword_key(topic)
    return {
        video_id
        for video_id, keywords in canonical_evidence(evidence)
        .filter(metadata_current=True, automatic_context__isnull=False)
        .order_by()
        .values_list("_video_id", "automatic_context__keywords")
        if video_id and any(keyword_key(word) == key for word in keywords)
    }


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


def category_counts(evidence):
    videos = defaultdict(set)
    channels = defaultdict(set)
    for video_id, product, keywords, excerpt, brand, names, channel in category_relations(evidence):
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
    return [
        {
            "id": row["id"],
            "label": row["label"],
            "default": row["default"],
            "videos": len(videos[row["id"]]),
            "channels": len(channels[row["id"]]),
        }
        for row in CATEGORIES
    ]


def market_data(evidence, *, user):
    from .home import visible_briefs

    now = timezone.now()
    brands = {}
    videos = set()
    channels = set()
    dated = {}
    topics = defaultdict(set)
    spellings = defaultdict(set)
    keyword_videos = set()
    # 원문·조사 payload와 모델 인스턴스를 전부 만들지 않고 집계용 열만 읽는다.
    for (
        video_id,
        entry_id,
        published_on,
        metadata_current,
        keywords,
        channel_id,
        channel_available,
        channel_expires_at,
    ) in canonical_evidence(evidence).values_list(
        "_video_id",
        "entry_id",
        "visible_published_on",
        "metadata_current",
        "automatic_context__keywords",
        "candidate__research_snapshot__channel_id",
        "candidate__research_snapshot__available",
        "candidate__research_snapshot__expires_at",
    ):
        if not video_id:
            continue
        videos.add(video_id)
        if published_on:
            dated.setdefault(video_id, published_on)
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
        for word in keywords if metadata_current and isinstance(keywords, list) else []:
            key = keyword_key(word)
            if not key:
                continue
            topics[key].add(video_id)
            spellings[key].add(word)
            keyword_videos.add(video_id)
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
    )[:5]
    by_videos = sorted(
        rows, key=lambda row: (-row["videos"], -row["channels"], str(row["entry_id"]))
    )[:5]
    briefs = visible_briefs(user, {row["entry_id"] for row in by_channels + by_videos})

    def public_rows(ranked):
        return [
            {
                "advertiser": briefs[row["entry_id"]],
                **{key: value for key, value in row.items() if key != "entry_id"},
            }
            for row in ranked
            if row["entry_id"] in briefs
        ]

    months = defaultdict(set)
    for video_id, day in dated.items():
        months[day.strftime("%Y-%m")].add(video_id)
    keywords = sorted(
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
    )[:12]
    return {
        "videos": len(videos),
        "advertisers": len(brands),
        "channels": len(channels),
        "published_from": min(dated.values()) if dated else None,
        "published_to": max(dated.values()) if dated else None,
        "undated_videos": len(videos - dated.keys()),
        "keyword_videos": len(keyword_videos),
        "brands": public_rows(by_channels),
        "brands_by_videos": public_rows(by_videos),
        "topics": keywords,
        "categories": category_counts(evidence),
        "category_version": 1,
        "activity": [
            {"month": month, "videos": len(found)} for month, found in sorted(months.items())
        ],
    }
