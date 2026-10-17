"""제작자 댓글 전문을 페이지 끝까지 확보한다. 고정 여부는 API에 없다."""

from datetime import datetime, timedelta
from html import unescape

from automation.automatic_contract import MAX_CREATOR_TEXT
from automation.collector.research import APIError, execute
from automation.collector.research_store import stamp
from automation.youtube_advertiser_contract import PAID_DISCLOSURE, URL_PATTERN


def creator_comments(record, client, cache=None, max_requests=None):
    key = "creator-comment-scan:v1:" + record["video_id"]
    state = (cache.get(key) if cache else None) or {
        "sources": [],
        "seen_ids": [],
        "thread_token": None,
        "thread_seen": [],
        "reply_queue": [],
        "reply_token": None,
        "reply_seen": [],
        "threads_done": False,
    }
    sources, errors, seen_ids = state["sources"], [], set(state["seen_ids"])
    fetched = False

    class ScanPending(Exception):
        pass

    class ScanLimited(Exception):
        pass

    def save():
        if cache:
            state["seen_ids"] = list(seen_ids)
            dates = [datetime.fromisoformat(record["fetched_at"])]
            dates.extend(datetime.fromisoformat(s["checked_at"]) for s in sources)
            cache.set(key, state, expires=min(dates) + timedelta(days=30))

    def fetch(request):
        nonlocal fetched
        if max_requests is not None and state.get("requests", 0) >= max_requests:
            raise ScanLimited()
        # 한 단계 뒤 coordinator로 돌아가 uploads·검색·결과 회수가 진행된다.
        # 다음 페이지는 영속 커서에서 이어 읽으며 전체 페이지 수 상한은 없다.
        if cache and fetched:
            raise ScanPending()
        if max_requests is not None:
            original = request

            class BoundedRequest:
                automatic_budget = getattr(original, "automatic_budget", None)
                resource_name = getattr(original, "resource_name", None)

                def execute(self):
                    if state.get("requests", 0) >= max_requests:
                        raise ScanLimited()
                    # HTTP 재시도도 실제 전송마다 영상별 예산에 포함한다.
                    state["requests"] = state.get("requests", 0) + 1
                    save()
                    try:
                        return original.execute()
                    except APIError:
                        # LimitedClient의 사전 예산/circuit 거절은 전송이 아니다.
                        state["requests"] -= 1
                        save()
                        raise

            request = BoundedRequest()
        value = execute(request)
        fetched = True
        return value

    def collect(comment):
        snippet = comment.get("snippet", {})
        if (
            not record.get("channel_id")
            or snippet.get("authorChannelId", {}).get("value") != record["channel_id"]
        ):
            return
        text = snippet.get("textOriginal") or snippet.get("textDisplay", "")
        if not isinstance(text, str) or not text.strip():
            return
        comment_id = comment.get("id", "")
        if comment_id in seen_ids:
            return
        seen_ids.add(comment_id)
        text = unescape(text)
        if len(text) > MAX_CREATOR_TEXT:
            errors.append("creator_comment_too_large")
            return
        sources.append(
            {
                "kind": "creator_comment",
                "text": text,
                "author_channel_id": record["channel_id"],
                "video_id": record["video_id"],
                "comment_id": comment_id,
                "text_offset": 0,
                "checked_at": stamp(),
            }
        )

    try:
        while not state["threads_done"] or state["reply_queue"]:
            if state["reply_queue"]:
                args = dict(
                    part="snippet",
                    parentId=state["reply_queue"][0],
                    maxResults=100,
                    textFormat="plainText",
                )
                if state["reply_token"]:
                    args["pageToken"] = state["reply_token"]
                response = fetch(client.comments().list(**args))
                for reply in response.get("items", []):
                    collect(reply)
                token = response.get("nextPageToken")
                if token and token not in state["reply_seen"]:
                    state["reply_token"] = token
                    state["reply_seen"].append(token)
                else:
                    state["reply_queue"].pop(0)
                    state["reply_token"], state["reply_seen"] = None, []
            else:
                params = dict(
                    part="snippet,replies",
                    videoId=record["video_id"],
                    maxResults=100,
                    order="relevance",
                    textFormat="plainText",
                )
                if state["thread_token"]:
                    params["pageToken"] = state["thread_token"]
                response = fetch(client.commentThreads().list(**params))
                for item in response.get("items", []):
                    top = item.get("snippet", {}).get("topLevelComment", {})
                    collect(top)
                    replies = item.get("replies", {}).get("comments", [])
                    for reply in replies:
                        collect(reply)
                    if item.get("snippet", {}).get("totalReplyCount", 0) > len(replies) and top.get(
                        "id"
                    ):
                        state["reply_queue"].append(top["id"])
                token = response.get("nextPageToken")
                if token and token not in state["thread_seen"]:
                    state["thread_token"] = token
                    state["thread_seen"].append(token)
                else:
                    state["threads_done"] = True
            save()
    except ScanPending:
        errors.append("source_scan_pending")
    except ScanLimited:
        errors.append("source_scan_limited")
        save()
    except APIError as exc:
        if exc.reason in {
            "keyInvalid",
            "accessNotConfigured",
            "authError",
            "insufficientPermissions",
        }:
            raise
        # 댓글 접근 거부는 해당 영상의 원문 재시도로 남긴다.
        # API 키/인증 오류와 달리 전체 수집·분석 작업을 종료하지 않는다.
        errors.append(exc.reason)
        save()
    # 댓글 수로 일찍 중단하지 않는다. 뒤쪽 광고 고지/안내도 전문을 보존한다.
    sources.sort(
        key=lambda source: (
            not bool(PAID_DISCLOSURE.search(source["text"])),
            not bool(URL_PATTERN.search(source["text"])),
        )
    )
    if cache and not errors:
        cache.set(key, {}, days=0)
    return sources, sorted(set(errors))
