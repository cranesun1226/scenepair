"""알려진 한국어 PPL 채널의 공식 uploads 목록. 최신 탐색과 backfill을 분리한다."""

import json
from datetime import datetime, timedelta

from automation.automatic_contract import korean_video
from automation.collector.automatic_discovery import enqueue, failed_page, ready, save_scan
from automation.collector.research import APIError, details, execute
from automation.collector.research_store import utcnow


def seed_channels(store, cache, run=None):
    channels = set()
    for (payload,) in store.connection.execute("SELECT payload FROM videos"):
        record = json.loads(payload)
        if (
            record.get("available")
            and record.get("paid_promotion") is True
            and korean_video(record)
            and record.get("channel_id")
        ):
            channels.add(record["channel_id"])
    if run:
        channels.update(
            p["channel_id"]
            for p in store.jobs(run["id"])
            if p["key"].startswith("uploads:") and not p["done"] and p.get("channel_id")
        )
    # 목록도 수집 메타데이터이므로 30일 후 다시 원문에서 재구성한다.
    for channel in channels:
        if not cache.get("channel:" + channel):
            cache.set(
                "channel:" + channel, {"id": channel, "next_at": utcnow().isoformat()}, days=30
            )
    return channels


def schedule_uploads(store, run, cache, days):
    now = utcnow()
    channels = seed_channels(store, cache, run)
    for channel in channels:
        meta = cache.get("channel:" + channel)
        if not meta or not meta.get("playlist_id"):
            continue
        for scope in ("backfill", "recent"):
            epoch = "initial" if scope == "backfill" else str(int(now.timestamp()) // 86400)
            key = f"uploads:{channel}:{scope}:{epoch}"
            if store.job(run["id"], key):
                continue
            saved = cache.get("discovery:" + key)
            if saved is None:
                since = now - timedelta(days=days)
                if scope == "recent" and meta.get("last_success"):
                    since = max(
                        since, datetime.fromisoformat(meta["last_success"]) - timedelta(hours=48)
                    )
                saved = {
                    "key": key,
                    "channel_id": channel,
                    "playlist_id": meta["playlist_id"],
                    "scope": scope,
                    "since": since.isoformat(),
                    "scheduled_at": now.isoformat(),
                    "persistent": True,
                    "done": False,
                }
            store.save_job(run["id"], saved)


def uploads_step(store, run, client, budget, cache, days):
    channels = seed_channels(store, cache, run)
    due = [
        c
        for c in channels
        if (
            not (cache.get("channel:" + c) or {}).get("playlist_id")
            or not (cache.get("channel:" + c) or {}).get("fetched_at")
            or datetime.fromisoformat((cache.get("channel:" + c))["fetched_at"])
            <= utcnow() - timedelta(days=30)
        )
        and datetime.fromisoformat((cache.get("channel:" + c) or {})["next_at"]) <= utcnow()
    ]
    if due:
        batch = sorted(due)[:50]
        try:
            response = execute(client.channels().list(part="contentDetails", id=",".join(batch)))
            found = {
                item["id"]: (item.get("contentDetails") or {})
                .get("relatedPlaylists", {})
                .get("uploads")
                for item in response.get("items", [])
            }
            for channel in batch:
                cache.set(
                    "channel:" + channel,
                    {
                        **(cache.get("channel:" + channel) or {}),
                        "id": channel,
                        "fetched_at": utcnow().isoformat(),
                        "playlist_id": found.get(channel),
                        "next_at": (utcnow() + timedelta(days=1)).isoformat(),
                    },
                    days=30,
                )
            schedule_uploads(store, run, cache, days)
            budget.stats["discovery_steps"] = budget.stats.get("discovery_steps", 0) + 1
            return ""
        except APIError as exc:
            from automation.collector.automatic_discovery import resumable_reason

            reason = resumable_reason(exc)
            for channel in batch:
                previous = cache.get("channel:" + channel) or {"id": channel}
                if previous.get("fetched_at") and datetime.fromisoformat(
                    previous["fetched_at"]
                ) <= utcnow() - timedelta(days=30):
                    previous = {"id": channel}
                previous["next_at"] = (utcnow() + timedelta(minutes=5)).isoformat()
                cache.set("channel:" + channel, previous, days=30)
            return reason
    schedule_uploads(store, run, cache, days)
    pages = [
        p
        for p in store.jobs(run["id"])
        if p["key"].startswith("uploads:")
        and ready(p)
        and (cache.get("channel:" + p["channel_id"]) or {}).get("playlist_id")
    ]
    if not pages:
        return ""
    turn = run.get("uploads_turn", 0)
    scope = "recent" if turn % 2 == 0 else "backfill"
    chosen = [p for p in pages if p["scope"] == scope] or pages
    page = min(chosen, key=lambda p: (p.get("visited_at", ""), p["key"]))
    meta = cache.get("channel:" + page["channel_id"]) or {}
    if meta.get("playlist_id"):
        page["playlist_id"] = meta["playlist_id"]
    if page.get("source_fetched_at") and datetime.fromisoformat(
        page["source_fetched_at"]
    ) <= utcnow() - timedelta(days=30):
        for key in ("ids", "token", "next_token", "seen", "source_fetched_at"):
            page.pop(key, None)
    page["visited_at"] = utcnow().isoformat()
    run["uploads_turn"] = turn + 1
    store.save_run(run)
    try:
        if "ids" not in page:
            params = {"part": "contentDetails", "playlistId": page["playlist_id"], "maxResults": 50}
            if page.get("token"):
                params["pageToken"] = page["token"]
            response = execute(client.playlistItems().list(**params))
            items = [item.get("contentDetails") or {} for item in response.get("items", [])]
            since = (
                max(datetime.fromisoformat(page["since"]), utcnow() - timedelta(days=days))
                if page["scope"] == "backfill"
                else datetime.fromisoformat(page["since"])
            )
            dates = []
            ordered = True
            ids = []
            for item in items:
                try:
                    published = datetime.fromisoformat(
                        item["videoPublishedAt"].replace("Z", "+00:00")
                    )
                    if dates and published > dates[-1]:
                        ordered = False
                    dates.append(published)
                except (KeyError, TypeError, ValueError):
                    ordered = False
                    published = None
                if item.get("videoId") and (published is None or published >= since):
                    ids.append(item["videoId"])
            page["ids"] = list(dict.fromkeys(ids))
            page["source_fetched_at"] = utcnow().isoformat()
            # 순서/시각이 확실한 경우에만 오래된 페이지에서 탐색을 종료한다.
            page["next_token"] = (
                None if ordered and dates and dates[-1] < since else response.get("nextPageToken")
            )
            save_scan(store, run, page, cache)
        records = details(client, page["ids"], [page["key"]]) if page["ids"] else []
        records = [
            r
            for r in records
            if r.get("available")
            and r.get("paid_promotion") is True
            and korean_video(r)
            and (
                not r.get("published_at")
                or datetime.fromisoformat(r["published_at"].replace("Z", "+00:00"))
                >= datetime.fromisoformat(page["since"])
            )
        ]
        enqueue(store, run, records, budget)
        token = page.pop("next_token", None)
        page.pop("ids", None)
        if token:
            seen = page.setdefault("seen", [])
            if token in seen:
                raise APIError(
                    "api_error", resource="playlistItems", category="repeated_page_token"
                )
            seen.append(token)
            page["token"] = token
        else:
            page["done"] = True
            if page["scope"] == "recent":
                meta = cache.get("channel:" + page["channel_id"]) or {}
                meta["last_success"] = page["scheduled_at"]
                remaining = (
                    max(
                        0,
                        (
                            datetime.fromisoformat(meta["fetched_at"])
                            + timedelta(days=30)
                            - utcnow()
                        ).total_seconds()
                        / 86400,
                    )
                    if meta.get("fetched_at")
                    else 0
                )
                cache.set(
                    "channel:" + page["channel_id"],
                    meta,
                    days=remaining,
                    expires=datetime.fromisoformat(meta["fetched_at"]) + timedelta(days=30)
                    if meta.get("fetched_at")
                    else None,
                )
        page.pop("retry_at", None)
        save_scan(store, run, page, cache)
        budget.stats["discovery_steps"] = budget.stats.get("discovery_steps", 0) + 1
        return ""
    except APIError as exc:
        return failed_page(page, exc, store, run, cache)
