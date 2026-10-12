"""검색 한 페이지와 분석을 교대하며 run을 넘어 구간별 진행을 유지한다."""

from datetime import datetime, timedelta

from automation.automatic_contract import fingerprint
from automation.collector.research import APIError, execute
from automation.collector.research_store import utcnow
from automation.collector.source_details import cached_details
from automation.collector.supply_funnel import record_intake

ORDERS = ("date", "relevance", "viewCount")
SCOPES = ("recent", "month", "archive")


def resumable_reason(error):
    if error.reason not in {
        "quotaExceeded",
        "dailyLimitExceeded",
        "network_error",
        "temporary_api_error",
        "circuit_open",
    }:
        raise error
    return "network_error" if error.reason == "temporary_api_error" else error.reason


def save_scan(store, run, scan, cache=None):
    if scan["done"] and not scan.get("completed_at"):
        now = utcnow()
        scan["completed_at"] = now.isoformat()
        scan["rescan_at"] = (
            now
            + timedelta(
                hours=6
                if scan.get("scope") == "recent"
                else 24
                if scan.get("scope") == "month"
                else 168
            )
        ).isoformat()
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


def extend_window(store, run, options, cache=None):
    now = utcnow()
    days = max(1, min(90, int(options["days"])))
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    cutoff = now - timedelta(days=days)
    generation = str(int(now.timestamp()) // (6 * 3600))
    language = options.get("target_language", "ko")
    existing = {
        row[0]
        for row in store.connection.execute("SELECT key FROM jobs WHERE run_id=?", (run["id"],))
    }
    # UTC 날짜의 고정 구간: 매 run마다 달라지는 since로 backfill을 다시 만들지 않는다.
    for age in range(days + 1):
        since = midnight - timedelta(days=age)
        until = min(now, since + timedelta(days=1))
        if until <= cutoff or until <= since:
            continue
        scope = (
            "recent"
            if since >= midnight - timedelta(days=2)
            else "month"
            if age < 30
            else "archive"
        )
        for order in ORDERS:
            epoch = generation if scope == "recent" else "backfill"
            key = f"scan:{scope}:{order}:{since.isoformat()}:{epoch}:{language}"
            scan = store.job(run["id"], key) if key in existing else None
            scan = scan or (cache.get("discovery:" + key) if cache else None)
            if scan and scan["done"] and not scan.get("expired_window"):
                extended = scope == "recent" and datetime.fromisoformat(scan["until"]) < until
                due = not scan.get("rescan_at") or datetime.fromisoformat(scan["rescan_at"]) <= now
                if extended or due:
                    scan = {
                        "key": key,
                        "since": max(
                            since, datetime.fromisoformat(scan["until"]) - timedelta(minutes=5)
                        ).isoformat()
                        if extended
                        else since.isoformat(),
                        "until": until.isoformat(),
                        "scope": scope,
                        "order": order,
                        "generation": epoch,
                        "language": language,
                        "persistent": True,
                        "done": False,
                        "rescan": True,
                    }
            if key in existing and scan and scan["done"]:
                continue
            scan = scan or {
                "key": key,
                "since": max(since, now - timedelta(hours=48)).isoformat()
                if scope == "recent"
                else since.isoformat(),
                "until": until.isoformat(),
                "scope": scope,
                "order": order,
                "generation": epoch,
                "language": language,
                "persistent": True,
                "done": False,
            }
            store.save_job(run["id"], scan)
    # 세대가 바뀌어도 아직 기간 안의 다음 페이지를 버리지 않는다.
    for page in store.jobs(run["id"], "scan:"):
        if (
            page["key"].startswith("scan:")
            and page.get("scope") == "recent"
            and datetime.fromisoformat(page["until"]) <= cutoff
            and not page.get("ids")
        ):
            page.update(done=True, superseded=True)
            save_scan(store, run, page, cache)
    run["until"] = now.isoformat()
    run["automatic_version"] = 4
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
    page["api_error"] = exc.diagnostics
    save_scan(store, run, page, cache)
    return reason


def discover(store, run, client, budget, heartbeat, options=None, cache=None):
    """한 검색 구간만 전진한다. 상세 실패 시 저장한 ID에서 재개한다."""
    for page in store.jobs(run["id"], prefix="paid:"):
        if not page["key"].startswith("paid:"):
            continue
        key = "scan:" + page["key"]
        buffered = "records" in page
        if not store.job(run["id"], key):
            store.save_job(
                run["id"],
                {
                    "key": key,
                    "since": page["since"],
                    "until": page["until"],
                    "order": "viewCount",
                    "language": "ko",
                    "scope": "month",
                    "token": page.get("next_token") if buffered else page.get("token"),
                    "done": bool(page["done"] or buffered and not page.get("next_token")),
                },
            )
        page.pop("next_token", None)
        if not buffered:
            page.update(records=[], index=0, done=True)
        store.save_job(run["id"], page)
    scans = [p for p in store.jobs(run["id"], prefix="scan:") if ready(p)]
    cursor = run.get("search_turn", 0)
    selected = None
    for offset in range(3):
        scope = SCOPES[(cursor + offset) % 3]
        group = [p for p in scans if p.get("scope", "month") == scope]
        if group:
            # 마지막 방문 시각으로 각 정렬·날짜를 순환한다.
            selected = min(group, key=lambda p: (p.get("visited_at", ""), p["since"], p["key"]))
            run["search_turn"] = (cursor + offset + 1) % 3
            break
    if selected is None:
        return ""
    scan = selected
    if scan.get("source_fetched_at") and datetime.fromisoformat(
        scan["source_fetched_at"]
    ) <= utcnow() - timedelta(days=30):
        for key in ("ids", "token", "next_token", "seen", "source_fetched_at"):
            scan.pop(key, None)
    scan["visited_at"] = utcnow().isoformat()
    store.save_run(run)
    days = int((options or {}).get("days", 90))
    cutoff = utcnow() - timedelta(days=days)
    if datetime.fromisoformat(scan["until"]) <= cutoff and "ids" not in scan:
        scan.update(done=True, expired_window=True)
        save_scan(store, run, scan, cache)
        budget.stats["discovery_steps"] = budget.stats.get("discovery_steps", 0) + 1
        return ""
    try:
        budget.check()
        if "ids" not in scan:
            params = {
                "part": "snippet",
                "type": "video",
                "videoPaidProductPlacement": "true",
                "order": scan.get("order", "viewCount"),
                "publishedAfter": scan["since"],
                "publishedBefore": scan["until"],
                "maxResults": 50,
            }
            if scan.get("language", "ko") != "all":
                params["relevanceLanguage"] = scan.get("language", "ko")
            if scan.get("token"):
                params["pageToken"] = scan["token"]
            response = execute(client.search().list(**params))
            scan["ids"] = list(dict.fromkeys(i["id"]["videoId"] for i in response.get("items", [])))
            scan["next_token"] = response.get("nextPageToken")
            scan["source_fetched_at"] = utcnow().isoformat()
            save_scan(store, run, scan, cache)
        previous_ids = {video_id for video_id in scan["ids"] if store.video(video_id)}
        records = (
            cached_details(store, client, scan["ids"], [scan["key"]], budget.stats)
            if scan["ids"]
            else []
        )
        order = scan.get("order", "viewCount")
        counter = "search_new_ids_" + order
        budget.stats[counter] = budget.stats.get(counter, 0) + len(set(scan["ids"]) - previous_ids)
        record_intake(store, records, "search", options or {}, budget.stats)
        # 검색 색인에서 기간 밖 결과가 반환되어도 신규 발굴 범위를 지킨다.
        records = [
            r
            for r in records
            if not r.get("published_at")
            or datetime.fromisoformat(r["published_at"].replace("Z", "+00:00")) >= cutoff
        ]
        enqueue(store, run, records, budget)
        token = scan.pop("next_token", None)
        scan.pop("ids", None)
        if datetime.fromisoformat(scan["until"]) <= cutoff:
            scan.update(done=True, expired_window=True)
        elif token:
            seen = scan.setdefault("seen", [])
            if token in seen:
                raise APIError("api_error", resource="search", category="repeated_page_token")
            seen.append(token)
            scan["token"] = token
        else:
            scan["done"] = True
        scan.pop("retry_at", None)
        save_scan(store, run, scan, cache)
        budget.stats["discovery_steps"] = budget.stats.get("discovery_steps", 0) + 1
        heartbeat(budget.stats, {"run_id": run["id"]})
        return ""
    except APIError as exc:
        budget.stats["discovery_steps"] = budget.stats.get("discovery_steps", 0) + 1
        return failed_page(scan, exc, store, run, cache)
