"""검색·업로드 재생목록·기업 조사 → 검수 ZIP. 시트와 서비스 DB에는 연결하지 않는다."""

from __future__ import annotations

import json
import hashlib
import os
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from company_research import CompanyResearch
from research_bundle import export_bundle
from research_detector import suggestions
from research_store import Store, stamp, utcnow
from youtube_client import build_client


class APIError(Exception):
    def __init__(self, reason):
        allowed = {
            "quotaExceeded",
            "dailyLimitExceeded",
            "keyInvalid",
            "accessNotConfigured",
            "forbidden",
            "authError",
            "insufficientPermissions",
            "temporary_api_error",
            "network_error",
            "api_error",
            "budget_exhausted",
        }
        self.reason = reason if reason in allowed else "api_error"
        super().__init__(self.reason)


def execute(request, budget=None):
    from googleapiclient.errors import HttpError
    from httplib2 import HttpLib2Error

    for attempt in range(3):
        if budget is not None:
            if budget[0] <= 0:
                raise APIError("budget_exhausted")
            budget[0] -= 1
        try:
            return request.execute()
        except HttpError as exc:
            try:
                reason = (
                    json.loads(exc.content)
                    .get("error", {})
                    .get("errors", [{}])[0]
                    .get("reason", "api_error")
                )
            except (ValueError, AttributeError, IndexError):
                reason = "api_error"
            if exc.resp.status == 401:
                reason = "authError"
            if exc.resp.status != 429 and exc.resp.status < 500:
                raise APIError(reason) from None
            if attempt == 2:
                raise APIError("temporary_api_error") from None
            try:
                delay = min(30, max(0, float(exc.resp.get("retry-after", 2**attempt))))
            except ValueError:
                delay = 2**attempt
            time.sleep(delay)
        except (OSError, TimeoutError, HttpLib2Error):
            if attempt == 2:
                raise APIError("network_error") from None
            time.sleep(2**attempt)


def video_record(item, discovery):
    snippet = item.get("snippet") or {}
    details = item.get("paidProductPlacementDetails") or {}
    paid = details.get("hasPaidProductPlacement")
    return {
        "video_id": item["id"],
        "url": "https://www.youtube.com/watch?v=" + item["id"],
        "channel_id": snippet.get("channelId", ""),
        "channel_name": snippet.get("channelTitle", ""),
        "title": snippet.get("title", ""),
        "description": snippet.get("description", ""),
        "published_on": snippet.get("publishedAt", "")[:10],
        "published_at": snippet.get("publishedAt", ""),
        "paid_promotion": paid if isinstance(paid, bool) else None,
        "fetched_at": stamp(),
        "discovery": discovery,
        "available": True,
    }


def details(client, ids, discovery):
    response = execute(
        client.videos().list(
            part="snippet,contentDetails,paidProductPlacementDetails", id=",".join(ids)
        )
    )
    records = [
        video_record(item, discovery)
        for item in response.get("items", [])
        if item.get("id") in ids
    ]
    # Brand Partner Access는 일부 영상에서만 제공된다. 이 보조 호출의 실패는 무시한다.
    try:
        partners = execute(client.videos().list(part="brandPartner", id=",".join(ids)))
        lookup = {
            item["id"]: item.get("brandPartner") for item in partners.get("items", [])
        }
        for record in records:
            record["brand_partner"] = lookup.get(record["video_id"])
    except APIError:
        pass
    found = {record["video_id"] for record in records}
    for video_id in set(ids) - found:
        records.append(
            {
                "video_id": video_id,
                "url": "https://www.youtube.com/watch?v=" + video_id,
                "available": False,
                "fetched_at": stamp(),
                "discovery": discovery,
            }
        )
    return records


def start_jobs(store, run, terms):
    until = datetime.fromisoformat(run["until"])
    since = datetime.fromisoformat(run["since"])
    index = 0
    while until > since:
        beginning = max(since, until - timedelta(days=30))
        for term in terms:
            for mode in ["paid", "유료광고", "협찬"]:
                store.save_job(
                    run["id"],
                    {
                        "key": f"search:{index}",
                        "stage": "search",
                        "query": term if mode == "paid" else term + " " + mode,
                        "paid": mode == "paid",
                        "since": beginning.isoformat(),
                        "until": until.isoformat(),
                        "done": False,
                    },
                )
                index += 1
        until = beginning


def perform(store, run, client, researcher, budget=80, extraction=False):
    search_budget = [budget]
    fatal = False
    # 기존 API 사본과 재개 중 만료된 ID도 다시 조회해 삭제·비공개·설명 변경을 전달한다.
    if not run.get("refresh_scheduled"):
        retained = [row[0] for row in store.connection.execute("SELECT id FROM videos")]
        run["video_ids"] = list(dict.fromkeys(run["video_ids"] + retained))
        for offset in range(0, len(retained), 50):
            store.save_job(
                run["id"],
                {
                    "key": f"refresh:{offset}",
                    "stage": "refresh",
                    "ids": retained[offset : offset + 50],
                    "done": False,
                },
            )
        run["refresh_scheduled"] = True
    missing = [key for key in run["video_ids"] if not store.video(key)]
    for offset in range(0, len(missing), 50):
        store.save_job(
            run["id"],
            {
                "key": f"expired:{offset}",
                "stage": "refresh",
                "ids": missing[offset : offset + 50],
                "done": False,
            },
        )
    store.save_run(run)
    # 발견한 채널의 재생목록 작업을 즉시 넣고, 검색 작업은 예산만큼 진행한다.
    index = 0
    while index < len(store.jobs(run["id"])):
        job = store.jobs(run["id"])[index]
        index += 1
        if job.get("done"):
            continue
        if (
            job["stage"] == "search"
            and search_budget[0] <= 0
            and job.get("pending_ids") is None
        ):
            continue
        try:
            if job["stage"] == "refresh":
                response, ids = {}, job["ids"]
            elif job.get("pending_ids") is not None:
                response, ids = (
                    {"nextPageToken": job.get("pending_token")},
                    job["pending_ids"],
                )
            elif job["stage"] == "search":
                params = {
                    "part": "snippet",
                    "type": "video",
                    "q": job["query"],
                    "regionCode": "KR",
                    "relevanceLanguage": "ko",
                    "order": "date",
                    "publishedAfter": job["since"],
                    "publishedBefore": job["until"],
                    "maxResults": 50,
                }
                if job["paid"]:
                    params["videoPaidProductPlacement"] = "true"
                if job.get("page_token"):
                    params["pageToken"] = job["page_token"]
                response = execute(client.search().list(**params), search_budget)
                ids = [
                    item.get("id", {}).get("videoId")
                    for item in response.get("items", [])
                ]
            else:
                if not job.get("playlist"):
                    channels = execute(
                        client.channels().list(
                            part="contentDetails", id=job["channel_id"]
                        )
                    )
                    items = channels.get("items", [])
                    if not items:
                        job["done"] = True
                        store.save_job(run["id"], job)
                        continue
                    job["playlist"] = items[0]["contentDetails"]["relatedPlaylists"][
                        "uploads"
                    ]
                    store.save_job(run["id"], job)
                params = {
                    "part": "contentDetails,snippet",
                    "playlistId": job["playlist"],
                    "maxResults": 50,
                }
                if job.get("page_token"):
                    params["pageToken"] = job["page_token"]
                response = execute(client.playlistItems().list(**params))
                ids = [
                    item.get("contentDetails", {}).get("videoId")
                    for item in response.get("items", [])
                ]
            ids = list(
                dict.fromkeys(
                    value
                    for value in ids
                    if value and re.fullmatch(r"[A-Za-z0-9_-]{11}", value)
                )
            )
            job["pending_ids"], job["pending_token"] = (
                ids,
                response.get("nextPageToken"),
            )
            store.save_job(run["id"], job)
            records = details(client, ids, [job["key"]]) if ids else []
            dated = []
            for record in records:
                posted = record.get("published_at")
                if posted:
                    date = datetime.fromisoformat(posted.replace("Z", "+00:00"))
                    dated.append(date)
                    if job["stage"] != "refresh" and not datetime.fromisoformat(
                        run["since"]
                    ) <= date <= datetime.fromisoformat(run["until"]):
                        continue
                if record.get("available") and not posted:
                    record["metadata_incomplete"] = True
                old = store.video(record["video_id"])
                record["discovery"] = sorted(
                    set(record["discovery"] + (old or {}).get("discovery", []))
                )
                record["candidate_exported"] = (old or {}).get(
                    "candidate_exported", False
                )
                route = {
                    key: job[key]
                    for key in [
                        "stage",
                        "query",
                        "paid",
                        "since",
                        "until",
                        "channel_id",
                        "playlist",
                    ]
                    if key in job
                }
                provenance = (old or {}).get("discovery_details", []) + [route]
                record["discovery_details"] = list(
                    {
                        json.dumps(row, sort_keys=True): row for row in provenance
                    }.values()
                )[-50:]
                store.save_video(record)
                if record["video_id"] not in run["video_ids"]:
                    run["video_ids"].append(record["video_id"])
                channel = record.get("channel_id")
                if channel and channel not in run["channels"]:
                    run["channels"].append(channel)
                    store.save_job(
                        run["id"],
                        {
                            "key": "channel:" + channel,
                            "stage": "channel",
                            "channel_id": channel,
                            "done": False,
                        },
                    )
            token = response.get("nextPageToken")
            # uploads는 최신순이다. 날짜 미확인 항목이 있으면 조기에 종료하지 않는다.
            older = (
                job["stage"] == "channel"
                and dated
                and len(dated) == len(records)
                and max(dated) < datetime.fromisoformat(run["since"])
            )
            if token and token in job.get("seen_tokens", []):
                job["error"] = "repeated_page_token"
                job.pop("pending_ids", None)
                job.pop("pending_token", None)
                store.save_job(run["id"], job)
                continue
            if not token or older:
                job["done"] = True
            else:
                job.setdefault("seen_tokens", []).append(token)
                job["page_token"] = token
                store.save_job(run["id"], job)
                # 같은 작업을 끝까지 읽되 예산을 지킨다.
                index -= 1
            job.pop("error", None)
            job.pop("pending_ids", None)
            job.pop("pending_token", None)
            store.save_job(run["id"], job)
            store.save_run(run)
        except APIError as exc:
            job["error"] = exc.reason
            store.save_job(run["id"], job)
            if exc.reason in {
                "quotaExceeded",
                "dailyLimitExceeded",
                "keyInvalid",
                "accessNotConfigured",
                "forbidden",
                "authError",
                "insufficientPermissions",
            }:
                fatal = True
                break
    candidates, proposed, logos = [], [], {}
    for video_id in run["video_ids"]:
        record = store.video(video_id)
        if not record:
            continue
        if not record.get("available"):
            candidates.append(record)
            continue
        detected = suggestions(record, extraction)
        if not detected and not record.get("candidate_exported"):
            continue
        record["candidate_exported"] = True
        store.save_video(record)
        candidates.append(record)
        for suggestion in detected:
            fingerprint = hashlib.sha256(
                json.dumps(suggestion, sort_keys=True).encode()
            ).hexdigest()
            cached = store.proposal(suggestion["id"], fingerprint)
            result, logo = cached or researcher.investigate(suggestion)
            if not result.get("failures"):
                store.save_proposal(result, fingerprint, logo, record["fetched_at"])
            proposed.append(result)
            if logo:
                logos[result["logo"]["file"]] = logo
    run["complete"] = not fatal and all(
        job.get("done") for job in store.jobs(run["id"])
    )
    run["errors"] = [
        {"stage": job["stage"], "reason": job["error"]}
        for job in store.jobs(run["id"])
        if job.get("error")
    ]
    run["errors"] += [
        {"stage": "company", "reason": reason}
        for reason in sorted(
            {reason for row in proposed for reason in row.get("failures", [])}
        )
    ]
    run["complete"] = run["complete"] and not run["errors"]
    jobs = store.jobs(run["id"])
    run["stats"] = {
        "jobs": len(jobs),
        "finished_jobs": sum(bool(job.get("done")) for job in jobs),
        "search_calls": budget - search_budget[0],
        "channels": len(run["channels"]),
    }
    if run["complete"]:
        run["completed_at"] = stamp()
    store.save_run(run)
    return export_bundle(store, run, candidates, proposed, logos)


def main(args, settings):
    directory = Path(
        os.getenv("RESEARCH_DATA_DIR") or Path(__file__).parent / "research-data"
    )
    store = Store(directory)
    extraction = os.getenv("YOUTUBE_EXTRACTION_APPROVED", "false").lower() == "true"
    browser = os.getenv("RESEARCH_BROWSER", "false").lower() == "true"
    researcher = CompanyResearch(
        os.getenv("NAVER_SEARCH_CLIENT_ID", ""),
        os.getenv("NAVER_SEARCH_CLIENT_SECRET", ""),
        browser,
        provider=os.getenv("NAVER_SEARCH_PROVIDER", "developers"),
        search_approved=os.getenv("NAVER_SEARCH_APPROVED", "false").lower() == "true",
    )
    with store.locked():
        if args.mode == "purge":
            print(json.dumps({"stage": "purge", "complete": True}))
            return
        if args.mode == "enrich":
            if not args.input:
                raise ValueError("enrich에는 --input이 필요합니다.")
            content = Path(args.input).read_bytes()
            if len(content) > 2 * 1024 * 1024:
                raise ValueError("보완 대상은 2MB 이하로 지정해 주세요.")
            payload = json.loads(content)
            if payload.get("version") != 1:
                raise ValueError("지원하지 않는 보완 형식입니다.")
            run = store.new_run(
                utcnow() - timedelta(days=90),
                utcnow(),
                args.output or directory / "exports",
            )
            candidates, proposed, logos = {}, [], {}
            for row in payload["suggestions"]:
                record = row["candidate"]
                result, blob = researcher.investigate(
                    row["suggestion"], row.get("website", "")
                )
                if datetime.fromisoformat(record["fetched_at"]) <= utcnow() - timedelta(
                    days=30
                ):
                    raise ValueError(
                        "보완 대상 영상 원문이 만료되었습니다. research로 갱신해 주세요."
                    )
                candidates[record["video_id"]] = record
                proposed.append(result)
                if blob:
                    logos[result["logo"]["file"]] = blob
            run["errors"] = [
                {"stage": "company", "reason": reason}
                for reason in sorted(
                    {reason for row in proposed for reason in row.get("failures", [])}
                )
            ]
            run["complete"] = not run["errors"]
            store.save_run(run)
            path = export_bundle(store, run, list(candidates.values()), proposed, logos)
        else:
            if not settings.youtube_api_key:
                raise ValueError("YOUTUBE_API_KEY를 설정해 주세요.")
            if args.resume:
                run = store.get_run(args.resume)
            else:
                until = utcnow()
                completed = [
                    json.loads(row[0])
                    for row in store.connection.execute("SELECT payload FROM runs")
                    if json.loads(row[0]).get("completed_at")
                ]
                since = until - timedelta(days=args.lookback_days)
                if completed:
                    since = max(
                        since,
                        max(datetime.fromisoformat(row["until"]) for row in completed)
                        - timedelta(days=7),
                    )
                run = store.new_run(since, until, args.output or directory / "exports")
                terms = json.loads(
                    (Path(__file__).parent / "research_terms.json").read_text()
                )
                start_jobs(store, run, terms)
                channels_file = Path(args.channels_file)
                if not channels_file.is_absolute():
                    channels_file = Path(__file__).parent / channels_file
                if channels_file.exists():
                    from main import load_channel_ids

                    for channel in load_channel_ids(channels_file):
                        run["channels"].append(channel)
                        store.save_job(
                            run["id"],
                            {
                                "key": "channel:" + channel,
                                "stage": "channel",
                                "channel_id": channel,
                                "done": False,
                            },
                        )
                # 한 번 발견한 채널은 이후 증분 수집에도 유지한다.
                for row in store.connection.execute("SELECT payload FROM runs"):
                    for channel in json.loads(row[0]).get("channels", []):
                        if channel not in run["channels"]:
                            run["channels"].append(channel)
                            store.save_job(
                                run["id"],
                                {
                                    "key": "channel:" + channel,
                                    "stage": "channel",
                                    "channel_id": channel,
                                    "done": False,
                                },
                            )
                store.save_run(run)
            path = perform(
                store,
                run,
                build_client(settings.youtube_api_key),
                researcher,
                args.search_call_budget,
                extraction,
            )
        print(
            json.dumps(
                {
                    "run_id": run["id"],
                    "complete": run["complete"],
                    "outputs": [str(item) for item in path],
                    "errors": run["errors"],
                },
                ensure_ascii=False,
            )
        )
