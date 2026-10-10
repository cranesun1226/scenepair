"""run 완료와 독립된 원문 갱신. 기존 임대 검증 ID feed만 사용한다."""

import re
from datetime import datetime, timedelta

from automation.automatic_contract import fingerprint
from automation.collector.automatic_discovery import failed_page, ready
from automation.collector.automatic_llm import LLMError
from automation.collector.research import APIError, details
from automation.collector.research_store import utcnow


def schedule_refresh(store, run, remote, job, cache):
    now = utcnow()
    scheduled = cache.get("refresh-scheduled")
    if scheduled and datetime.fromisoformat(scheduled["next_at"]) > now:
        return
    # feed 자체도 한 페이지씩 진행하므로 대규모 ID 목록이 새 영상 분석을 막지 않는다.
    feed = cache.get("refresh-feed") or {"cursor": "", "generation": now.isoformat()}
    cursor = feed["cursor"]
    retained = []
    if not cursor:
        retained = [
            row[0]
            for row in store.connection.execute(
                "SELECT id FROM videos WHERE fetched_at<=?",
                ((now - timedelta(days=1)).isoformat(),),
            )
        ]
    next_cursor = ""
    if job["options"].get("refresh_feed_version") == 1:
        response = remote.post(
            "refresh-videos",
            {"job_id": job["id"], "lease_token": job["lease_token"], "cursor": cursor},
        )
        ids, next_cursor = response.get("video_ids"), response.get("next_cursor")
        if (
            not isinstance(ids, list)
            or len(ids) > 50
            or not isinstance(next_cursor, str)
            or any(not isinstance(v, str) or not re.fullmatch(r"[A-Za-z0-9_-]{11}", v) for v in ids)
        ):
            raise LLMError("invalid_refresh_feed")
        # DB collation은 Python 문자열 순서와 다르다. 커서는 불투명하게
        # 비교하고 이전 값의 비가역 지문으로 페이지 순환만 차단한다.
        seen = set(feed.get("seen_cursor_fingerprints", []))
        seen.add(fingerprint(cursor))
        if next_cursor and (not ids or next_cursor != ids[-1] or fingerprint(next_cursor) in seen):
            raise LLMError("invalid_refresh_feed")
        feed["seen_cursor_fingerprints"] = sorted(seen)
        for video_id in ids:
            previous = store.video(video_id)
            if previous is None or datetime.fromisoformat(
                previous["fetched_at"]
            ) <= now - timedelta(days=1):
                retained.append(video_id)
    retained = list(dict.fromkeys(retained))
    for offset in range(0, len(retained), 50):
        ids = retained[offset : offset + 50]
        key = "refresh:" + feed["generation"] + ":" + (cursor or "local") + ":" + str(offset)
        if not store.job(run["id"], key):
            store.save_job(run["id"], {"key": key, "ids": ids, "done": False})
    if next_cursor:
        feed["cursor"] = next_cursor
        cache.set("refresh-feed", feed, days=30)
    else:
        cache.set("refresh-feed", {}, days=0)
        cache.set("refresh-scheduled", {"next_at": (now + timedelta(days=1)).isoformat()}, days=2)


def refresh_step(store, run, client, budget, cache):
    pages = [
        p
        for p in store.jobs(run["id"])
        if p["key"].startswith("refresh:") and "records" not in p and ready(p)
    ]
    if not pages:
        return ""
    page = pages[0]
    try:
        page.update(records=details(client, page["ids"], [page["key"]]), index=0)
        for record in page["records"]:
            store.save_video(record)
        store.save_job(run["id"], page)
        budget.stats["discovery_steps"] = budget.stats.get("discovery_steps", 0) + 1
        return ""
    except APIError as exc:
        return failed_page(page, exc, store, run, cache)
