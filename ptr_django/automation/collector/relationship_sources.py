"""공식 API의 제작자 댓글만 최대 3페이지·답글 2페이지에서 확보한다."""

from html import unescape

from automation.collector.research import APIError, execute
from automation.collector.research_store import stamp
from automation.youtube_advertiser_contract import PAID_DISCLOSURE, URL_PATTERN


def creator_comments(record, client):
    sources, errors, seen_ids = [], [], set()
    extra_windows = []

    def collect(comment):
        snippet = comment.get("snippet", {})
        if (
            not record.get("channel_id")
            or snippet.get("authorChannelId", {}).get("value") != record["channel_id"]
        ):
            return
        text = snippet.get("textDisplay", snippet.get("textOriginal", ""))
        if not isinstance(text, str) or not text.strip():
            return
        comment_id = comment.get("id", "")
        if comment_id in seen_ids:
            return
        seen_ids.add(comment_id)
        text = unescape(text)
        windows = [(offset, text[offset : offset + 2000]) for offset in range(0, len(text), 1800)]
        # 실제 연속 원문만 보존한다. 뒤쪽 고지·링크를 앞부분보다 우선한다.
        windows.sort(
            key=lambda pair: (
                not bool(PAID_DISCLOSURE.search(pair[1])),
                not bool(URL_PATTERN.search(pair[1])),
                pair[0],
            )
        )
        for index, (offset, excerpt) in enumerate(windows):
            value = {
                "kind": "creator_comment",
                "text": excerpt,
                "author_channel_id": record["channel_id"],
                "video_id": record["video_id"],
                "comment_id": comment_id,
                "text_offset": offset,
                "checked_at": stamp(),
            }
            (sources if index == 0 else extra_windows).append(value)

    token, seen_tokens, reply_pages = None, set(), 0
    try:
        for _ in range(3):
            params = dict(
                part="snippet,replies",
                videoId=record["video_id"],
                maxResults=50,
                order="relevance",
                textFormat="plainText",
            )
            if token:
                params["pageToken"] = token
            response = execute(client.commentThreads().list(**params))
            for item in response.get("items", []):
                top = item.get("snippet", {}).get("topLevelComment", {})
                collect(top)
                replies = item.get("replies", {}).get("comments", [])
                for reply in replies:
                    collect(reply)
                # 반환된 inline 답글 외의 제작자 답글도 전체 호출 상한 안에서 찾는다.
                if (
                    len(sources) < 4
                    and item.get("snippet", {}).get("totalReplyCount", 0) > len(replies)
                    and top.get("id")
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
                        if not reply_token or reply_token in reply_seen or len(sources) >= 4:
                            break
                        reply_seen.add(reply_token)
                if len(sources) >= 4:
                    break
            token = response.get("nextPageToken")
            if len(sources) >= 4 or not token or token in seen_tokens:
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
    return (sources + extra_windows)[:4], errors
