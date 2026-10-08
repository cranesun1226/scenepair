"""공개 영상 DOM의 고정 배지·제작자 댓글 링크. 프로필/쿠키/동영상은 사용하지 않는다."""

import ipaddress
import json
import os
import re
import signal
import subprocess
import sys
import time
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import parse_qs, urlsplit, urlunsplit

import httpx

from automation.collector.research_http import FetchError, resolve_addresses
from automation.collector.research_store import stamp

COMMENTS = "ytd-comment-thread-renderer"
# DOM 버전마다 배지 컨테이너가 다르다. 본문의 '고정' 문구는 검사하지 않는다.
PIN = "ytd-pinned-comment-badge-renderer, yt-pinned-comment-badge-view-model, #pinned-comment-badge"
CONTENT = "#content-text"
AUTHOR = "#author-text"
ALLOWED_HOSTS = {"www.youtube.com", "s.ytimg.com", "i.ytimg.com"}
ALLOWED_POST = {"/youtubei/v1/next"}
PUBLIC_COOKIES = {"YSC", "VISITOR_INFO1_LIVE", "VISITOR_PRIVACY_METADATA"}
DIAGNOSTICS = {
    "requests",
    "intercepted_requests",
    "blocked_requests",
    "blocked_scripts",
    "transport_errors",
    "http_400",
    "http_401",
    "http_errors",
    "http_403",
    "http_429",
    "post_requests",
    "comments_container",
    "comment_threads",
    "transferred_bytes",
    "network_timeouts",
    "transfer_limit_hits",
    "deadline_hits",
}


def unavailable(reason, diagnostics=None):
    error = FetchError(reason)
    error.diagnostics = {
        key: value
        for key, value in (diagnostics or {}).items()
        if key in DIAGNOSTICS and type(value) is int
    }
    return error


def destination(href):
    """YouTube의 외부 링크 래퍼만 풀고 실제 목적지를 보존한다."""
    try:
        if href.startswith("/"):
            href = "https://www.youtube.com" + href
        parsed = urlsplit(href)
        if parsed.hostname == "www.youtube.com" and parsed.path == "/redirect":
            href = parse_qs(parsed.query).get("q", [""])[0]
            parsed = urlsplit(href)
        if (
            parsed.scheme not in {"https", "http"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or "\\" in href
            or any(ord(char) < 32 for char in href)
        ):
            return None
        return href
    except ValueError:
        return None


def public_cookies(value):
    cookies = SimpleCookie()
    try:
        cookies.load(value)
    except Exception:
        return {}
    return {key: morsel.value for key, morsel in cookies.items() if key in PUBLIC_COOKIES}


def creator_sources(record, snapshot, api_sources):
    """채널 ID 또는 API 댓글 ID+작성 채널로 확인한다. 표시 이름으로 추정하지 않는다."""
    if snapshot.get("video_id") != record.get("video_id"):
        raise FetchError("browser_video_mismatch")
    result = []
    for comment in snapshot.get("comments", [])[:20]:
        matched = next(
            (
                source
                for source in api_sources
                if source.get("comment_id")
                and source["comment_id"] == comment.get("comment_id")
                and source.get("author_channel_id") == record.get("channel_id")
            ),
            None,
        )
        author_id = comment.get("author_channel_id")
        text = comment.get("text", "")
        if not isinstance(text, str) or not text.strip() or not record.get("channel_id"):
            continue
        if author_id:
            if author_id != record["channel_id"]:
                continue
        elif matched is None or "".join(text.split()) != "".join(matched.get("text", "").split()):
            continue
        result.append(
            {
                "kind": "creator_comment",
                "text": text[:2000],
                "video_id": record["video_id"],
                "author_channel_id": record["channel_id"],
                "comment_id": comment.get("comment_id", ""),
                "checked_at": snapshot["checked_at"],
                "provider": "youtube_browser",
                "pinned_status": "CONFIRMED" if comment.get("pin_badge") else "UNKNOWN",
                "pin_badge_text": comment.get("pin_badge_text", "")[:120],
            }
        )
    return sorted(result, key=lambda source: source["pinned_status"] != "CONFIRMED")[:2]


def capture(record, seconds=45):
    """별도 프로세스에 영상 ID만 전달한다. 예외·출력에 공급자 URL을 남기지 않는다."""
    video_id = record.get("video_id", "")
    if not isinstance(video_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
        raise FetchError("browser_invalid_video")
    seconds = min(60, max(1, seconds))
    env = {
        key: os.environ[key]
        for key in ("PATH", "HOME", "PLAYWRIGHT_BROWSERS_PATH")
        if key in os.environ
    }
    env.update(PYTHONPATH=str(Path(__file__).resolve().parents[2]), PYTHONDONTWRITEBYTECODE="1")
    process = subprocess.Popen(
        [sys.executable, "-m", "automation.collector.browser_capture"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env=env,
        start_new_session=True,
    )
    try:
        output, _ = process.communicate(
            json.dumps(
                {
                    "mode": "youtube_comments",
                    "video_id": video_id,
                    "seconds": seconds,
                    "parent_pid": os.getpid(),
                }
            ).encode(),
            timeout=seconds,
        )
    except subprocess.TimeoutExpired:
        raise FetchError("browser_time_limit") from None
    finally:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait(timeout=5)
    try:
        if process.returncode or len(output) > 256000:
            raise ValueError
        result = json.loads(output)
        if result.get("error"):
            reason = result["error"]
            raise unavailable(
                reason if reason.startswith("browser_") else "browser_failed",
                result.get("diagnostics", {}),
            )
        if result.get("video_id") != video_id:
            raise ValueError
        return result
    except (ValueError, TypeError, KeyError):
        raise FetchError("browser_failed") from None


def read_page(page, video_id):
    """현재 보이는 최상위 댓글 최대 20개만 읽는다. 답글·무한 스크롤은 읽지 않는다."""
    page.locator("#comments").scroll_into_view_if_needed(timeout=5000)
    page.locator(COMMENTS).first.wait_for(state="visible", timeout=10000)
    comments = []
    for node in page.locator(COMMENTS).all()[:20]:
        if not node.is_visible():
            continue
        content = node.locator(CONTENT).first
        if not content.count() or not content.is_visible():
            continue
        # 해시태그·타임스탬프의 표시 문구와 이미지 이모지는 원문으로 보존한다.
        tokens = content.evaluate(
            """el => {
                const tokens = [];
                const visit = node => {
                    if (node.nodeType === Node.TEXT_NODE) tokens.push({text: node.textContent});
                    else if (node.nodeName === 'A') tokens.push({text: node.textContent, href: node.href});
                    else if (node.nodeName === 'IMG') tokens.push({text: node.getAttribute('alt') || ''});
                    else if (node.nodeName === 'BR') tokens.push({text: String.fromCharCode(10)});
                    else node.childNodes.forEach(visit);
                };
                el.childNodes.forEach(visit);
                return tokens;
            }"""
        )
        chunks = []
        for token in tokens:
            label = token["text"]
            if "href" not in token:
                chunks.append(label)
                continue
            target = destination(token["href"])
            host = (urlsplit(target).hostname or "").lower() if target else ""
            internal = host == "youtu.be" or host == "youtube.com" or host.endswith(".youtube.com")
            chunks.append(label if internal else target or "[링크 생략]")
        text = "".join(chunks)
        badge = node.locator(PIN).first
        pinned = bool(badge.count() and badge.is_visible())
        author = node.locator(AUTHOR).first
        href = author.get_attribute("href") if author.count() else ""
        author_id = re.fullmatch(
            r"(?:https://www.youtube.com)?/channel/(UC[A-Za-z0-9_-]{22})", href or ""
        )
        comment_id = ""
        for anchor in node.locator(
            '#published-time-text a[href*="lc="], a#published-time-text[href*="lc="]'
        ).all()[:1]:
            comment_id = parse_qs(urlsplit(anchor.get_attribute("href") or "").query).get(
                "lc", [""]
            )[0]
            if comment_id:
                break
        comments.append(
            {
                "text": text[:2000],
                "comment_id": comment_id,
                "author_channel_id": author_id[1] if author_id else "",
                "pin_badge": pinned,
                "pin_badge_text": badge.inner_text()[:120] if pinned else "",
            }
        )
    return {
        "video_id": video_id,
        "checked_at": stamp(),
        "comments": comments,
        "comments_scanned": len(comments),
        "scan_limit": 20,
    }


def permitted_request(url, method):
    """Only public read requests reach the network."""
    try:
        parts = urlsplit(url)
        if (
            parts.scheme != "https"
            or parts.hostname not in ALLOWED_HOSTS
            or parts.port not in {None, 443}
            or parts.username
            or parts.password
            or "\\" in url
            or any(ord(char) < 32 for char in url)
        ):
            return False
        if method == "POST":
            return parts.hostname == "www.youtube.com" and parts.path in ALLOWED_POST
        if method != "GET":
            return False
        return parts.path in {"/watch", "/robots.txt"} or parts.path.startswith(("/s/", "/yts/"))
    except ValueError:
        return False


def render(video_id, deadline):
    from playwright.sync_api import Error as BrowserError
    from playwright.sync_api import TimeoutError as BrowserTimeout
    from playwright.sync_api import sync_playwright

    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
        raise FetchError("browser_invalid_video")
    requests, transferred = 0, 0
    diagnostics = {key: 0 for key in DIAGNOSTICS}
    with httpx.Client(trust_env=False, follow_redirects=False) as client:
        with sync_playwright() as playwright:
            try:
                browser = playwright.chromium.launch(headless=True, args=["--disable-quic"])
            except BrowserError:
                raise FetchError("browser_start_failed") from None
            context = browser.new_context(locale="ko-KR", service_workers="block")

            def route_request(route):
                nonlocal requests, transferred
                request = route.request
                diagnostics["intercepted_requests"] += 1
                if (
                    requests >= 100
                    or transferred >= 32 * 1024 * 1024
                    or time.monotonic() >= deadline
                    or not permitted_request(request.url, request.method)
                    or request.resource_type in {"media", "image", "font"}
                ):
                    diagnostics["blocked_requests"] += 1
                    diagnostics["blocked_scripts"] += request.resource_type == "script"
                    route.abort()
                    return
                try:
                    requests += 1
                    diagnostics["requests"] = requests
                    diagnostics["post_requests"] += request.method == "POST"
                    parts = urlsplit(request.url)
                    addresses = resolve_addresses(parts.hostname, 443, timeout=3)
                    if not addresses or any(
                        not ipaddress.ip_address(ip).is_global for ip in addresses
                    ):
                        raise FetchError("browser_unsafe_address")
                    address = min(addresses)
                    authority = f"[{address}]" if ":" in address else address
                    pinned = urlunsplit(("https", authority, parts.path, parts.query, ""))
                    headers = {
                        "Host": parts.hostname,
                        "User-Agent": request.headers.get("user-agent", "PorturunResearch/1.0"),
                    }
                    # Account cookies and Authorization are never forwarded.
                    for key in (
                        "content-type",
                        "content-encoding",
                        "x-youtube-client-name",
                        "x-youtube-client-version",
                        "x-goog-visitor-id",
                        "accept-language",
                    ):
                        if key in request.headers:
                            headers[key] = request.headers[key]
                    if parts.hostname == "www.youtube.com":
                        values = public_cookies(request.all_headers().get("cookie", ""))
                        if values:
                            cookies = SimpleCookie(values)
                            headers["Cookie"] = "; ".join(
                                morsel.OutputString() for morsel in cookies.values()
                            )
                    if request.method == "POST":
                        headers["Origin"] = "https://www.youtube.com"
                        headers["Referer"] = "https://www.youtube.com/watch?v=" + video_id
                    body = request.post_data_buffer
                    if body and len(body) > 128000:
                        raise FetchError("browser_request_too_large")
                    client.cookies.clear()
                    with client.stream(
                        request.method,
                        pinned,
                        content=body,
                        headers=headers,
                        extensions={"sni_hostname": parts.hostname},
                        timeout=max(0.1, min(15, deadline - time.monotonic())),
                    ) as response:
                        data = bytearray()
                        for chunk in response.iter_bytes():
                            data.extend(chunk)
                            transferred += len(chunk)
                            diagnostics["transferred_bytes"] = transferred
                            if transferred > 32 * 1024 * 1024:
                                diagnostics["transfer_limit_hits"] += 1
                                raise FetchError("browser_time_limit")
                            if time.monotonic() >= deadline:
                                diagnostics["deadline_hits"] += 1
                                raise FetchError("browser_time_limit")
                        if response.status_code >= 400:
                            diagnostics["http_errors"] += 1
                        if response.status_code in {400, 401, 403, 429}:
                            diagnostics["http_" + str(response.status_code)] += 1
                        if response.status_code == 400:
                            raise FetchError("browser_request_rejected")
                        if response.status_code in {401, 403, 429}:
                            raise FetchError("browser_access_blocked")
                        if parts.hostname == "www.youtube.com":
                            cookies = []
                            for value in response.headers.get_list("set-cookie"):
                                cookies.extend(
                                    {
                                        "name": key,
                                        "value": item,
                                        "url": "https://www.youtube.com",
                                        "secure": True,
                                    }
                                    for key, item in public_cookies(value).items()
                                )
                            if cookies:
                                context.add_cookies(cookies)
                        route.fulfill(
                            status=response.status_code,
                            body=bytes(data),
                            headers={
                                key: value
                                for key, value in response.headers.items()
                                if key.lower()
                                not in {
                                    "set-cookie",
                                    "content-encoding",
                                    "content-length",
                                    "location",
                                }
                            },
                        )
                except (FetchError, httpx.HTTPError, ValueError) as exc:
                    diagnostics["network_timeouts"] += isinstance(exc, httpx.TimeoutException)
                    diagnostics["transport_errors"] += 1
                    route.abort()

            context.route("**/*", route_request)
            context.route_web_socket("**/*", lambda websocket: websocket.close())
            page = context.new_page()
            page.set_default_timeout(5000)
            try:
                response = page.goto(
                    "https://www.youtube.com/watch?v=" + video_id,
                    wait_until="domcontentloaded",
                    timeout=15000,
                )
                if (
                    not response
                    or response.status != 200
                    or page.url != "https://www.youtube.com/watch?v=" + video_id
                ):
                    raise FetchError("browser_access_blocked")
                if page.locator('iframe[src*="recaptcha"], input[type="password"]').count():
                    raise FetchError("browser_access_blocked")
                try:
                    result = read_page(page, video_id)
                    diagnostics["comments_container"] = page.locator("#comments").count()
                    diagnostics["comment_threads"] = page.locator(COMMENTS).count()
                    result["diagnostics"] = diagnostics
                    return result
                except BrowserTimeout:
                    diagnostics["comments_container"] = page.locator("#comments").count()
                    diagnostics["comment_threads"] = page.locator(COMMENTS).count()
                    reason = (
                        "browser_access_blocked"
                        if diagnostics["http_401"]
                        or diagnostics["http_403"]
                        or diagnostics["http_429"]
                        else "browser_request_rejected"
                        if diagnostics["http_400"]
                        else "browser_comments_unavailable"
                    )
                    raise unavailable(reason, diagnostics) from None
            finally:
                browser.close()
