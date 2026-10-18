"""최신·조회수 상위 유료광고를 고정 실행 구간과 페이지 예산으로 직접 확보한다."""

import json
from datetime import datetime, timedelta

from automation.automatic_contract import fingerprint, video_language
from automation.collector.research import APIError, execute
from automation.collector.research_store import utcnow
from automation.collector.source_details import cached_details
from automation.collector.supply_funnel import record_intake
from automation.collector.youtube_requests import purpose

SCAN_PREFIX = "scan:paid-v1:"
LANES = (("recent", "date", 7, 6, 3), ("popular", "viewCount", 30, 12, 5))
KOREAN_TOPICS = "브이로그|리뷰|먹방|일상|추천|여행|운동|뷰티|게임"
# 같은 3/5페이지 예산을 분할한다. 주제어에 잡히지 않는 새 채널도 계속 발견한다.
KOREAN_ROUTES = {
    "recent": (
        ("near", "relevance", 2, 1, ""),
        ("week", "relevance", 7, 1, ""),
        ("global", "date", 7, 1, ""),
    ),
    "popular": (
        ("topics", "viewCount", 30, 4, KOREAN_TOPICS),
        ("global", "viewCount", 30, 1, ""),
    ),
}


def resumable_reason(error):
    if error.reason not in {
        "quotaExceeded",
        "dailyLimitExceeded",
        "network_error",
        "temporary_api_error",
        "circuit_open",
        "budget_exhausted",
    }:
        raise error
    return "network_error" if error.reason == "temporary_api_error" else error.reason


def save_scan(store, run, scan, cache=None):
    if scan["done"] and not scan.get("completed_at"):
        now = utcnow()
        scan["completed_at"] = now.isoformat()
    store.save_job(run["id"], scan)
    if cache is not None and scan.get("persistent"):
        # 완료 기록에는 API pageToken/ID를 보존하지 않는다.
        saved = (
            {
                k: v
                for k, v in scan.items()
                if k
                in {
                    "key",
                    "scope",
                    "order",
                    "language",
                    "generation",
                    "since",
                    "until",
                    "done",
                    "persistent",
                    "superseded",
                    "expired_window",
                    "completed_at",
                    "rescan_at",
                    "region",
                    "max_pages",
                    "pages",
                    "truncated",
                    "fallback_order",
                    "fallback_since",
                    "strategy",
                    "priority",
                    "query",
                    "yield",
                }
            }
            if scan["done"]
            else scan
        )
        cache.set(
            "discovery:" + scan["key"],
            saved,
            days=3650
            if scan["done"]
            else min(
                30,
                max(
                    0,
                    (
                        datetime.fromisoformat(scan.get("source_fetched_at", utcnow().isoformat()))
                        + timedelta(days=30)
                        - utcnow()
                    ).total_seconds()
                    / 86400,
                ),
            ),
        )


def retire_broad_discovery(store, run):
    """기존 탐색 커서는 보관하고 확보된 ID는 상세 갱신 큐로 원자적으로 인계한다."""
    if run.get("paid_discovery_version") == 1:
        return
    db = store.connection
    cursor = 0
    while rows := db.execute(
        "SELECT rowid,run_id,key,payload FROM jobs WHERE rowid>? "
        "AND (key LIKE 'scan:%' OR key LIKE 'uploads:%' OR key LIKE 'channel-search:%' OR key LIKE 'paid:%') "
        "AND key NOT LIKE 'scan:paid-v1:%' AND json_extract(payload,'$.done')=0 ORDER BY rowid LIMIT 250",
        (cursor,),
    ).fetchall():
        with db:
            for _, source_run, key, payload in rows:
                if not key.startswith(
                    ("scan:", "uploads:", "channel-search:", "paid:")
                ) or key.startswith(SCAN_PREFIX):
                    continue
                page = json.loads(payload)
                if page.get("done") or page.get("records") or page.get("outbox"):
                    continue
                ids = page.get("ids", [])
                if ids:
                    target = "refresh:buffered:" + fingerprint([source_run, key])
                    if store.job(run["id"], target) is None:
                        buffered = {
                            "key": target,
                            "ids": ids,
                            "done": False,
                            **{
                                k: page[k]
                                for k in ("retry_at", "retry_reason", "source_fetched_at")
                                if k in page
                            },
                        }
                        db.execute(
                            "INSERT INTO jobs VALUES (?,?,?)",
                            (run["id"], target, json.dumps(buffered)),
                        )
                        store._index_job(run["id"], buffered)
                # token/IDs/호출 이력은 삭제하지 않는다. 새 검색만 예약하지 않는다.
                page.update(done=True, retired_discovery=True)
                db.execute(
                    "UPDATE jobs SET payload=? WHERE run_id=? AND key=?",
                    (json.dumps(page), source_run, key),
                )
                store._index_job(source_run, page)
        cursor = rows[-1][0]
    run["paid_discovery_version"] = 1
    store.save_run(run)


def extend_window(store, run, options, cache=None):
    now = utcnow()
    language = options.get("target_language", "ko")
    for scope, order, days, hours, pages in LANES:
        generation = str(int(now.timestamp()) // (hours * 3600))
        key = f"{SCAN_PREFIX}{scope}:{generation}:{language}:KR"
        # 기존 세대는 완료/호출 합계/대기 ID/커서를 그대로 재개한다.
        # 업그레이드나 run 교체가 같은 시간대에 새 페이지 예산을 만들지 않는다.
        legacy = store.job(run["id"], key) or (cache.get("discovery:" + key) if cache else None)
        if legacy:
            store.save_job(run["id"], legacy)
            continue
        routes = KOREAN_ROUTES[scope] if language == "ko" else (("", order, days, pages, ""),)
        for priority, (strategy, route_order, route_days, route_pages, query) in enumerate(routes):
            route_key = key + ":" + strategy if strategy else key
            if store.job(run["id"], route_key):
                continue
            scan = cache.get("discovery:" + route_key) if cache else None
            if scan is None:
                route_days = min(route_days, max(1, int(options.get("days", 30))))
                scan = {
                    "key": route_key,
                    "scope": scope,
                    "order": route_order,
                    "language": language,
                    "region": "KR",
                    "since": (now - timedelta(days=route_days)).isoformat(),
                    "until": now.isoformat(),
                    "max_pages": route_pages,
                    "pages": 0,
                    "persistent": True,
                    "done": False,
                }
                if strategy:
                    scan.update(strategy=strategy, priority=priority, query=query)
            store.save_job(run["id"], scan)
    run["until"] = now.isoformat()
    store.save_run(run)


def enqueue(store, run, records, budget):
    for record in records:
        key = "analysis:" + record["video_id"]
        queued = store.job(run["id"], key)
        previous = (
            (queued or {}).get("records", [None])[0]
            if (queued or {}).get("records")
            else store.video(record["video_id"])
        )
        store.save_video(record)
        if queued is None:
            queued = {"key": key, "records": [record], "index": 0, "done": False}
        elif queued.get("outbox"):
            queued["pending_record"] = record
        elif (
            not queued["done"]
            and previous
            and fingerprint(
                {
                    k: v
                    for k, v in previous.items()
                    if k
                    not in {
                        "fetched_at",
                        "discovery",
                        "supplemental_sources",
                        "title_source_version",
                    }
                }
            )
            == fingerprint(
                {
                    k: v
                    for k, v in record.items()
                    if k
                    not in {
                        "fetched_at",
                        "discovery",
                        "supplemental_sources",
                        "title_source_version",
                    }
                }
            )
        ):
            # 재발견이 보정 대기 기한이나 호출 횟수를 초기화하지 않는다.
            queued["records"] = [record]
        else:
            queued.update(records=[record], index=0, done=False)
        store.save_job(run["id"], queued)
    budget.stats["discovered"] = store.connection.execute(
        "SELECT count(*) FROM jobs WHERE run_id=? AND key>=? AND key<?",
        (run["id"], "analysis:", "analysis:\uffff"),
    ).fetchone()[0]


def ready(page):
    return not page["done"] and (
        not page.get("retry_at") or datetime.fromisoformat(page["retry_at"]) <= utcnow()
    )


def failed_page(page, exc, store, run, cache):
    reason = resumable_reason(exc)
    page.update(retry_reason=reason, retry_at=(utcnow() + timedelta(minutes=5)).isoformat())
    if cache:
        bucket = (
            "other"
            if "ids" in page or page["key"].startswith(("refresh:", "uploads:"))
            else "search"
        )
        pause = cache.get("youtube-pause:" + bucket)
        if pause:
            page["retry_at"] = pause["retry_at"]
    if exc.reason == "budget_exhausted" and cache:
        pause = cache.get("youtube-budget-pause:" + bucket)
        if pause:
            page["retry_at"] = pause["retry_at"]
    page["api_error"] = exc.diagnostics
    save_scan(store, run, page, cache)
    return reason


def discover(store, run, client, budget, heartbeat, options=None, cache=None):
    """한 페이지씩 확보한다. 상세 실패·예산 대기는 저장한 ID/커서에서 재개한다."""
    scans = [p for p in store.jobs(run["id"], prefix=SCAN_PREFIX) if ready(p)]
    if not scans:
        return ""
    scopes = ("recent", "popular")
    turn = run.get("search_turn", 0) % 2
    group = [p for p in scans if p["scope"] == scopes[turn]] or scans
    scan = min(group, key=lambda p: (p.get("visited_at", ""), p["until"], p.get("priority", 0)))
    run["search_turn"] = 1 - scopes.index(scan["scope"])
    scan["visited_at"] = utcnow().isoformat()
    store.save_run(run)
    order = scan.get("fallback_order", scan["order"])
    since = scan.get("fallback_since", scan["since"])
    route = "paid_" + scan["scope"]
    if scan.get("strategy"):
        route += ":" + scan["strategy"]
    try:
        budget.check()
        if "ids" not in scan:
            params = {
                "part": "snippet",
                "type": "video",
                "videoPaidProductPlacement": "true",
                "regionCode": "KR",
                "order": order,
                "publishedAfter": since,
                "publishedBefore": scan["until"],
                "maxResults": 50,
            }
            if scan["language"] != "all":
                params["relevanceLanguage"] = scan["language"]
            if scan.get("query"):
                params["q"] = scan["query"]
            if scan.get("token"):
                params["pageToken"] = scan["token"]
            with purpose(budget, route, run["id"]):
                response = execute(client.search().list(**params))
            scan["ids"] = list(
                dict.fromkeys(
                    item["id"]["videoId"]
                    for item in response.get("items", [])
                    if item.get("id", {}).get("videoId")
                )
            )
            scan["next_token"] = response.get("nextPageToken")
            scan["source_fetched_at"] = utcnow().isoformat()
            save_scan(store, run, scan, cache)
        previous_ids = {video_id for video_id in scan["ids"] if store.video(video_id)}
        with purpose(budget, route, run["id"]):
            records = (
                cached_details(store, client, scan["ids"], [scan["key"]], budget.stats)
                if scan["ids"]
                else []
            )
        counter = "search_new_ids_" + order
        budget.stats[counter] = budget.stats.get(counter, 0) + len(set(scan["ids"]) - previous_ids)
        record_intake(
            store,
            records,
            "search",
            {
                **(options or {}),
                "since": since,
                "until": scan["until"],
                "target_language": scan["language"],
            },
            budget.stats,
        )
        selected = []
        for record in records:
            store.save_video(record)
            if not record.get("available") or record.get("paid_promotion") is not True:
                continue
            if scan["language"] == "ko" and video_language(record) == "outside":
                continue
            try:
                published = datetime.fromisoformat(record["published_at"].replace("Z", "+00:00"))
            except (KeyError, ValueError, TypeError):
                continue
            if (
                not datetime.fromisoformat(since)
                <= published
                <= datetime.fromisoformat(scan["until"])
            ):
                continue
            selected.append(record)
        confirmed = [r for r in selected if video_language(r) == "confirmed"]
        metrics = scan.setdefault("yield", {})
        for name, value in {
            "returned": len(records),
            "confirmed": len(confirmed),
            "new_confirmed": sum(
                store.job(run["id"], "analysis:" + r["video_id"]) is None for r in confirmed
            ),
            "uncached_ids": len(set(scan["ids"]) - previous_ids),
        }.items():
            metrics[name] = metrics.get(name, 0) + value
        enqueue(store, run, selected, budget)
        token = scan.pop("next_token", None)
        scan.pop("ids", None)
        scan["pages"] = scan.get("pages", 0) + 1
        fallback = (
            scan["scope"] == "recent"
            and not scan.get("strategy")
            and scan["language"] == "ko"
            and order == "date"
            and scan["pages"] == 1
            and bool(records)
            and not any(video_language(record) == "confirmed" for record in selected)
            and scan["pages"] < scan["max_pages"]
        )
        if fallback:
            # 날짜순은 언어 우선을 무시할 수 있다. 남은 같은 페이지 예산에서
            # 최근 48시간의 한국어 관련도 검색으로 전환하며 원래 커서는 보관한다.
            scan["date_cursor"] = {
                "token": token,
                "seen": scan.get("seen", []),
                "fetched_at": scan["source_fetched_at"],
            }
            scan["fallback_order"] = "relevance"
            scan["fallback_since"] = max(
                datetime.fromisoformat(scan["since"]),
                datetime.fromisoformat(scan["until"]) - timedelta(hours=48),
            ).isoformat()
            scan.pop("token", None)
            scan["seen"] = []
            scan["done"] = False
            scan["truncated"] = False
        else:
            if token and token in scan.get("seen", []):
                raise APIError("api_error", resource="search", category="repeated_page_token")
            if token:
                scan.setdefault("seen", []).append(token)
                scan["token"] = token
            scan["done"] = not token or scan["pages"] >= scan["max_pages"]
            scan["truncated"] = bool(token and scan["done"])
        scan.pop("retry_at", None)
        scan.pop("retry_reason", None)
        save_scan(store, run, scan, cache)
        budget.stats["discovery_steps"] = budget.stats.get("discovery_steps", 0) + 1
        heartbeat(budget.stats, {"run_id": run["id"]})
        return ""
    except APIError as exc:
        budget.stats["discovery_steps"] = budget.stats.get("discovery_steps", 0) + 1
        return failed_page(scan, exc, store, run, cache)
