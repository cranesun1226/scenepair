"""같은 날짜·정렬·업로드에서 겹친 ID의 공식 상세를 하루만 재사용한다."""

from datetime import datetime, timedelta

from automation.collector.research import details
from automation.collector.research_store import utcnow


def cached_details(store, client, ids, discovery, stats):
    records, missing = [], []
    for video_id in dict.fromkeys(ids):
        previous = store.video(video_id)
        if previous and datetime.fromisoformat(previous["fetched_at"]) > utcnow() - timedelta(
            days=1
        ):
            records.append(previous)
        else:
            missing.append(video_id)
    stats["detail_cache_hits"] = stats.get("detail_cache_hits", 0) + len(records)
    if missing:
        for offset in range(0, len(missing), 50):
            fetched = details(client, missing[offset : offset + 50], discovery)
            for record in fetched:
                store.save_video(record)
            records.extend(fetched)
        stats["detail_requested_ids"] = stats.get("detail_requested_ids", 0) + len(missing)
    return records
