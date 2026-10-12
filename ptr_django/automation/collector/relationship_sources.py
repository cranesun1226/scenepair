"""제작자 댓글 전문을 최대 3페이지·답글 2페이지에서 확보한다. 고정 여부는 API에 없다."""

from html import unescape

from automation.automatic_contract import MAX_CREATOR_SOURCES, MAX_CREATOR_TEXT
from automation.collector.research import APIError, execute
from automation.collector.research_store import stamp
from automation.youtube_advertiser_contract import PAID_DISCLOSURE, URL_PATTERN


def creator_comments(record, client):
    sources, errors, seen_ids = [], [], set()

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

    token, seen_tokens, reply_pages = None, set(), 0
    more_threads = False
    pages_read = 0
    try:
        for _ in range(3):
            params = dict(
                part="snippet,replies",
                videoId=record["video_id"],
                maxResults=100,
                order="relevance",
                textFormat="plainText",
            )
            if token:
                params["pageToken"] = token
            response = execute(client.commentThreads().list(**params))
            pages_read += 1
            for item in response.get("items", []):
                top = item.get("snippet", {}).get("topLevelComment", {})
                collect(top)
                replies = item.get("replies", {}).get("comments", [])
                for reply in replies:
                    collect(reply)
                # 반환된 inline 답글 외의 제작자 답글도 전체 호출 상한 안에서 찾는다.
                if item.get("snippet", {}).get("totalReplyCount", 0) > len(replies) and top.get(
                    "id"
                ):
                    reply_token, reply_seen = None, set()
                    while reply_pages < 2:
                        args = dict(
                            part="snippet",
                            parentId=top["id"],
                            maxResults=100,
                            textFormat="plainText",
                        )
                        if reply_token:
                            args["pageToken"] = reply_token
                        reply_response = execute(client.comments().list(**args))
                        reply_pages += 1
                        for reply in reply_response.get("items", []):
                            collect(reply)
                        reply_token = reply_response.get("nextPageToken")
                        if not reply_token or reply_token in reply_seen:
                            break
                        reply_seen.add(reply_token)
                    if reply_pages >= 2 and reply_token:
                        errors.append("creator_reply_page_limit")
            token = response.get("nextPageToken")
            more_threads = bool(token and token not in seen_tokens)
            if not token or token in seen_tokens:
                break
            seen_tokens.add(token)
    except APIError as exc:
        if exc.reason in {
            "keyInvalid",
            "accessNotConfigured",
            "authError",
            "insufficientPermissions",
            "forbidden",
        }:
            raise
        errors.append(exc.reason)
    # 댓글 수로 일찍 중단하지 않는다. 뒤쪽 광고 고지/안내도 전문을 보존한다.
    sources.sort(
        key=lambda source: (
            not bool(PAID_DISCLOSURE.search(source["text"])),
            not bool(URL_PATTERN.search(source["text"])),
        )
    )
    if len(sources) > MAX_CREATOR_SOURCES:
        errors.append("creator_comment_selection_limited")
    if more_threads and pages_read == 3:
        errors.append("creator_comment_page_limit")
    return sources[:MAX_CREATOR_SOURCES], sorted(set(errors))
