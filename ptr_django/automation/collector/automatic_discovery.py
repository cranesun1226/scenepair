"""최근 영상 확보를 분석보다 먼저 완료한다. 체크포인트와 원문은 기존 Store에 보존한다."""

from datetime import datetime, timedelta

from automation.collector.research import APIError, details, execute
from automation.collector.research_store import utcnow


def resumable_reason(error):
    if error.reason not in {
        "quotaExceeded",
        "dailyLimitExceeded",
        "network_error",
        "temporary_api_error",
    }:
        raise error
    return "network_error" if error.reason == "temporary_api_error" else error.reason


def extend_window(store, run, options):
    """오래된 부분 작업을 재개해도 최근 7일의 새 영상 구간을 먼저 추가한다."""
    now = utcnow()
    boundary = datetime.fromisoformat(run["until"])
    if now - boundary < timedelta(hours=1):
        return
    since = max(boundary, now - timedelta(days=min(7, options["days"])))
    until = now
    while until > since:
        beginning = max(since, until - timedelta(days=1))
        store.save_job(
            run["id"],
            {
                "key": "paid:" + beginning.isoformat(),
                "since": beginning.isoformat(),
                "until": until.isoformat(),
                "done": False,
            },
        )
        until = beginning
    run["until"] = now.isoformat()
    store.save_run(run)


def discover(store, run, client, budget, heartbeat):
    """검색·상세를 영속 대기 목록에 저장한다. API 제한 후에도 확보한 영상은 분석한다."""
    # 이전 체크포인트의 현재 페이지·영수증은 기존 분석 작업에 그대로 남긴다.
    jobs = store.jobs(run["id"])
    by_key = {p["key"]: p for p in jobs}
    keys = set(by_key)
    for page in jobs:
        if not page["key"].startswith("paid:"):
            continue
        scan_key = "scan:" + page["key"]
        buffered = "records" in page
        scan = {
            "key": scan_key,
            "since": page["since"],
            "until": page["until"],
            "done": bool(page["done"] or buffered and not page.get("next_token")),
        }
        token = page.get("next_token") if buffered else page.get("token")
        if token:
            scan["token"] = token
        if scan_key not in keys:
            store.save_job(run["id"], scan)
        # scan 저장 직후 중단돼도 이전 분석 페이지의 전환을 다음 실행에서 마친다.
        page.pop("next_token", None)
        if not buffered:
            page.update(records=[], index=0, done=True)
        store.save_job(run["id"], page)
    discovered = sum(k.startswith("analysis:") for k in keys)
    reason = ""
    # 기존 공개 근거의 삭제·유료 표시 변경을 신규 상세보다 먼저 확보한다.
    for page in store.jobs(run["id"]):
        if not page["key"].startswith("refresh:") or page["done"] or "records" in page:
            continue
        try:
            page.update(records=details(client, page["ids"], [page["key"]]), index=0)
            for record in page["records"]:
                store.save_video(record)
            store.save_job(run["id"], page)
        except APIError as exc:
            failure = resumable_reason(exc)
            reason = reason or failure
            break
    cutoff = utcnow() - timedelta(days=7)
    for scan in sorted(
        (p for p in store.jobs(run["id"]) if p["key"].startswith("scan:")),
        key=lambda p: p["until"],
        reverse=True,
    ):
        if scan["done"]:
            continue
        expired = datetime.fromisoformat(scan["until"]) <= cutoff
        if expired and "ids" not in scan:
            scan["done"] = True
            scan["expired_window"] = True
            store.save_job(run["id"], scan)
            continue
        try:
            while not scan["done"]:
                budget.check()
                if "ids" not in scan:
                    params = {
                        "part": "snippet",
                        "type": "video",
                        "videoPaidProductPlacement": "true",
                        "order": "viewCount",
                        "publishedAfter": scan["since"],
                        "publishedBefore": scan["until"],
                        "relevanceLanguage": "ko",
                        "maxResults": 50,
                    }
                    if scan.get("token"):
                        params["pageToken"] = scan["token"]
                    response = execute(client.search().list(**params))
                    scan["ids"] = list(
                        dict.fromkeys(item["id"]["videoId"] for item in response.get("items", []))
                    )
                    scan["next_token"] = response.get("nextPageToken")
                    store.save_job(run["id"], scan)
                # 검색 성공 뒤 상세 API가 제한돼도 ID·다음 페이지를 잃지 않는다.
                records = details(client, scan["ids"], [scan["key"]]) if scan["ids"] else []
                for record in records:
                    key = "analysis:" + record["video_id"]
                    store.save_video(record)
                    queued = by_key.get(key)
                    if queued is None:
                        queued = {"key": key, "records": [record], "index": 0, "done": False}
                        discovered += 1
                    elif queued.get("outbox"):
                        # 불명확한 송신의 원 영수증은 유지하고 최신 상세는 접수 뒤 분석한다.
                        queued["pending_record"] = record
                    else:
                        queued.update(records=[record], index=0, done=False)
                    store.save_job(run["id"], queued)
                    by_key[key] = queued
                    keys.add(key)
                budget.stats["discovered"] = discovered
                token = scan.pop("next_token", None)
                scan.pop("ids", None)
                if expired:
                    # 검색 당시 확보한 ID는 처리하되 지난 구간의 다음 페이지는 요청하지 않는다.
                    scan["done"] = True
                    scan["expired_window"] = True
                elif token:
                    seen = scan.setdefault("seen", [])
                    if token in seen:
                        raise APIError("repeated_page_token")
                    seen.append(token)
                    scan["token"] = token
                else:
                    scan["done"] = True
                store.save_job(run["id"], scan)
                heartbeat(budget.stats, {"run_id": run["id"]})
        except APIError as exc:
            failure = resumable_reason(exc)
            reason = reason or failure
            break
    return reason
