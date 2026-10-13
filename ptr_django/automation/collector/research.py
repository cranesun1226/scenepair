"""YouTube API 요청과 영상 원문 정규화. 서비스 DB에는 연결하지 않는다."""

from __future__ import annotations

import json
import os
import socket
import ssl
import time
from pathlib import Path

from automation.collector.research_store import Store, stamp


class APIError(Exception):
    def __init__(self, reason, *, resource=None, http_status=None, category=None):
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
            "commentsDisabled",
            "videoNotFound",
            "playlistNotFound",
            "circuit_open",
        }
        self.reason = reason if reason in allowed else "api_error"
        self.diagnostics = {
            "reason": self.reason,
            "resource": resource
            if resource
            in {"search", "videos", "channels", "playlistItems", "commentThreads", "comments"}
            else None,
            "http_status": http_status if type(http_status) is int else None,
            "category": category
            if category
            in {"timeout", "TLS", "DNS", "connection", "HTTP5xx", "HTTP429", "repeated_page_token"}
            else None,
        }
        super().__init__(self.reason)


def execute(request, budget=None):
    from googleapiclient.errors import HttpError
    from httplib2 import HttpLib2Error

    limiter = getattr(request, "automatic_budget", None)
    resource = getattr(request, "resource_name", None)

    def failure(reason, status=None, category=None):
        error = APIError(reason, resource=resource, http_status=status, category=category)
        if limiter is not None:
            limiter.failed(resource, error.reason, error.diagnostics)
        return error

    for attempt in range(3):
        if budget is not None:
            if budget[0] <= 0:
                raise APIError("budget_exhausted")
            budget[0] -= 1
        try:
            result = request.execute()
            if limiter is not None:
                limiter.succeeded(resource)
            return result
        except HttpError as exc:
            try:
                error_body = json.loads(exc.content).get("error", {})
                reason = error_body.get("errors", [{}])[0].get("reason", "api_error")
            except (ValueError, AttributeError, IndexError):
                reason = "api_error"
                error_body = {}
            # Google의 429 일일 할당량 응답은 legacy errors[].reason이 없기도 한다.
            quota_text = json.dumps(error_body).lower()
            if exc.resp.status in {403, 429} and (
                "queries per day" in quota_text
                or "queriesperday" in quota_text
                or "daily limit" in quota_text
                or "dailylimitexceeded" in quota_text
            ):
                raise failure("dailyLimitExceeded", exc.resp.status) from None
            if exc.resp.status == 401:
                reason = "authError"
            if exc.resp.status != 429 and exc.resp.status < 500:
                raise failure(reason, exc.resp.status) from None
            if attempt == 2:
                raise failure(
                    "temporary_api_error",
                    exc.resp.status,
                    "HTTP5xx" if exc.resp.status >= 500 else "HTTP429",
                ) from None
            try:
                delay = min(30, max(0, float(exc.resp.get("retry-after", 2**attempt))))
            except ValueError:
                delay = 2**attempt
            time.sleep(delay)
        except (OSError, TimeoutError, HttpLib2Error) as exc:
            if attempt == 2:
                category = (
                    "timeout"
                    if isinstance(exc, TimeoutError)
                    else "TLS"
                    if isinstance(exc, ssl.SSLError)
                    else "DNS"
                    if isinstance(exc, socket.gaierror)
                    else "connection"
                )
                raise failure("network_error", category=category) from None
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
