"""배정 채널을 uploads에 투입하며 완료한 슬롯을 계속 보충한다."""

import re
import time
from datetime import datetime, timedelta

from automation.collector.automatic_uploads import uploads_step
from automation.collector.research_store import utcnow


def collect_candidates(store, run, remote, job, client, budget, cache, steps=1):
    # 배정 목록은 API 원문과 분리하여 run 교체에도 그대로 이어 간다.
    rows = cache.get("channel-intake:v1") or []
    now = utcnow()
    credentials = {"job_id": job["id"], "lease_token": job["lease_token"]}
    if len(rows) < 50:
        wait = cache.get("channel-intake-wait")
        waiting = wait and datetime.fromisoformat(wait["until"]) > now
        incoming = []
        if not waiting:
            response = remote.post(
                "channel-candidates",
                {
                    **credentials,
                    "limit": 50 - len(rows),
                    "exclude": [r["channel_id"] for r in rows],
                },
            )
            cache.set(
                "channel-backfill-pending", response.get("backfill_pending", False) is True, days=30
            )
            incoming = response.get("channels", [])
            if not isinstance(incoming, list) or len(incoming) > 50 - len(rows):
                raise ValueError("invalid_channel_feed")
        for row in incoming:
            if (
                not isinstance(row, dict)
                or not re.fullmatch(r"UC[A-Za-z0-9_-]{22}", row.get("channel_id", ""))
                or not isinstance(row.get("token"), str)
            ):
                raise ValueError("invalid_channel_feed")
            channel = row["channel_id"]
            meta = cache.get("channel:" + channel) or {}
            if not meta:
                cache.set(
                    "channel:" + channel, {"id": channel, "next_at": now.isoformat()}, days=30
                )
            row["scope"] = (
                "backfill" if row.get("backfill", not meta.get("last_success")) else "recent"
            )
            epoch = str(int(now.timestamp()) // 86400) if row["scope"] == "recent" else "initial:90"
            row["page_key"] = "uploads:" + channel + ":" + row["scope"] + ":" + epoch
            row["visited_at"] = ""
        rows.extend(incoming)
        cache.set("channel-intake:v1", rows, days=30)
        if not incoming and not waiting:
            cache.set(
                "channel-intake-wait", {"until": (now + timedelta(minutes=5)).isoformat()}, days=1
            )
    if not rows:
        return ""
    # channels.list의 제공자 묶음 규격으로 uploads ID를 조회한다.
    uploads_step(
        store,
        run,
        client,
        budget,
        cache,
        90,
        channels={r["channel_id"] for r in rows},
        metadata_only=True,
    )
    started = time.monotonic()
    reason = ""
    for _ in range(steps):
        if not rows or cache.get("youtube-pause:other"):
            break
        reason = _collect_one(store, run, remote, credentials, client, budget, cache, rows)
        if reason or time.monotonic() - started >= 2:
            break  # 느린 외부 호출도 LLM 결과 회수와 공개를 독점하지 않는다.
    budget.stats["channel_seed_inflight"] = len(rows)
    return reason


def _collect_one(store, run, remote, credentials, client, budget, cache, rows):
    now = utcnow()
    row = min(rows, key=lambda r: r.get("visited_at", ""))
    channel = row["channel_id"]
    row["visited_at"] = now.isoformat()
    cache.set("channel-intake:v1", rows, days=30)
    reason = uploads_step(
        store, run, client, budget, cache, 90, channels={channel}, restrict_pages=True
    )
    meta = cache.get("channel:" + channel) or {}
    page = store.job(run["id"], row["page_key"]) or {}
    completed = bool(page.get("done") and not page.get("superseded")) or bool(
        row["scope"] == "recent"
        and meta.get("last_success")
        and datetime.fromisoformat(meta["last_success"]) > now - timedelta(days=1)
    )
    unavailable = bool(meta.get("fetched_at") and not meta.get("playlist_id"))
    if completed or unavailable:
        remote.post(
            "channel-progress",
            {
                **credentials,
                "channel_id": channel,
                "token": row["token"],
                "state": "unavailable" if unavailable else "complete",
                "backfill": row["scope"] == "backfill",
            },
        )
        rows.remove(row)
        cache.set("channel-intake:v1", rows, days=30)
        if not rows:
            cache.set("channel-intake-wait", {}, days=0)
        budget.stats["channel_seed_completed"] = budget.stats.get("channel_seed_completed", 0) + 1
    budget.stats["channel_seed_inflight"] = len(rows)
    return reason
