"""광고 원문 갱신은 신규 수집 뒤에, 검증된 대상과 작은 별도 한도로 실행한다."""

import re
from datetime import datetime, timedelta

from automation.automatic_contract import fingerprint, korean_video
from automation.collector.automatic_discovery import failed_page
from automation.collector.automatic_llm import LLMError
from automation.collector.research import APIError
from automation.collector.research_store import utcnow
from automation.collector.source_details import cached_details
from automation.collector.youtube_requests import purpose

FEED = "selective-refresh-feed"
SCHEDULED = "selective-refresh-scheduled"
PREFIX = "refresh:selective:"


def schedule_refresh(store, run, remote, job, cache):
    now = utcnow()
    scheduled = cache.get(SCHEDULED)
    if scheduled and datetime.fromisoformat(scheduled["next_at"]) > now:
        return
    if job["options"].get("refresh_feed_version") != 1:
        return
    # Leave the former broad cursor and every old job intact. Never rebuild a
    # network queue from all retained videos, including rejected/non-paid ones.
    feed = cache.get(FEED) or {"cursor": "", "generation": now.isoformat()}
    cursor = feed["cursor"]
    response = remote.post(
        "refresh-videos",
        {
            "job_id": job["id"],
            "lease_token": job["lease_token"],
            "cursor": cursor,
            "selection_version": 2,
        },
    )
    if response.get("selection_version") != 2:
        # A previous server cannot certify the new selective feed during cutover.
        return
    ids, next_cursor = response.get("video_ids"), response.get("next_cursor")
    if (
        not isinstance(ids, list)
        or len(ids) > 50
        or not isinstance(next_cursor, str)
        or any(not isinstance(v, str) or not re.fullmatch(r"[A-Za-z0-9_-]{11}", v) for v in ids)
    ):
        raise LLMError("invalid_refresh_feed")
    seen = set(feed.get("seen_cursor_fingerprints", []))
    seen.add(fingerprint(cursor))
    if next_cursor and (not ids or next_cursor != ids[-1] or fingerprint(next_cursor) in seen):
        raise LLMError("invalid_refresh_feed")
    feed["seen_cursor_fingerprints"] = sorted(seen)
    retained = []
    for video_id in dict.fromkeys(ids):
        previous = store.video(video_id)
        if previous and datetime.fromisoformat(previous["fetched_at"]) > now - timedelta(days=1):
            continue
        if cache.get("selective-refresh-id:" + video_id):
            continue
        retained.append(video_id)
    if retained:
        key = PREFIX + fingerprint([feed["generation"], cursor])
        # Persist the batch first; recovering after interruption reuses its key.
        if not store.job(run["id"], key):
            store.save_job(
                run["id"], {"key": key, "ids": retained, "public_validation": True, "done": False}
            )
        for video_id in retained:
            cache.set("selective-refresh-id:" + video_id, {"key": key}, days=1)
    if next_cursor:
        feed["cursor"] = next_cursor
        cache.set(FEED, feed, days=30)
    else:
        cache.set(FEED, {}, days=0)
        cache.set(SCHEDULED, {"next_at": (now + timedelta(days=1)).isoformat()}, days=2)


def refreshable(record, public_validation=False):
    if record is None:
        return public_validation
    if not record.get("available") or record.get("paid_promotion") is not True:
        return False
    if not korean_video(record):
        return False
    if public_validation:
        return True
    try:
        published = datetime.fromisoformat(record["published_at"].replace("Z", "+00:00"))
        return utcnow() - timedelta(days=30) <= published <= utcnow()
    except (KeyError, ValueError, TypeError):
        return False


def refresh_step(store, run, client, budget, cache):
    if hasattr(budget, "allowance") and not budget.allowance("videos", "refresh"):
        return "budget_exhausted"
    keys = store.connection.execute(
        "SELECT key FROM job_queue WHERE run_id=? AND kind='refresh' AND done=0 "
        "AND ready_at<=? AND key>=? AND key<? ORDER BY sequence LIMIT 8",
        (run["id"], utcnow().isoformat(), PREFIX, PREFIX + "\uffff"),
    ).fetchall()
    pages = [store.job(run["id"], k) for (k,) in keys] or store.ready_jobs(
        run["id"], "refresh", limit=8
    )
    for page in pages:
        if page.get("outbox"):
            # A legacy pending receipt must be delivered by the publication path.
            continue
        eligible = [
            v
            for v in dict.fromkeys(page["ids"])
            if refreshable(store.video(v), page.get("public_validation", False))
        ]
        if not eligible:
            # Preserve original IDs/history; only retire the unnecessary request.
            page.update(done=True, deferred_by_refresh_policy=True)
            store.save_job(run["id"], page)
            continue
        try:
            with purpose(budget, "refresh", run["id"]):
                records = cached_details(store, client, eligible, [page["key"]], budget.stats)
            page.update(records=records, index=0)
            store.save_job(run["id"], page)
            budget.stats["discovery_steps"] = budget.stats.get("discovery_steps", 0) + 1
            return ""
        except APIError as exc:
            return failed_page(page, exc, store, run, cache)
    return ""
