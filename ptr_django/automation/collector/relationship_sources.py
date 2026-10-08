"""보류 사례만 보완한다. 링크는 식별용이며 제작자 댓글만 관계 근거가 된다."""

import os
import re
import time
from html import unescape
from urllib.parse import urlsplit, urlunsplit

from bs4 import BeautifulSoup

from automation.collector.research import APIError, execute
from automation.collector.research_http import FetchError, PublicHTTP
from automation.collector.research_store import stamp
from automation.video_evidence import CONTACT, SIGNAL


def supplement(record, client, http=None, browser=None):
    owned = http is None
    http = http or PublicHTTP()
    try:
        return _supplement(record, client, http, browser)
    finally:
        if owned:
            http.client.close()


def _supplement(record, client, http, browser=None):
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
    except APIError as exc:
        if exc.reason in {"budget_exhausted", "quotaExceeded", "dailyLimitExceeded"}:
            raise
        errors.append("comments_unavailable")
    # 2リンクまで、robotsと公開DNSの既存安全な取得経路を利用する。
    if browser is not None or os.getenv("RESEARCH_BROWSER", "false").lower() == "true":
        from automation.collector.youtube_browser import capture, creator_sources

        try:
            snapshot = (browser or capture)(record)
            current = creator_sources(record, snapshot, sources)
            ids = {source["comment_id"] for source in current if source.get("comment_id")}
            sources = current + [
                source for source in sources if source.get("comment_id") not in ids
            ]
            record["browser_diagnostics"] = {
                "status": "COMPLETE",
                "network": snapshot.get("diagnostics", {}),
                "comments_scanned": snapshot.get("comments_scanned", 0),
                "creator_comments": len(current),
                "pinned_creator_comments": sum(
                    source["pinned_status"] == "CONFIRMED" for source in current
                ),
            }
        except FetchError as exc:
            reason = str(exc)
            reason = (
                reason
                if reason
                in {
                    "browser_video_mismatch",
                    "browser_invalid_video",
                    "browser_time_limit",
                    "browser_access_blocked",
                    "browser_failed",
                    "browser_request_rejected",
                    "browser_start_failed",
                    "browser_comments_unavailable",
                }
                else "browser_failed"
            )
            errors.append(reason)
            record["browser_diagnostics"] = {
                "status": "UNAVAILABLE",
                "reason": reason,
                "network": getattr(exc, "diagnostics", {}),
            }
    sources = sources[:2]
    http.deadline = time.monotonic() + 30
    links = []
    texts = [("description", record.get("description", ""))]
    texts.extend((f"creator_comment:{i}", source["text"]) for i, source in enumerate(sources))
    excluded = {
        "youtube.com",
        "youtu.be",
        "instagram.com",
        "facebook.com",
        "google.com",
        "forms.gle",
    }
    for field, text in texts:
        for match in re.finditer(r"https?://[^\s<>]+", text):
            url = match[0].rstrip(").,。")
            host = (urlsplit(url).hostname or "").lower()
            if any(host == domain or host.endswith("." + domain) for domain in excluded):
                continue
            context = text[max(0, match.start() - 160) : min(len(text), match.end() + 160)]
            links.append(
                {
                    "url": url,
                    "origin_field": field,
                    "origin_excerpt": CONTACT.sub("[링크 생략]", context),
                    "priority": (
                        0
                        if field.startswith("creator_comment:")
                        and sources[int(field.split(":")[1])].get("pinned_status") == "CONFIRMED"
                        else 1,
                        0 if SIGNAL.search(context) else 1,
                        0 if field.startswith("creator_comment") else 1,
                    ),
                }
            )
    links.sort(key=lambda item: item["priority"])
    # 같은 URL이 설명에도 있으면 더 높은 우선순위의 고정댓글 문맥을 보존한다.
    unique, seen = [], set()
    for link in links:
        if link["url"] not in seen:
            seen.add(link["url"])
            unique.append(link)
    links = unique
    record["link_candidates"] = [
        {
            **{key: value for key, value in link.items() if key != "priority"},
            "resolution": "NOT_FETCHED",
            "purpose": "IDENTITY_LEAD_ONLY",
            "pinned_status": (
                sources[int(link["origin_field"].split(":")[1])].get("pinned_status", "UNKNOWN")
                if link["origin_field"].startswith("creator_comment:")
                else "UNKNOWN"
            ),
        }
        for link in links[:12]
    ]
    record["links_truncated"] = len(links) > 12
    for link in record["link_candidates"][:2]:
        url = link["url"]
        try:
            final, body = http.html(url)
            link.update(
                resolution="RESOLVED", destination=urlunsplit((*urlsplit(final)[:3], "", ""))
            )
            soup = BeautifulSoup(body, "html.parser")
            for node in soup(["script", "style", "noscript"]):
                node.decompose()
            text = soup.get_text(" ", strip=True)[:2000]
            if text:
                sources.append(
                    {
                        "kind": "linked_page",
                        "url": final,
                        "text": text,
                        "checked_at": stamp(),
                        "requested_url": url,
                        "origin_field": link["origin_field"],
                        "origin_excerpt": link["origin_excerpt"],
                        "destination": urlunsplit((*urlsplit(final)[:3], "", "")),
                        "purpose": "IDENTITY_LEAD_ONLY",
                        "pinned_status": link["pinned_status"],
                    }
                )
        except (FetchError, ValueError):
            link["resolution"] = "ACCESS_UNAVAILABLE"
            errors.append("link_unavailable")
    return sources[:4], errors


def nearby_link_context(text, url, brand):
    """URL과 브랜드가 실제로 가까이 있는 원문만 반환한다."""
    for match in re.finditer(r"https?://[^\s<>]+", text):
        if match[0].rstrip(").,。") != url:
            continue
        context = text[max(0, match.start() - 160) : min(len(text), match.end() + 160)]
        if brand.casefold() in context.casefold():
            return CONTACT.sub("[링크 생략]", context)
    return None


def company_link_leads(record, brand):
    """같은 영상의 링크 문맥만 회사 조사에 전달한다. 법인·공식 사이트 증명은 아니다."""
    from automation.automatic_contract import relation_source

    leads = []
    for index, source in enumerate(record.get("supplemental_sources", [])[:4]):
        if source.get("kind") != "linked_page":
            continue
        text = relation_source(record, f"linked_page:{index}")
        origin = source.get("origin_field", "")
        origin_text = relation_source(record, origin)
        if not text or not origin_text:
            continue
        context = nearby_link_context(origin_text, source.get("requested_url", ""), brand)
        if brand.casefold() not in text.casefold() and context is None:
            continue
        url = source.get("url", "")
        try:
            parts = urlsplit(url)
            if (
                parts.scheme not in {"http", "https"}
                or not parts.hostname
                or parts.username
                or parts.password
            ):
                continue
            destination = urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
        except ValueError:
            continue
        leads.append(
            {
                "destination": destination,
                "origin_field": origin,
                "origin_excerpt": CONTACT.sub("[링크 생략]", source.get("origin_excerpt", ""))[
                    :400
                ],
                "page_excerpt": CONTACT.sub("[링크 생략]", text)[:1000],
                "purpose": "IDENTITY_LEAD_ONLY",
                "official_company_verified": False,
            }
        )
    # 열지 못한 링크도 원문에 실제 존재하면 조사 단서로 보존한다.
    for candidate in record.get("link_candidates", [])[:12]:
        field = candidate.get("origin_field", "")
        original = relation_source(record, field)
        url = candidate.get("url", "")
        if not original or not isinstance(url, str):
            continue
        context = nearby_link_context(original, url, brand)
        if context is None:
            continue
        try:
            parts = urlsplit(url)
            if (
                parts.scheme not in {"http", "https"}
                or not parts.hostname
                or parts.username
                or parts.password
            ):
                continue
            destination = urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
        except ValueError:
            continue
        if not any(item["destination"] == destination for item in leads):
            leads.append(
                {
                    "destination": destination,
                    "origin_field": field,
                    "origin_excerpt": CONTACT.sub("[링크 생략]", context)[:400],
                    "resolution": candidate.get("resolution", "NOT_FETCHED"),
                    "purpose": "IDENTITY_LEAD_ONLY",
                    "official_company_verified": False,
                }
            )
    return leads[:4]
