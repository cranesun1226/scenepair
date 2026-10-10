"""현재 공개 가능한 PPL 표본의 관계·키워드 집계. 임의의 기간이나 업종을 추정하지 않는다."""

from collections import defaultdict

from django.utils import timezone

from automation.automatic_contract import keyword_key

from .advertisers import evidence_data
from .search import keyword_spelling
from .video_identity import canonical_video_id


def topic_video_ids(evidence, topic):
    key = keyword_key(topic)
    return {
        video_id
        for item in evidence
        if (video_id := canonical_video_id(item.url))
        and any(keyword_key(word) == key for word in evidence_data(item).get("keywords", []))
    }


def market_data(evidence):
    from .home import advertiser_brief

    now = timezone.now()
    brands = {}
    videos = set()
    dated = {}
    topics = defaultdict(set)
    spellings = defaultdict(set)
    keyword_videos = set()
    for item in evidence:
        video_id = canonical_video_id(item.url)
        if not video_id:
            continue
        data = evidence_data(item)
        videos.add(video_id)
        if data["published_on"]:
            dated.setdefault(video_id, data["published_on"])
        brand = brands.setdefault(
            item.entry_id,
            {
                "advertiser": advertiser_brief(item.entry),
                "videos": set(),
                "channels": set(),
                "unknown": set(),
                "known": set(),
            },
        )
        brand["videos"].add(video_id)
        snapshot = getattr(item.candidate, "research_snapshot", None) if item.candidate_id else None
        # 이름 변경·동명이인 채널을 잘못 합치지 않는다. 만료된 원문도 집계하지 않는다.
        channel_id = (
            snapshot.channel_id
            if snapshot
            and snapshot.available
            and snapshot.expires_at > now
            and item.metadata_current
            else ""
        )
        if channel_id:
            brand["channels"].add(channel_id)
            brand["known"].add(video_id)
        else:
            brand["unknown"].add(video_id)
        for word in data.get("keywords", []):
            key = keyword_key(word)
            if not key:
                continue
            topics[key].add(video_id)
            spellings[key].add(word)
            keyword_videos.add(video_id)
    rows = [
        {
            "advertiser": row["advertiser"],
            "videos": len(row["videos"]),
            "channels": len(row["channels"]),
            "unknown_channel_videos": len(row["unknown"] - row["known"]),
        }
        for row in brands.values()
    ]
    by_channels = sorted(
        rows, key=lambda row: (-row["channels"], -row["videos"], row["advertiser"]["id"])
    )
    by_videos = sorted(
        rows, key=lambda row: (-row["videos"], -row["channels"], row["advertiser"]["id"])
    )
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
        "published_from": min(dated.values()) if dated else None,
        "published_to": max(dated.values()) if dated else None,
        "undated_videos": len(videos - dated.keys()),
        "keyword_videos": len(keyword_videos),
        "brands": by_channels[:5],
        "brands_by_videos": by_videos[:5],
        "topics": keywords,
        "activity": [
            {"month": month, "videos": len(found)} for month, found in sorted(months.items())
        ],
    }
