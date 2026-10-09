"""YouTube API 요청과 영상 원문 정규화. 서비스 DB에는 연결하지 않는다."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from automation.collector.research_store import Store, stamp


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


def main(args, settings):
    """네트워크 없이 만료 원문을 정리한다."""
    if args.mode != "purge":
        raise ValueError("unsupported_mode")
    directory = Path(os.getenv("RESEARCH_DATA_DIR") or Path(__file__).parent / "research-data")
    with Store(directory) as store, store.locked():
        print(json.dumps({"stage": "purge", "complete": True}))
