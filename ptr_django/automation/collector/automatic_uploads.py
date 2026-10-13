"""알려진 한국어 PPL 채널의 공식 uploads 목록. 최신 탐색과 backfill을 분리한다."""

import json
from datetime import datetime, timedelta

from automation.automatic_contract import video_language
from automation.collector.automatic_discovery import enqueue, failed_page, ready, save_scan
from automation.collector.research import APIError, details, execute
from automation.collector.research_store import utcnow
from automation.collector.supply_funnel import record_intake


def fresh_playlist(meta):
    if not meta or not meta.get("playlist_id") or not meta.get("fetched_at"):
        return False
    return datetime.fromisoformat(meta["fetched_at"]) > utcnow() - timedelta(days=30)


def seed_channels(store, cache, run=None):
    channels = set()
    language = (run or {}).get("collection_options", {}).get("target_language", "ko")
    for (payload,) in store.connection.execute("SELECT payload FROM videos"):
        record = json.loads(payload)
        if (
            record.get("available")
            and record.get("paid_promotion") is True
            and (language == "all" or video_language(record) != "outside")
            and record.get("channel_id")
        ):
            channels.add(record["channel_id"])
    if run:
        channels.update(
            p["channel_id"]
            for p in store.jobs(run["id"], "uploads:")
            if p["key"].startswith("uploads:") and not p["done"] and p.get("channel_id")
        )
    # 목록도 수집 메타데이터이므로 30일 후 다시 원문에서 재구성한다.
    for channel in channels:
        if not cache.get("channel:" + channel):
            cache.set(
                "channel:" + channel, {"id": channel, "next_at": utcnow().isoformat()}, days=30
            )
    return channels


def schedule_uploads(store, run, cache, days, channels=None):
    now = utcnow()
    channels = seed_channels(store, cache, run) if channels is None else channels
    for channel in channels:
        meta = cache.get("channel:" + channel)
        if not fresh_playlist(meta):
            continue
        for scope in ("backfill", "recent"):
            if scope == "recent":
                initial = store.job(run["id"], f"uploads:{channel}:backfill:initial:{days}")
                if not meta.get("last_success") and initial and not initial["done"]:
                    continue
                if meta.get("last_success") and datetime.fromisoformat(
                    meta["last_success"]
                ) > now - timedelta(days=1):
                    continue
            # 기간 확대 시 기존 짧은 backfill 완료 표식을 재사용하지 않는다.
            epoch = f"initial:{days}" if scope == "backfill" else str(int(now.timestamp()) // 86400)
            key = f"uploads:{channel}:{scope}:{epoch}"
            existing = store.job(run["id"], key)
            if existing:
                if not existing.get("channel_id"):
                    # 완료 캐시는 API 식별자를 생략한다. 신선한 채널 메타데이터로
                    # 작업 문맥만 복원하며 완료/커서/수집 결과는 그대로 유지한다.
                    existing.update(
                        channel_id=channel, playlist_id=meta["playlist_id"], scope=scope
                    )
                    store.save_job(run["id"], existing)
                continue
            saved = cache.get("discovery:" + key)
            if saved is None and scope == "backfill":
                legacy_key = f"uploads:{channel}:backfill:initial"
                legacy = store.job(run["id"], legacy_key) or cache.get("discovery:" + legacy_key)
                if (
                    legacy
                    and legacy.get("since")
                    and legacy.get("scheduled_at")
                    and datetime.fromisoformat(legacy["scheduled_at"])
                    - datetime.fromisoformat(legacy["since"])
                    >= timedelta(days=days)
                    and datetime.fromisoformat(legacy["since"]) <= now - timedelta(days=days)
                ):
                    # 같은 기간을 이미 읽고 있다면 영속 IDs/pageToken을 그대로
                    # 인계한다. 짧은 기간의 완료 표식은 확대 기간을 대신하지 않는다.
                    saved = {
                        **legacy,
                        "key": key,
                        "channel_id": channel,
                        "playlist_id": meta["playlist_id"],
                    }
                    legacy.update(done=True, superseded=True)
                    save_scan(store, run, legacy, cache)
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
            saved.update(channel_id=channel, playlist_id=meta["playlist_id"], scope=scope)
            store.save_job(run["id"], saved)


def uploads_step(
    store,
    run,
    client,
    budget,
    cache,
    days,
    channels=None,
    scheduled=False,
    restrict_pages=False,
    metadata_only=False,
):
    channels = seed_channels(store, cache, run) if channels is None else channels
    channel_circuit = cache.get("youtube-circuit:channels") or {}
    channels_blocked = bool(
        channel_circuit.get("retry_at")
        and datetime.fromisoformat(channel_circuit["retry_at"]) > utcnow()
    )
    due = [
        c
        for c in channels
        if not channels_blocked
        and (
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
            schedule_uploads(store, run, cache, days, channels)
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
    if metadata_only:
        return "circuit_open" if channels_blocked else ""
    if not scheduled:
        schedule_uploads(store, run, cache, days, channels)
    prefix = (
        "uploads:" + next(iter(channels)) + ":"
        if restrict_pages and len(channels) == 1
        else "uploads:"
    )
    pages = [
        p
        for p in store.jobs(run["id"], prefix)
        if p["key"].startswith("uploads:")
        and ready(p)
        and (not restrict_pages or p["channel_id"] in channels)
        and fresh_playlist(cache.get("channel:" + p["channel_id"]))
    ]
    if not pages:
        return "circuit_open" if channels_blocked else ""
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
        # 초기 확보에서는 보관 기간 내 원문을 재사용해 신규 ID에 호출을 쓴다.
        # 최근 업로드 갱신은 하루 기준을 유지한다.
        # 재사용으로 원문의 fetched_at/30일 만료를 연장하지 않는다.
        records, missing = [], []
        reuse_days = 30 if page["scope"] == "backfill" else 1
        for video_id in page["ids"]:
            previous = store.video(video_id)
            if previous and datetime.fromisoformat(previous["fetched_at"]) > utcnow() - timedelta(
                days=reuse_days
            ):
                records.append(previous)
            else:
                missing.append(video_id)
        if missing:
            fetched = details(client, missing, [page["key"]])
            for record in fetched:
                store.save_video(record)
            records.extend(fetched)
        budget.stats["uploads_candidates"] = budget.stats.get("uploads_candidates", 0) + len(
            page["ids"]
        )
        budget.stats["uploads_detail_cache_hits"] = (
            budget.stats.get("uploads_detail_cache_hits", 0) + len(page["ids"]) - len(missing)
        )
        options = run.get("collection_options", {})
        record_intake(store, records, "uploads", options, budget.stats)
        records = [
            r
            for r in records
            if r.get("available")
            and r.get("paid_promotion") is True
            and (options.get("target_language", "ko") == "all" or video_language(r) != "outside")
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
            if page["scope"] == "recent" or not meta.get("last_success"):
                meta = cache.get("channel:" + page["channel_id"]) or {}
                meta["last_success"] = page.get("scheduled_at", page["source_fetched_at"])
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
        budget.stats["uploads_pages"] = budget.stats.get("uploads_pages", 0) + 1
        budget.stats["discovery_steps"] = budget.stats.get("discovery_steps", 0) + 1
        return ""
    except APIError as exc:
        if exc.reason == "playlistNotFound":
            # 비공개/삭제된 uploads 한 개가 전체 작업과 다른 채널을 중단하지 않는다.
            # 이미 수집된 영상·공개 관계는 기존 검증/만료 정책에 맡긴다.
            page.update(done=True, unavailable=True, api_error=exc.diagnostics)
            page.pop("retry_at", None)
            save_scan(store, run, page, cache)
            meta.update(playlist_id=None, next_at=(utcnow() + timedelta(days=1)).isoformat())
            cache.set(
                "channel:" + page["channel_id"],
                meta,
                expires=datetime.fromisoformat(meta["fetched_at"]) + timedelta(days=30),
            )
            return ""
        return failed_page(page, exc, store, run, cache)
