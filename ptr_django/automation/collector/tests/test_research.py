import gzip
import io
import json
import socket
import zipfile
from datetime import timedelta
from unittest.mock import MagicMock, Mock

import httpx
import pytest
from PIL import Image

from automation.collector.company_research import CompanyResearch, parse_page, raster_logo
from automation.collector.research import APIError, details, perform, start_jobs, video_record
from automation.collector.research_bundle import export_bundle
from automation.collector.research_detector import suggestions
from automation.collector.research_http import FetchError, PublicHTTP, public_target
from automation.collector.research_store import Store, stamp, utcnow


def record(description="", paid=None):
    return video_record(
        {
            "id": "ABCDEFGHIJK",
            "snippet": {
                "title": "리니지M 리뷰",
                "description": description,
                "publishedAt": stamp(),
            },
            "paidProductPlacementDetails": {"hasPaidProductPlacement": paid},
        },
        ["search:0"],
    )


@pytest.mark.parametrize(
    "description,paid,brands,kinds",
    [
        ("", True, [], []),
        ("유료광고배너 포함 #리니지M", None, [""], ["PAID"]),
        (
            "나이키의 유료광고 포함\n삼성전자 협찬",
            False,
            ["나이키"],
            ["PAID"],
        ),
        ("나이키로부터 제품을 제공받음", None, [], []),
        ("paid sponsorship with Nike\n제휴 링크 수수료를 받습니다", None, ["Nike"], ["PAID"]),
        ("제휴 링크를 통해 수수료를 받습니다", None, [], []),
        ("내돈내산 리뷰. 유료광고 아닙니다. 광고 문의: test@example.com", None, [], []),
        ("제품과 정보 제공", None, [], []),
    ],
)
def test_disclosure_relations(description, paid, brands, kinds):
    result = suggestions(record(description, paid), True)
    assert [row["brand"] for row in result] == brands
    assert [row["kind"] for row in result] == kinds
    for row in result:
        assert row["evidence"]["url"].endswith("ABCDEFGHIJK")
        assert row["evidence"]["offset"] >= 0


def test_policy_gate_and_title_are_not_advertiser_evidence():
    item = record("GGPAY의 유료광고 포함", True)
    assert suggestions(item) == []
    assert suggestions(item, True)[0]["brand"] == "GGPAY"
    assert suggestions(record("게임 리뷰"), True) == []


def test_malformed_structured_company_types_do_not_abort_research():
    html = '<script type="application/ld+json">{"@type":[{"bad":"type"}]}</script><p>공식 회사 자료</p>'
    fields, _, _, _, text = parse_page("https://example.com", html)
    assert fields == {}
    assert "공식 회사 자료" in text


@pytest.mark.parametrize("payload", [["unexpected"], {"items": [None]}, {"items": {"link": "bad"}}])
def test_malformed_naver_search_response_is_a_sanitized_failure(monkeypatch, payload):
    client = MagicMock()
    client.__enter__.return_value = client
    client.get.return_value = httpx.Response(
        200, json=payload, request=httpx.Request("GET", "https://example.com")
    )
    monkeypatch.setattr("automation.collector.company_research.httpx.Client", lambda **_: client)
    researcher = CompanyResearch("synthetic-id", "synthetic-secret", search_approved=True)
    assert researcher.search("회사") == []
    assert researcher.errors == ["naver_search_failed"]


def test_evidence_points_to_disclosure_not_first_brand_mention():
    text = "나이키 제품 내돈내산 리뷰\n오늘의 영상입니다\n나이키의 유료광고가 포함됩니다"
    result = suggestions(record(text), True)[0]
    assert result["evidence"]["excerpt"] == "나이키의 유료광고가 포함됩니다"
    assert text[result["evidence"]["offset"] :].startswith(result["evidence"]["excerpt"])


class Resource:
    def __init__(self, api, name):
        self.api, self.name = api, name

    def list(self, **params):
        self.api.calls.append((self.name, params))
        value = self.api.respond(self.name, params)
        request = Mock()
        request.execute.side_effect = value if isinstance(value, Exception) else None
        request.execute.return_value = value
        return request


class API:
    def __init__(self, respond):
        self.respond, self.calls = respond, []

    def __getattr__(self, name):
        return lambda: Resource(self, name)


def fake_researcher():
    researcher = Mock()
    researcher.investigate.side_effect = lambda row: (row, None)
    return researcher


def test_windows_budget_duplicate_pages_and_resume(tmp_path):
    store = Store(tmp_path)
    until = utcnow()
    run = store.new_run(until - timedelta(days=90), until, tmp_path / "exports")
    start_jobs(store, run, ["게임"])
    assert len(store.jobs(run["id"])) == 6
    item = {
        "id": "ABCDEFGHIJK",
        "snippet": {
            "title": "게임",
            "channelId": "UCtest",
            "publishedAt": stamp(),
            "description": "유료광고 포함",
        },
        "paidProductPlacementDetails": {"hasPaidProductPlacement": True},
    }
    # publishedAt는 고정된 수집 종료 시각보다 앞이어야 한다.
    item["snippet"]["publishedAt"] = run["until"]

    def respond(name, params):
        if name == "search":
            return {"items": [{"id": {"videoId": "ABCDEFGHIJK"}}] * 2}
        if name == "videos":
            return APIError("forbidden") if params["part"] == "brandPartner" else {"items": [item]}
        if name == "channels":
            return {"items": [{"contentDetails": {"relatedPlaylists": {"uploads": "UUtest"}}}]}
        return {"items": [{"contentDetails": {"videoId": "ABCDEFGHIJK"}}]}

    api = API(respond)
    with store.locked():
        paths = perform(store, run, api, fake_researcher(), budget=1)
    assert not run["complete"]
    assert len([call for call in api.calls if call[0] == "search"]) == 1
    assert not any(name in {"channels", "playlistItems"} for name, _ in api.calls)
    with zipfile.ZipFile(paths[0]) as bundle:
        assert len(bundle.read("candidates.jsonl").decode().splitlines()) == 1
    with store.locked():
        perform(store, run, api, fake_researcher(), budget=80)
    assert run["complete"]
    assert len([call for call in api.calls if call[0] == "search"]) == 6
    assert all(
        call[1]["type"] == "video" and "regionCode" not in call[1]
        for call in api.calls
        if call[0] == "search"
    )


def test_quota_resume_reuses_discovered_page(tmp_path):
    store = Store(tmp_path)
    run = store.new_run(utcnow() - timedelta(days=1), utcnow(), tmp_path / "exports")
    store.save_job(
        run["id"],
        {
            "key": "search:0",
            "stage": "search",
            "query": "게임",
            "paid": True,
            "since": run["since"],
            "until": run["until"],
            "done": False,
        },
    )
    failed = [True]

    def respond(name, params):
        if name == "search":
            return {"items": [{"id": {"videoId": "ABCDEFGHIJK"}}]}
        if failed[0]:
            return APIError("quotaExceeded")
        return {"items": []}  # 비공개/삭제 영상 tombstone

    api = API(respond)
    perform(store, run, api, fake_researcher())
    assert run["errors"][0]["reason"] == "quotaExceeded"
    failed[0] = False
    paths = perform(store, run, api, fake_researcher())
    assert run["complete"]
    assert len([name for name, _ in api.calls if name == "search"]) == 1
    with zipfile.ZipFile(paths[0]) as bundle:
        assert json.loads(bundle.read("candidates.jsonl"))["available"] is False


def test_missing_fields_brand_partner_and_deleted_video():
    api = API(
        lambda name, params: (
            APIError("forbidden")
            if params["part"] == "brandPartner"
            else {"items": [{"id": "ABCDEFGHIJK"}]}
        )
    )
    rows = details(api, ["ABCDEFGHIJK", "12345678901"], [])
    assert rows[0]["paid_promotion"] is None
    assert rows[1]["available"] is False


def test_lock_expiration_and_packaging(tmp_path):
    store = Store(tmp_path)
    other = Store(tmp_path)
    run = store.new_run(utcnow(), utcnow(), tmp_path / "exports")
    expired = record("원문", True)
    expired["fetched_at"] = (utcnow() - timedelta(days=31)).isoformat()
    store.save_video(expired)
    paths = export_bundle(store, run, [expired], [], {})
    with store.locked():
        with pytest.raises(RuntimeError):
            with other.locked():
                pass
        assert store.video(expired["video_id"]) is None
        assert not paths[0].exists()
    run["output"] = str(tmp_path.parent)
    with pytest.raises(ValueError):
        export_bundle(store, run, [], [])


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost/",
        "http://127.0.0.1/",
        "http://[::1]/",
        "http://169.254.169.254/",
        "http://user:pass@example.com/",
        "http://example.com:8080/",
        "https://youtube.com/watch?v=aaa",
        "http://example.com/\\evil",
    ],
)
def test_private_and_disallowed_urls(url, monkeypatch):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kw: [(socket.AF_INET, 1, 6, "", ("127.0.0.1", 80))],
    )
    with pytest.raises(FetchError):
        public_target(url)


def test_bundle_splits_before_admin_entry_limit(tmp_path):
    store = Store(tmp_path)
    run = store.new_run(utcnow(), utcnow(), tmp_path / "exports")
    candidates, proposed, logos = [], [], {}
    for index in range(1000):
        candidate = record("나이키의 유료광고", True)
        candidate["video_id"] = f"{index:011}"
        candidate["url"] = "https://www.youtube.com/watch?v=" + candidate["video_id"]
        candidates.append(candidate)
        for brand in range(6):
            row = suggestions(candidate, True)[0]
            name = f"logos/{index:08}-{brand:04}-0000-0000-000000000000.webp"
            row["id"] = name.removeprefix("logos/").removesuffix(".webp")
            row["brand"] = f"브랜드{brand}"
            row["logo"] = {"file": name}
            proposed.append(row)
            logos[name] = b"synthetic-image"
    paths = export_bundle(store, run, candidates, proposed, logos)
    assert len(paths) == 2
    for path in paths:
        with zipfile.ZipFile(path) as archive:
            assert len(archive.infolist()) <= 5003


def test_redirect_rebinding_and_response_size(monkeypatch):
    def dns(host, *args, **kw):
        return [
            (
                socket.AF_INET,
                1,
                6,
                "",
                ("127.0.0.1" if host == "evil.example" else "93.184.216.34", 443),
            )
        ]

    monkeypatch.setattr(socket, "getaddrinfo", dns)
    seen = []

    def transport(request):
        seen.append(request)
        return httpx.Response(302, headers={"Location": "http://evil.example/"})

    http = PublicHTTP()
    http.client = httpx.Client(transport=httpx.MockTransport(transport))
    with pytest.raises(FetchError, match="unsafe_address"):
        http.fetch("https://public.example/")
    assert seen[0].url.host == "93.184.216.34"
    assert seen[0].headers["host"] == "public.example"
    assert seen[0].extensions["sni_hostname"] == "public.example"
    http.client = httpx.Client(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, content=b"X" * 20))
    )
    with pytest.raises(FetchError, match="response_too_large"):
        http.fetch("https://public.example/", limit=10)


def test_network_retry_and_robots_disallow(monkeypatch):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kw: [(socket.AF_INET, 1, 6, "", ("93.184.216.34", 443))],
    )
    monkeypatch.setattr("automation.collector.research_http.time.sleep", lambda _: None)
    calls = []

    def transport(request):
        calls.append(request)
        if len(calls) < 3:
            raise httpx.ConnectError("secret request must not leak")
        return httpx.Response(200, content=b"User-agent: *\nDisallow: /private")

    http = PublicHTTP()
    http.client = httpx.Client(transport=httpx.MockTransport(transport))
    assert http.allowed("https://public.example/private") is False
    assert len(calls) == 3


def test_compressed_html_is_decoded_once_and_size_limit_uses_decoded_bytes(monkeypatch):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kw: [(socket.AF_INET, 1, 6, "", ("93.184.216.34", 443))],
    )
    body = "<html>공식 기업 자료</html>".encode()
    compressed = gzip.compress(body)
    calls = []

    def transport(request):
        calls.append(request)
        return httpx.Response(
            200,
            headers={
                "Content-Type": "text/html; charset=utf-8",
                "Content-Encoding": "gzip",
                "Content-Length": str(len(compressed)),
            },
            stream=httpx.ByteStream(compressed),
        )

    http = PublicHTTP()
    http.client = httpx.Client(transport=httpx.MockTransport(transport))
    _, response = http.fetch("https://public.example/")
    assert response.content == body
    assert "공식 기업 자료" in response.text
    assert "content-encoding" not in response.headers
    assert int(response.headers["content-length"]) == len(body)
    assert len(calls) == 1
    with pytest.raises(FetchError, match="response_too_large"):
        http.fetch("https://public.example/", limit=len(body) - 1)


def test_company_official_sources_legal_entity_contacts_and_logo(monkeypatch):
    monkeypatch.setattr("automation.collector.company_research.public_target", lambda _: None)
    html = """<script type="application/ld+json">{"@type":"Organization","name":"브랜드A","legalName":"주식회사 B","logo":"/logo.png"}</script>
    <script type="application/ld+json">{"@type":"Product","name":"제품C"}</script>
    <p>고객센터 <a href="mailto:help@brand.example">이메일</a></p>
    <p>제휴 문의 <a href="mailto:partner@brand.example">이메일</a></p>
    <a href="/campaign">캠페인</a>"""
    fields, sources, _, _, _ = parse_page("https://brand.example/", html)
    assert fields["brand"] != fields["legal_name"]
    assert fields["contacts"] == [{"kind": "BUSINESS_EMAIL", "value": "partner@brand.example"}]
    assert all(row["checked_at"] and row["url"] for row in sources)
    picture = io.BytesIO()
    Image.new("RGB", (48, 48), "red").save(picture, "PNG")
    http = Mock()
    http.html.side_effect = [
        ("https://brand.example/", html),
        (
            "https://brand.example/campaign",
            "크리에이터 ABCDEFGHIJK 영상 협찬 공식 캠페인",
        ),
    ]
    http.allowed.return_value = True
    http.fetch.return_value = (
        "https://brand.example/logo.png",
        httpx.Response(200, content=picture.getvalue()),
    )
    research = CompanyResearch(http=http)
    suggestion = suggestions(record("브랜드A의 유료광고"), True)[0]
    result, logo = research.investigate(suggestion, "https://brand.example/")
    assert result["company"]["legal_name"] == "주식회사 B"
    assert result["company"]["products"] == ["제품C"]
    assert any(row["field"] == "campaign" for row in result["sources"])
    assert result["logo"]["usage_confirmed"] is False
    assert Image.open(io.BytesIO(logo)).format == "WEBP"
    with pytest.raises((ValueError, OSError)):
        raster_logo(b"<svg></svg>")


@pytest.mark.parametrize(
    "company_notice,expected",
    [
        ("주식회사 공식기업 | 대표자명: 홍길동 | 사업자번호: 123", "주식회사 공식기업"),
        ("상호명 (주)운영기업 대표 홍길동 사업자등록번호 123", "(주)운영기업"),
        ("상호. 주식회사 운영기업 대표자. 홍길동 사업자 등록번호. 123", "주식회사 운영기업"),
        ("㈜운영기업 | 대표이사 : 홍길동 사업자등록번호 : 123", "㈜운영기업"),
    ],
)
def test_official_store_notices_products_and_placeholder_contacts(company_notice, expected):
    fields, sources, pages, _, _ = parse_page(
        "https://brand.example/",
        f"""<footer>{company_notice}</footer>
        <a href="#none">문의하기</a><a href="#">회사 소개</a>
        <a href="/contact">문의하기</a>
        <a href="/product/detail.html?product_no=1">공식 제품 A</a>
        <a href="/product/공식제품B/2/category/1/">공식 제품 B</a>
        <a href="https://other.example/product/detail.html?product_no=3">외부 판매 상품</a>""",
    )
    assert fields["legal_name"] == expected
    assert fields["products"] == ["공식 제품 A", "공식 제품 B"]
    assert fields["contacts"] == [
        {"kind": "GENERAL_CONTACT", "value": "https://brand.example/contact"}
    ]
    assert not any("#" in value for value in pages)
    assert any(row["field"] == "legal_name" and row["value"] == expected for row in sources)
    assert all(row["url"].startswith("https://brand.example/") for row in sources)


def test_contact_purpose_does_not_bleed_between_footer_addresses():
    fields, sources, _, _, _ = parse_page(
        "https://brand.example/",
        """<footer>이메일 : <a href="mailto:cs@brand.example">cs@brand.example</a>
        | 서비스제휴문의 : <a href="mailto:partner@brand.example">partner@brand.example</a>
        | 분양광고 문의 : <a href="mailto:property@brand.example">property@brand.example</a>
        | 개인정보 담당자 : <a href="mailto:privacy@brand.example">privacy@brand.example</a></footer>""",
    )
    assert fields["contacts"] == [
        {"kind": "BUSINESS_EMAIL", "value": "partner@brand.example"},
        {"kind": "BUSINESS_EMAIL", "value": "property@brand.example"},
    ]
    assert all("cs@" not in row["value"] and "privacy@" not in row["value"] for row in sources)


def test_official_logo_filename_preserves_candidate_with_brand_alt():
    _, _, _, logos, _ = parse_page(
        "https://brand.example/",
        '<img alt="공식브랜드" src="/snap/brand_logo_M.png">'
        '<img alt="상품" src="/product/product.png">',
    )
    assert logos == ["https://brand.example/snap/brand_logo_M.png"]


def test_missing_search_credentials_and_ambiguous_domains():
    suggestion = suggestions(record("브랜드A의 유료광고"), True)[0]
    result, _ = CompanyResearch().investigate(suggestion)
    assert result["status"] == "NEEDS_COMPANY"
    assert result["failures"] == ["naver_not_configured"]
    http = Mock()
    html = '<script type="application/ld+json">{"@type":"Organization","name":"브랜드A"}</script>'
    http.html.side_effect = [
        ("https://one.example/", html),
        ("https://two.example/", html),
    ]
    research = CompanyResearch(http=http)
    research.search = lambda brand: ["https://one.example/", "https://two.example/"]
    result, logo = research.investigate(suggestion)
    assert result["status"] == "NEEDS_COMPANY" and logo is None


def test_naver_budget_and_auth_error_stop_further_requests(monkeypatch):
    research = CompanyResearch(
        "synthetic-id", "synthetic-secret", http=Mock(), search_approved=True
    )
    research.search_calls = 1000
    assert research.search("브랜드") == []
    assert research.errors == ["naver_budget_exhausted"]
    research.search_calls = 0
    client = MagicMock()
    client.__enter__.return_value = client
    client.get.return_value = httpx.Response(
        403, request=httpx.Request("GET", "https://openapi.naver.com/")
    )
    monkeypatch.setattr("automation.collector.company_research.httpx.Client", lambda **kw: client)
    assert research.search("브랜드") == []
    assert research.search("다른 브랜드") == []
    assert client.get.call_count == 1
    assert research.search_disabled_reason == "naver_auth_failed"


@pytest.mark.parametrize(
    "provider,endpoint,id_header,secret_header",
    [
        (
            "developers",
            "https://openapi.naver.com/v1/search/webkr.json",
            "X-Naver-Client-Id",
            "X-Naver-Client-Secret",
        ),
        (
            "api_hub",
            "https://naverapihub.apigw.ntruss.com/search/v1/webkr",
            "X-NCP-APIGW-API-KEY-ID",
            "X-NCP-APIGW-API-KEY",
        ),
    ],
)
def test_search_provider_routes_credentials_only_to_its_official_endpoint(
    monkeypatch,
    provider,
    endpoint,
    id_header,
    secret_header,
):
    client = MagicMock()
    client.__enter__.return_value = client
    client.get.return_value = httpx.Response(
        200,
        json={"items": [{"link": "https://brand.example/"}]},
        request=httpx.Request("GET", endpoint),
    )
    monkeypatch.setattr("automation.collector.company_research.httpx.Client", lambda **kw: client)
    research = CompanyResearch(
        "synthetic-id",
        "synthetic-secret",
        http=Mock(),
        provider=provider,
        search_approved=True,
    )
    assert research.search("브랜드") == ["https://brand.example/"]
    assert client.get.call_count == 3
    for call in client.get.call_args_list:
        assert call.args == (endpoint,)
        assert call.kwargs["headers"] == {
            id_header: "synthetic-id",
            secret_header: "synthetic-secret",
        }
        assert "synthetic" not in str(call.kwargs["params"])
    assert research.errors == []


def test_search_credentials_do_not_enable_unreviewed_usage(monkeypatch):
    client_factory = Mock()
    monkeypatch.setattr("automation.collector.company_research.httpx.Client", client_factory)
    research = CompanyResearch("synthetic-id", "synthetic-secret", provider="api_hub", http=Mock())
    assert research.search("브랜드") == []
    assert research.errors == ["naver_policy_review_required"]
    assert research.search_calls == 0
    client_factory.assert_not_called()
    with pytest.raises(ValueError, match="NAVER_SEARCH_PROVIDER"):
        CompanyResearch(provider="https://unknown.example/")


def test_html_has_separate_bounded_page_limit():
    http = PublicHTTP()
    from unittest.mock import Mock

    http.allowed = Mock(return_value=True)
    http.fetch = Mock(
        return_value=(
            "https://brand.example/",
            httpx.Response(200, headers={"content-type": "text/html"}, text="<p>Brand</p>"),
        )
    )
    assert http.html("https://brand.example/")[1] == "<p>Brand</p>"
    http.fetch.assert_called_once_with(
        "https://brand.example/", limit=4 * 1024 * 1024, check_robots=True
    )
    http.client.close()
