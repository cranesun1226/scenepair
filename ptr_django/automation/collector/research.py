"""검색·업로드 재생목록·기업 조사 → 검수 ZIP. 시트와 서비스 DB에는 연결하지 않는다."""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timedelta
from pathlib import Path

from automation.collector.company_research import CompanyResearch
from automation.collector.research_bundle import export_bundle
from automation.collector.research_store import Store, stamp, utcnow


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
        "default_audio_language": snippet.get("defaultAudioLanguage", ""),
        "default_language": snippet.get("defaultLanguage", ""),
        "published_on": snippet.get("publishedAt", "")[:10],
        "published_at": snippet.get("publishedAt", ""),
        "paid_promotion": paid if isinstance(paid, bool) else None,
        "fetched_at": stamp(),
        "discovery": discovery,
        "available": True,
        "views": int((item.get("statistics") or {}).get("viewCount", 0)),
    }


def details(client, ids, discovery):
    response = execute(
        client.videos().list(
            part="snippet,contentDetails,paidProductPlacementDetails,statistics", id=",".join(ids)
        )
    )
    records = [
        video_record(item, discovery) for item in response.get("items", []) if item.get("id") in ids
    ]
    # Brand Partner Access는 일부 영상에서만 제공된다. 이 보조 호출의 실패는 무시한다.
    try:
        partners = execute(client.videos().list(part="brandPartner", id=",".join(ids)))
        lookup = {item["id"]: item.get("brandPartner") for item in partners.get("items", [])}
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
    """이전에 발급된 수동 수집 작업의 키워드 검색 구간. 새 작업은 만들지 않으며 다음 정리 릴리스에서 삭제한다."""
    until = datetime.fromisoformat(run["until"])
    since = datetime.fromisoformat(run["since"])
    index = 0
    while until > since:
        beginning = max(since, until - timedelta(days=30))
        for mode in ["유료광고", "paid sponsorship"]:
            for term in terms:
                store.save_job(
                    run["id"],
                    {
                        "key": f"search:{index}",
                        "stage": "search",
                        "query": term + " " + mode,
                        "paid": False,
                        "since": beginning.isoformat(),
                        "until": until.isoformat(),
                        "done": False,
                    },
                )
                index += 1
        until = beginning


def main(args, settings):
    directory = Path(os.getenv("RESEARCH_DATA_DIR") or Path(__file__).parent / "research-data")
    store = Store(directory)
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
                result, blob = researcher.investigate(row["suggestion"], row.get("website", ""))
                if datetime.fromisoformat(record["fetched_at"]) <= utcnow() - timedelta(days=30):
                    raise ValueError(
                        "보완 대상 영상 원문이 만료되었습니다. 영상 원문을 다시 수집한 뒤 보완해 주세요."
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
