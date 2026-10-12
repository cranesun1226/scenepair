"""서버가 배정한 최대 20개 채널만 uploads 단계에 투입한다."""

import re
from datetime import datetime, timedelta

from automation.collector.automatic_uploads import uploads_step
from automation.collector.research_store import utcnow


def collect_candidates(store, run, remote, job, client, budget, cache):
    # 배정 목록은 API 원문과 분리하여 run 교체에도 그대로 이어 간다.
    rows = cache.get("channel-intake:v1") or []
    now = utcnow()
    credentials = {"job_id": job["id"], "lease_token": job["lease_token"]}
    if not rows:
        wait = cache.get("channel-intake-wait")
        if wait and datetime.fromisoformat(wait["until"]) > now:
            return ""
        response = remote.post("channel-candidates", credentials)
        rows = response.get("channels", [])
        if not isinstance(rows, list) or len(rows) > 20:
            raise ValueError("invalid_channel_feed")
        for row in rows:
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
        cache.set("channel-intake:v1", rows, days=30)
        if not rows:
            cache.set(
                "channel-intake-wait", {"until": (now + timedelta(minutes=5)).isoformat()}, days=1
            )
            return ""
    # 신규 후보의 uploads ID는 한 번에 최대 20개 조회한다.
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
        budget.stats["channel_seed_completed"] = budget.stats.get("channel_seed_completed", 0) + 1
    budget.stats["channel_seed_inflight"] = len(rows)
    return reason
