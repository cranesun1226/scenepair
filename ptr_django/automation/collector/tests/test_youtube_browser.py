import os
from unittest.mock import Mock

import pytest

from automation.collector.research_http import FetchError
from automation.collector.research_store import stamp
from automation.collector.tests.test_automatic import record
from automation.collector.youtube_browser import (
    capture,
    creator_sources,
    destination,
    permitted_request,
    read_page,
)

CHANNEL = "UC" + "a" * 22


def snapshot(comments):
    return {"video_id": "ABCDEFGHIJK", "checked_at": stamp(), "comments": comments}


def test_pinned_viewer_and_unverified_handle_never_become_creator():
    comments = [
        {"text": "광고 https://shop.example", "pin_badge": True, "author_channel_id": "viewer"},
        {"text": "광고 https://shop.example", "pin_badge": True, "author_channel_id": ""},
    ]
    assert creator_sources({**record(), "channel_id": CHANNEL}, snapshot(comments), []) == []


def test_api_author_confirms_handle_comment_and_pin_status():
    source = {
        "comment_id": "comment1",
        "author_channel_id": CHANNEL,
        "text": "브랜드A 광고 https://shop.example",
    }
    data = snapshot(
        [{"text": "브랜드A 광고 https://shop.example", "comment_id": "comment1", "pin_badge": True}]
    )
    found = creator_sources({**record(), "channel_id": CHANNEL}, data, [source])
    assert found[0]["pinned_status"] == "CONFIRMED"
    assert found[0]["author_channel_id"] == CHANNEL
    assert (
        creator_sources(
            {**record(), "channel_id": CHANNEL}, data, [{**source, "author_channel_id": "viewer"}]
        )
        == []
    )


def test_channel_identity_and_video_must_match():
    data = snapshot([{"text": "브랜드A 고정 댓글 안내", "author_channel_id": CHANNEL}])
    assert (
        creator_sources({**record(), "channel_id": CHANNEL}, data, [])[0]["pinned_status"]
        == "UNKNOWN"
    )
    with pytest.raises(FetchError, match="browser_video_mismatch"):
        creator_sources({**record(), "video_id": "other"}, data, [])
    with pytest.raises(FetchError, match="browser_invalid_video"):
        capture({"video_id": "../anything"})


@pytest.mark.parametrize(
    "href,expected",
    [
        (
            "https://www.youtube.com/redirect?q=https%3A%2F%2Fshop.example%2Fp%3Fa%3D1&redir_token=secret",
            "https://shop.example/p?a=1",
        ),
        ("/redirect?q=https%3A%2F%2Fshop.example", "https://shop.example"),
        ("javascript:alert(1)", None),
        ("https://user:password@shop.example", None),
        ("https://shop.example/p", "https://shop.example/p"),
    ],
)
def test_anchor_destination(href, expected):
    assert destination(href) == expected


@pytest.mark.parametrize(
    "url,method,expected",
    [
        ("https://www.youtube.com/watch?v=ABCDEFGHIJK", "GET", True),
        ("https://www.youtube.com/youtubei/v1/next", "POST", True),
        ("https://www.youtube.com/youtubei/v1/like/like", "POST", False),
        ("https://www.youtube.com/youtubei/v1/player", "POST", False),
        ("https://accounts.google.com/login", "GET", False),
        ("https://www.youtube.com.evil.example/watch", "GET", False),
        ("https://www.youtube.com:444/watch", "GET", False),
        ("https://user:secret@www.youtube.com/watch", "GET", False),
        ("https://www.youtube.com/watch", "DELETE", False),
        ("https://shop.example", "GET", False),
    ],
)
def test_browser_network_allowlist(url, method, expected):
    assert permitted_request(url, method) == expected


@pytest.mark.skipif(
    os.getenv("RUN_COLLECTOR_BROWSER_TESTS") != "1", reason="explicit local Chromium fixture"
)
def test_actual_dom_pins_and_anchor_context_without_external_network():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.route("**/*", lambda route: route.abort())
            page.set_content("""<div id="comments">
            <ytd-comment-thread-renderer style="display:block">
              <ytd-pinned-comment-badge-renderer>제작자가 고정함</ytd-pinned-comment-badge-renderer>
              <a id="author-text" href="/@creator">제작자</a>
              <a id="published-time-text" href="https://www.youtube.com/watch?v=ABCDEFGHIJK&amp;lc=comment1">1일 전</a>
              <div id="content-text">브랜드A 광고 제품 <a href="https://www.youtube.com/redirect?q=https%3A%2F%2Fshop.example%2Fproduct&amp;redir_token=private">shop.ex...</a> 확인하세요 <a href="https://www.youtube.com/hashtag/ad">#광고</a><img alt="🥹"></div>
            </ytd-comment-thread-renderer>
            <ytd-comment-thread-renderer style="display:block">
              <ytd-pinned-comment-badge-renderer hidden>고정함</ytd-pinned-comment-badge-renderer>
              <div id="content-text">이 댓글 고정 부탁드립니다.</div>
            </ytd-comment-thread-renderer></div>""")
            found = read_page(page, "ABCDEFGHIJK")
            assert found["comments_scanned"] == 2
            first, second = found["comments"]
            assert first["pin_badge"] is True
            assert first["author_channel_id"] == ""
            assert first["comment_id"] == "comment1"
            assert "브랜드A 광고 제품" in first["text"]
            assert "https://shop.example/product" in first["text"]
            assert "redir_token" not in first["text"]
            assert "#광고🥹" in first["text"]
            assert "/hashtag/" not in first["text"]
            api = [
                {
                    "comment_id": "comment1",
                    "author_channel_id": CHANNEL,
                    "text": "브랜드A 광고 제품 https://shop.example/product 확인하세요 #광고🥹",
                }
            ]
            verified = creator_sources({**record(), "channel_id": CHANNEL}, found, api)
            assert len(verified) == 1
            assert verified[0]["pinned_status"] == "CONFIRMED"
            assert second["pin_badge"] is False
        finally:
            browser.close()


def test_browser_failure_keeps_api_comment_and_links():
    from automation.collector.relationship_sources import supplement

    client, http = Mock(), Mock()
    client.commentThreads().list().execute.return_value = {
        "items": [
            {
                "snippet": {
                    "topLevelComment": {
                        "id": "comment1",
                        "snippet": {
                            "authorChannelId": {"value": CHANNEL},
                            "textDisplay": "ブランド https://shop.example",
                        },
                    }
                }
            }
        ]
    }
    http.html.side_effect = FetchError("unavailable")
    video = {**record(), "channel_id": CHANNEL}
    sources, errors = supplement(
        video, client, http, browser=Mock(side_effect=FetchError("private URL token"))
    )
    assert sources[0]["comment_id"] == "comment1"
    assert "browser_failed" in errors
    assert "private" not in str(video["browser_diagnostics"])
    assert video["link_candidates"][0]["resolution"] == "ACCESS_UNAVAILABLE"


def test_pinned_creator_link_prioritized_and_propagated():
    from automation.collector.relationship_sources import supplement

    client, http = Mock(), Mock()
    client.commentThreads().list().execute.return_value = {"items": []}
    http.html.return_value = ("https://shop.example", "<title>브랜드A</title>")
    video = {**record(), "channel_id": CHANNEL, "description": "광고 제품 https://shop.example"}
    data = snapshot(
        [{"text": "브랜드A https://shop.example", "author_channel_id": CHANNEL, "pin_badge": True}]
    )
    sources, errors = supplement(video, client, http, browser=Mock(return_value=data))
    assert not errors
    assert video["link_candidates"][0]["url"] == "https://shop.example"
    assert video["link_candidates"][0]["pinned_status"] == "CONFIRMED"
    assert video["link_candidates"][0]["origin_field"] == "creator_comment:0"
    assert http.html.call_count == 1
    assert sources[1]["pinned_status"] == "CONFIRMED"
    assert sources[1]["purpose"] == "IDENTITY_LEAD_ONLY"
    assert video["browser_diagnostics"]["pinned_creator_comments"] == 1


def test_conflicting_dom_author_and_spoofed_comment_text_rejected():
    api = [
        {"comment_id": "real-owner-comment", "author_channel_id": CHANNEL, "text": "브랜드A 안내"}
    ]
    video = {**record(), "channel_id": CHANNEL}
    for comment in (
        {
            "comment_id": "real-owner-comment",
            "author_channel_id": "UCviewer",
            "text": "브랜드A 안내",
            "pin_badge": True,
        },
        {
            "comment_id": "real-owner-comment",
            "text": "브랜드A 유료 광고 https://evil.example",
            "pin_badge": True,
        },
    ):
        assert creator_sources(video, snapshot([comment]), api) == []


@pytest.mark.skipif(
    os.getenv("RUN_COLLECTOR_BROWSER_TESTS") != "1", reason="explicit local Chromium fixture"
)
def test_body_permalink_cannot_supply_comment_id():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.route("**/*", lambda route: route.abort())
            page.set_content("""<div id="comments"><ytd-comment-thread-renderer style="display:block">
            <div id="content-text">광고 안내 <a href="https://www.youtube.com/watch?v=ABCDEFGHIJK&amp;lc=owner-id">제작자 링크</a></div>
            </ytd-comment-thread-renderer></div>""")
            assert read_page(page, "ABCDEFGHIJK")["comments"][0]["comment_id"] == ""
        finally:
            browser.close()


@pytest.mark.parametrize("compressed", [False, True])
@pytest.mark.parametrize("status", [200, 400])
def test_blocked_assets_do_not_exhaust_public_read_budget(monkeypatch, compressed, status):
    import time

    from playwright import sync_api

    import automation.collector.youtube_browser as module

    playwright, browser, context, page, http = Mock(), Mock(), Mock(), Mock(), Mock()
    playwright.chromium.launch.return_value = browser
    browser.new_context.return_value = context
    context.new_page.return_value = page
    page.url = "https://www.youtube.com/watch?v=ABCDEFGHIJK"
    page.locator.return_value.count.return_value = 0
    runtime = Mock()
    runtime.__enter__ = Mock(return_value=playwright)
    runtime.__exit__ = Mock(return_value=False)
    monkeypatch.setattr(sync_api, "sync_playwright", lambda: runtime)
    client_context = Mock()
    client_context.__enter__ = Mock(return_value=http)
    client_context.__exit__ = Mock(return_value=False)
    monkeypatch.setattr(module.httpx, "Client", lambda **kwargs: client_context)
    import httpx

    stream = Mock(status_code=status, headers=httpx.Headers({}))
    stream.iter_bytes.return_value = [b"{}"]
    http.stream.return_value.__enter__ = Mock(return_value=stream)
    http.stream.return_value.__exit__ = Mock(return_value=False)
    monkeypatch.setattr(module, "resolve_addresses", lambda *args, **kwargs: {"8.8.8.8"})

    def read(*args):
        if status == 400:
            raise sync_api.TimeoutError("synthetic")
        return {"comments": [], "video_id": "ABCDEFGHIJK"}

    monkeypatch.setattr(module, "read_page", read)
    callbacks = []
    context.route.side_effect = lambda pattern, callback: callbacks.append(callback)
    reads = []
    import gzip

    payload = (
        gzip.compress(b'{"continuation":"synthetic"}')
        if compressed
        else b'{"continuation":"synthetic"}'
    )
    headers = {"authorization": "secret", "cookie": "secret", "content-type": "application/json"}
    if compressed:
        headers["content-encoding"] = "gzip"

    def goto(*args, **kwargs):
        for _ in range(150):
            route = Mock()
            route.request = Mock(
                url="https://i.ytimg.com/image.jpg", method="GET", resource_type="image"
            )
            callbacks[0](route)
            route.abort.assert_called_once()
        for _ in range(101):
            route = Mock()
            route.request = Mock(
                url="https://www.youtube.com/youtubei/v1/next",
                method="POST",
                resource_type="xhr",
                post_data_buffer=payload,
                headers=headers,
            )
            route.request.all_headers.return_value = {
                "cookie": "SAPISID=secret; SID=secret",
                "authorization": "secret",
            }
            callbacks[0](route)
            reads.append(route)
        return Mock(status=200)

    page.goto.side_effect = goto
    if status == 400:
        with pytest.raises(FetchError, match="browser_request_rejected") as error:
            module.render("ABCDEFGHIJK", time.monotonic() + 45)
        found = {"diagnostics": error.value.diagnostics}
        assert found["diagnostics"]["http_400"] == 100
        assert found["diagnostics"]["http_errors"] == 100
    else:
        found = module.render("ABCDEFGHIJK", time.monotonic() + 45)
    assert found["diagnostics"]["requests"] == 100
    assert found["diagnostics"]["intercepted_requests"] == 251
    assert http.stream.call_count == 100
    assert reads[-1].abort.call_count == 1
    for item in http.stream.call_args_list:
        assert "authorization" not in item.kwargs["headers"]
        assert "cookie" not in item.kwargs["headers"]
        assert item.kwargs["headers"]["Origin"] == "https://www.youtube.com"
        assert item.kwargs["content"] == payload
        assert item.kwargs["headers"].get("content-encoding") == ("gzip" if compressed else None)


def test_only_fresh_public_cookie_names_can_be_forwarded():
    from automation.collector.youtube_browser import public_cookies

    assert public_cookies("YSC=visitor; SID=account; SAPISID=account; token=secret") == {
        "YSC": "visitor"
    }
    assert public_cookies("CONSENT=YES; SOCS=approved; PREF=secret") == {}
