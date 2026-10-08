"""공개 주소만 DNS 고정 연결한다. 예외에는 요청 URL/헤더를 포함하지 않는다."""

from __future__ import annotations

import ipaddress
import json
import os
import signal
import socket
import subprocess
import sys
import time
from queue import Empty, Queue
from threading import BoundedSemaphore, Thread
from urllib.parse import urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

import httpx


class FetchError(Exception):
    pass


DNS_SLOTS = BoundedSemaphore(16)


def resolve_addresses(host, port, timeout=5):
    # OS DNS 조회도 대기 상한을 지킨다. 지연된 조회는 daemon에서 종료되며 슬롯 수를 제한한다.
    if not DNS_SLOTS.acquire(blocking=False):
        raise FetchError("dns_busy")
    result = Queue(maxsize=1)

    def resolve():
        try:
            result.put(
                {item[4][0] for item in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
            )
        except OSError:
            result.put(None)
        finally:
            DNS_SLOTS.release()

    Thread(target=resolve, daemon=True).start()
    try:
        return result.get(timeout=timeout)
    except Empty:
        raise FetchError("dns_timeout") from None


def public_target(url):
    try:
        parsed = urlsplit(url)
        if parsed.scheme not in {"http", "https"} or parsed.username or parsed.password:
            raise ValueError
        if (
            not parsed.hostname
            or parsed.port not in {None, 80, 443}
            or "\\" in url
            or any(ord(c) < 32 for c in url)
        ):
            raise ValueError
        host = parsed.hostname.encode("idna").decode("ascii").lower()
        if host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
            raise ValueError
        if any(
            host == domain or host.endswith("." + domain)
            for domain in (
                "youtube.com",
                "youtu.be",
                "youtube-nocookie.com",
                "googlevideo.com",
            )
        ):
            raise ValueError
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        addresses = resolve_addresses(host, port)
        if not addresses or any(not ipaddress.ip_address(ip).is_global for ip in addresses):
            raise ValueError
        return parsed, host, min(addresses), port
    except (ValueError, UnicodeError, OSError):
        raise FetchError("unsafe_address") from None


class PublicHTTP:
    def __init__(self):
        self.client = httpx.Client(timeout=15, trust_env=False, follow_redirects=False)
        self.robots = {}
        self.deadline = None

    def remaining(self):
        remaining = self.deadline - time.monotonic() if self.deadline else 15
        if remaining <= 0:
            raise FetchError("company_time_limit")
        return min(15, remaining)

    def fetch(self, url, limit=2 * 1024 * 1024, check_robots=False):
        for _ in range(6):
            self.remaining()
            if check_robots and not self.allowed(url):
                raise FetchError("robots_disallowed")
            request_deadline = time.monotonic() + 15
            parsed, host, address, port = public_target(url)
            authority = f"[{address}]" if ":" in address else address
            authority += f":{port}"
            pinned = urlunsplit((parsed.scheme, authority, parsed.path or "/", parsed.query, ""))
            host_header = f"[{host}]" if ":" in host else host
            if parsed.port is not None:
                host_header += f":{parsed.port}"
            response = None
            for attempt in range(3):
                if attempt:
                    request_deadline = time.monotonic() + 15
                try:
                    with self.client.stream(
                        "GET",
                        pinned,
                        headers={
                            "Host": host_header,
                            "User-Agent": "PorturunResearch/1.0",
                        },
                        timeout=max(
                            0.01,
                            min(self.remaining(), request_deadline - time.monotonic()),
                        ),
                        extensions={"sni_hostname": host},
                    ) as stream:
                        body = bytearray()
                        for chunk in stream.iter_bytes():
                            self.remaining()
                            if time.monotonic() > request_deadline:
                                raise httpx.ReadTimeout("request_timeout")
                            body.extend(chunk)
                            if len(body) > limit:
                                raise FetchError("response_too_large")
                        response = httpx.Response(
                            stream.status_code,
                            # iter_bytes는 이미 압축을 해제한다. 새 응답에서 다시
                            # 해제하거나 원래 압축 길이를 사용하지 않도록 한다.
                            headers={
                                key: value
                                for key, value in stream.headers.items()
                                if key.lower() not in {"content-encoding", "content-length"}
                            },
                            content=bytes(body),
                        )
                except httpx.HTTPError:
                    if attempt == 2:
                        raise FetchError("network_error") from None
                    response = None
                if (
                    response is not None
                    and response.status_code != 429
                    and response.status_code < 500
                ):
                    break
                if attempt < 2:
                    try:
                        wait = (
                            min(
                                30,
                                max(
                                    0,
                                    float(response.headers.get("Retry-After", 2**attempt)),
                                ),
                            )
                            if response
                            else 2**attempt
                        )
                    except ValueError:
                        wait = 2**attempt
                    if self.deadline and time.monotonic() + wait >= self.deadline:
                        raise FetchError("company_time_limit")
                    time.sleep(wait)
            if response.status_code in {301, 302, 303, 307, 308}:
                from urllib.parse import urljoin

                url = urljoin(url, response.headers.get("Location", ""))
                continue
            if response.status_code >= 400:
                raise FetchError(f"http_{response.status_code}")
            return url, response
        raise FetchError("redirect_limit")

    def allowed(self, url):
        parsed = urlsplit(url)
        origin = f"{parsed.scheme}://{parsed.netloc}"
        if origin not in self.robots:
            try:
                _, response = self.fetch(origin + "/robots.txt", limit=128 * 1024)
                parser = RobotFileParser()
                parser.parse(response.text.splitlines())
                self.robots[origin] = parser
            except FetchError as exc:
                # robots.txt가 없는 사이트만 허용한다. 일시 오류·차단은 보류한다.
                self.robots[origin] = True if str(exc) == "http_404" else False
        rule = self.robots[origin]
        return rule if isinstance(rule, bool) else rule.can_fetch("PorturunResearch", url)

    def html(self, url):
        if not self.allowed(url):
            raise FetchError("robots_disallowed")
        final, response = self.fetch(url, limit=4 * 1024 * 1024, check_robots=True)
        if not self.allowed(final):
            raise FetchError("robots_disallowed")
        if "html" not in response.headers.get("content-type", ""):
            raise FetchError("not_html")
        return final, response.text

    def rendered(self, url):
        final, html, _ = self.rendered_assets(url)
        return final, html

    def rendered_assets(self, url):
        """브라우저 라이브러리 내부 대기도 별도 프로세스에서 제한한다."""
        from pathlib import Path

        budget = min(90, max(0, self.deadline - time.monotonic())) if self.deadline else 90
        if budget <= 0:
            raise FetchError("company_time_limit")
        env = {
            key: os.environ[key]
            for key in ("PATH", "HOME", "PLAYWRIGHT_BROWSERS_PATH")
            if key in os.environ
        }
        env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2])
        env["PYTHONDONTWRITEBYTECODE"] = "1"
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
                json.dumps({"url": url, "seconds": budget, "parent_pid": os.getpid()}).encode(),
                timeout=budget,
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
            import base64

            if process.returncode or len(output) > 16 * 1024 * 1024:
                raise ValueError
            result = json.loads(output)
            if result.get("error"):
                raise FetchError(result["error"])
            return (
                result["url"],
                result["html"],
                [base64.b64decode(x, validate=True) for x in result["images"]],
            )
        except (ValueError, KeyError, TypeError):
            raise FetchError("browser_failed") from None

    def _rendered_assets(self, url):
        """브라우저의 모든 요청도 DNS 고정 HTTP로 중계한다. POST/WS는 차단한다."""
        from playwright.sync_api import TimeoutError as BrowserTimeout
        from playwright.sync_api import sync_playwright

        if not self.allowed(url):
            raise FetchError("robots_disallowed")
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(
                    headless=True,
                    args=[
                        "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
                        "--disable-quic",
                    ],
                )
                context = browser.new_context(service_workers="block")
                requests = 0
                transferred = 0

                def route_request(route):
                    nonlocal requests, transferred
                    requests += 1
                    if (
                        route.request.method != "GET"
                        or requests > 120
                        or transferred >= 32 * 1024 * 1024
                    ):
                        route.abort()
                        return
                    try:
                        if not self.allowed(route.request.url):
                            raise FetchError("robots_disallowed")
                        _, response = self.fetch(route.request.url, check_robots=True)
                        transferred += len(response.content)
                        if transferred > 32 * 1024 * 1024:
                            route.abort()
                            return
                        # 압축 해제된 body에 원래 압축/길이 헤더를 붙이지 않는다.
                        headers = {
                            k: v
                            for k, v in response.headers.items()
                            if k.lower() not in {"content-encoding", "content-length", "set-cookie"}
                        }
                        route.fulfill(
                            status=response.status_code,
                            headers=headers,
                            body=response.content,
                        )
                    except FetchError:
                        route.abort()

                context.route("**/*", route_request)
                context.route_web_socket("**/*", lambda websocket: websocket.close())
                page = context.new_page()
                page.goto(url, wait_until="domcontentloaded", timeout=self.remaining() * 1000)
                try:
                    page.locator(
                        '[class*="logo" i]:visible:not([class*="logoff" i]), [id*="logo" i]:visible, img[alt*="logo" i]:visible'
                    ).first.wait_for(state="visible", timeout=min(3, self.remaining()) * 1000)
                except BrowserTimeout:
                    pass
                text = page.content()
                final = page.url
                assets = []
                # URL만 있는 SVG, inline SVG, CSS/텍스트 로고도 실제 렌더링한 요소를 확보한다.
                primary = page.locator(
                    '[class*="logo" i]:not([class*="logoff" i]), [id*="logo" i], [df-banner-code="logo"], img[alt*="logo" i], img[alt*="로고"]'
                ).all()[:24]
                secondary = page.locator("header img, header svg").all()[:8]
                seen = set()
                for element in primary + secondary:
                    self.remaining()
                    if not element.is_visible():
                        continue
                    box = element.bounding_box()
                    if (
                        not box
                        or box["width"] < 8
                        or box["height"] < 8
                        or box["width"] > 1200
                        or box["height"] > 400
                    ):
                        continue
                    blob = element.screenshot(type="png", timeout=self.remaining() * 1000)
                    if len(blob) <= 2 * 1024 * 1024:
                        if blob in seen:
                            continue
                        seen.add(blob)
                        assets.append(blob)
                    if len(assets) >= 5:
                        break
                browser.close()
                if len(text.encode()) > 2 * 1024 * 1024:
                    raise FetchError("response_too_large")
                return final, text, assets
        except FetchError:
            raise
        except Exception:
            raise FetchError("browser_unavailable") from None
