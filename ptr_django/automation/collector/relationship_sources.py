"""보류 사례만 보완한다. 링크는 식별용이며 제작자 댓글만 관계 근거가 된다."""

import re
import time
from html import unescape
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from automation.collector.research import APIError, execute
from automation.collector.research_http import FetchError, PublicHTTP
from automation.collector.research_store import stamp


def supplement(record, client, http=None):
    owned = http is None
    http = http or PublicHTTP()
    try:
        return _supplement(record, client, http)
    finally:
        if owned:
            http.client.close()


def _supplement(record, client, http):
    sources, errors = [], []
    # 제작자 댓글은 작성 채널 ID로 확인한다. 고정 댓글 여부를 추정하지 않는다.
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
            snippet = item.get("snippet", {}).get("topLevelComment", {}).get("snippet", {})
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
                    "comment_id": item.get("snippet", {}).get("topLevelComment", {}).get("id", ""),
                    "checked_at": stamp(),
                }
            )
            if len(sources) == 2:
                break
    except APIError as exc:
        if exc.reason in {"budget_exhausted", "quotaExceeded", "dailyLimitExceeded"}:
            raise
        errors.append("comments_unavailable")
    # 2リンクまで、robotsと公開DNSの既存安全な取得経路を利用する。
    http.deadline = time.monotonic() + 30
    links = []
    for url in re.findall(r"https?://[^\s<>]+", record.get("description", "")):
        url = url.rstrip(").,。")
        host = (urlsplit(url).hostname or "").lower()
        if host.endswith(
            ("youtube.com", "youtu.be", "instagram.com", "facebook.com", "google.com", "forms.gle")
        ):
            continue
        if url not in links:
            links.append(url)
    for url in links[:2]:
        try:
            final, body = http.html(url)
            soup = BeautifulSoup(body, "html.parser")
            for node in soup(["script", "style", "noscript"]):
                node.decompose()
            text = soup.get_text(" ", strip=True)[:2000]
            if text:
                sources.append(
                    {"kind": "linked_page", "url": final, "text": text, "checked_at": stamp()}
                )
        except (FetchError, ValueError):
            errors.append("link_unavailable")
    return sources[:4], errors
