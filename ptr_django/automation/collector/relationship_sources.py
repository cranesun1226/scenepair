"""YouTube API로 작성 채널을 확인한 제작자 댓글만 수집한다. 링크를 열지 않는다."""

from html import unescape

from automation.collector.research import APIError, execute
from automation.collector.research_store import stamp


def creator_comments(record, client):
    sources, errors = [], []
    try:
        response = execute(
            client.commentThreads().list(
                part="snippet",
                videoId=record["video_id"],
                maxResults=50,
                order="relevance",
                textFormat="plainText",
            )
        )
        for item in response.get("items", []):
            comment = item.get("snippet", {}).get("topLevelComment", {})
            snippet = comment.get("snippet", {})
            if (
                not record.get("channel_id")
                or snippet.get("authorChannelId", {}).get("value") != record["channel_id"]
            ):
                continue
            text = snippet.get("textDisplay", "")
            if not isinstance(text, str) or not text.strip():
                continue
            sources.append(
                {
                    "kind": "creator_comment",
                    "text": unescape(text)[:2000],
                    "author_channel_id": record["channel_id"],
                    "video_id": record["video_id"],
                    "comment_id": comment.get("id", ""),
                    "checked_at": stamp(),
                }
            )
            if len(sources) == 4:
                break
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
    return sources, errors
