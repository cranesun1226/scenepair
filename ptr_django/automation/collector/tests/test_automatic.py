import io
import json
from datetime import timedelta
from unittest.mock import ANY, Mock

import httpx
import pytest
from PIL import Image

from automation.automatic_contract import validate_relations
from automation.collector.automatic_company import AutomaticCompanyResearch
from automation.collector.automatic_llm import LLMError, ResearchLLM
from automation.collector.automatic_worker import AutomaticCache, run_automatic
from automation.collector.research_store import Store, stamp, utcnow


def record():
    return {
        "video_id": "ABCDEFGHIJK",
        "url": "https://www.youtube.com/watch?v=ABCDEFGHIJK",
        "available": True,
        "paid_promotion": True,
        "views": 20000,
        "title": "새로운 하루",
        "description": "브랜드A의 유료광고를 포함합니다.",
        "fetched_at": stamp(),
    }


def relation():
    return {
        "brand": "브랜드A",
        "product": "제품",
        "kind": "PAID",
        "source_field": "description",
        "excerpt": "브랜드A의 유료광고를 포함합니다.",
    }


def test_ungrounded_brand_and_gift_cannot_be_paid():
    item = relation()
    assert validate_relations(record(), [item]) == [item]
    with pytest.raises(ValueError):
        validate_relations(record(), [{**item, "brand": "다른브랜드"}])
    video = {**record(), "description": "브랜드A의 제품을 무상 제공받았습니다."}
    with pytest.raises(ValueError):
        validate_relations(video, [{**item, "excerpt": video["description"]}])


def test_llm_error_does_not_expose_key_or_supplier_body():
    def handler(request):
        return httpx.Response(429, json={"error": "private-key-and-title"})

    llm = ResearchLLM(
        "synthetic-secret",
        lambda search: None,
        httpx.Client(transport=httpx.MockTransport(handler)),
    )
    with pytest.raises(LLMError, match="^llm_request_failed$"):
        llm.relations(record())


def test_llm_uses_fixed_model_and_private_storage_setting():
    requests = []

    def handler(request):
        requests.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "status": "completed",
                "output": [
                    {
                        "type": "message",
                        "content": [
                            {"type": "output_text", "text": json.dumps({"relations": [relation()]})}
                        ],
                    }
                ],
            },
        )

    llm = ResearchLLM(
        "synthetic", lambda search: None, httpx.Client(transport=httpx.MockTransport(handler))
    )
    assert llm.relations(record()) == [relation()]
    assert requests[0]["model"] == "gpt-6-luna"
    assert requests[0]["store"] is False


def test_search_company_requires_returned_source():
    llm = ResearchLLM("synthetic", lambda search: None)
    llm.ask = Mock(return_value=({"source_url": "https://made-up.example"}, set()))
    with pytest.raises(LLMError, match="uncited_company"):
        llm.discover("브랜드A")


def test_company_discovery_requires_search_and_preserves_call_limit():
    requests = []
    url = "https://brand.example/about"

    def handler(request):
        requests.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "status": "completed",
                "output": [
                    {"type": "web_search_call", "action": {"sources": [{"url": url}]}},
                    {
                        "type": "message",
                        "content": [
                            {"type": "output_text", "text": json.dumps({"source_url": url})}
                        ],
                    },
                ],
            },
        )

    llm = ResearchLLM(
        "synthetic", lambda search: None, httpx.Client(transport=httpx.MockTransport(handler))
    )
    assert llm.discover("브랜드A")["source_url"] == url
    assert requests[0]["tool_choice"] == "required"
    assert requests[0]["max_tool_calls"] == 2


def test_company_logo_file_without_usage_evidence():
    image = io.BytesIO()
    Image.new("RGB", (30, 20), "blue").save(image, "PNG")
    llm = Mock()
    llm.discover.return_value = {
        "legal_name": "법인A",
        "website": "https://brand.example",
        "source_url": "https://brand.example",
        "brand_excerpt": "브랜드A 운영 법인A",
        "legal_excerpt": "법인A",
    }
    llm.ask.return_value = ({"permission": {"url": "", "excerpt": ""}}, set())
    llm.logo.return_value = True
    http = Mock()
    http.html.return_value = (
        "https://brand.example",
        '<p>브랜드A 운영 법인A</p><img alt="logo" src="/logo.png">',
    )
    http.fetch.return_value = (
        "https://brand.example/logo.png",
        httpx.Response(200, content=image.getvalue()),
    )
    company, blob = AutomaticCompanyResearch(llm, http=http, browser=False).investigate("브랜드A")
    assert blob.startswith(b"RIFF")
    assert "rights" not in company["logo"]
    llm.ask.assert_not_called()
    assert company["logo"]["method"] == "download"


def test_company_hallucinated_excerpt_is_rejected_before_logo_fetch():
    llm, http = Mock(), Mock()
    llm.discover.return_value = {
        "legal_name": "법인A",
        "website": "https://brand.example",
        "source_url": "https://brand.example",
        "brand_excerpt": "브랜드A 운영 법인A",
        "legal_excerpt": "법인A",
    }
    llm.verify_company.return_value = dict(llm.discover.return_value)
    http.html.return_value = ("https://brand.example", "없는 내용")
    with pytest.raises(LLMError, match="company_proof_mismatch"):
        AutomaticCompanyResearch(llm, http=http).investigate("브랜드A")
    http.fetch.assert_not_called()


def test_wrong_downloaded_logo_falls_back_to_rendered_element():
    image = io.BytesIO()
    Image.new("RGB", (30, 20), "blue").save(image, "PNG")
    llm, http = Mock(), Mock()
    llm.discover.return_value = {
        "legal_name": "법인A",
        "website": "https://brand.example",
        "source_url": "https://brand.example",
        "brand_excerpt": "브랜드A 운영 법인A",
        "legal_excerpt": "법인A",
    }
    llm.ask.return_value = ({"permission": {"url": "", "excerpt": ""}}, set())
    llm.logo.side_effect = [False, True]
    http.html.return_value = (
        "https://brand.example",
        '<p>브랜드A 운영 법인A</p><img alt="logo" src="/logo.png">',
    )
    http.fetch.return_value = (
        "https://brand.example/logo.png",
        httpx.Response(200, content=image.getvalue()),
    )
    http.rendered_assets.return_value = ("https://brand.example", "", [image.getvalue()])
    company, blob = AutomaticCompanyResearch(llm, http=http).investigate("브랜드A")
    assert blob.startswith(b"RIFF")
    assert company["logo"]["method"] == "element_capture"
    http.rendered_assets.assert_called_once()


def test_no_keywords_search_and_durable_outbox(tmp_path, monkeypatch):
    remote, client, budget = Mock(), Mock(), Mock()
    remote.post.return_value = {}
    budget.stats = {"api_calls": 0, "search_calls": 0, "videos": 0}
    client.search.return_value.list.return_value.execute.return_value = {
        "items": [{"id": {"videoId": "ABCDEFGHIJK"}}]
    }
    client.videos.return_value.list.return_value.execute.return_value = {
        "items": [
            {
                "id": "ABCDEFGHIJK",
                "snippet": {
                    "title": "새로운 하루",
                    "description": "브랜드A의 유료광고를 포함합니다.",
                    "publishedAt": stamp(),
                },
                "paidProductPlacementDetails": {"hasPaidProductPlacement": True},
                "statistics": {"viewCount": "20000"},
            }
        ]
    }
    monkeypatch.setenv("RESEARCH_LLM_APPROVED", "true")
    monkeypatch.setattr(ResearchLLM, "relations", lambda self, value: [])
    job = {"id": "test", "lease_token": "lease", "options": {"days": 1, "min_views": 10000}}
    with Store(tmp_path) as store:
        assert run_automatic(remote, job, store, client, budget, lambda *args: None) == (
            "COMPLETE",
            "",
        )
        query = client.search.return_value.list.call_args.kwargs
        assert "q" not in query
        assert query["videoPaidProductPlacement"] == "true"
        assert query["order"] == "viewCount"
        remote.post.assert_any_call("automatic-results", ANY)


def test_daily_cache_expires(tmp_path):
    with Store(tmp_path) as store:
        cache = AutomaticCache(store)
        cache.set("key", {"calls": 3})
        assert cache.get("key") == {"calls": 3}
        store.connection.execute(
            "UPDATE automatic_cache SET expires=?", ((utcnow() - timedelta(days=1)).isoformat(),)
        )
        assert cache.get("key") is None


def test_unknown_delivery_outcome_replays_same_receipt(tmp_path, monkeypatch):
    monkeypatch.setenv("RESEARCH_LLM_APPROVED", "true")
    remote, budget = Mock(), Mock()
    budget.stats = {}
    with Store(tmp_path) as store:
        run = store.new_run(utcnow() - timedelta(days=1), utcnow(), tmp_path / "exports")
        outbox = {"key": "stable-receipt", "result": {"record": record(), "relations": []}}
        store.save_job(
            run["id"],
            {
                "key": "refresh:0",
                "done": False,
                "records": [],
                "index": 0,
                "outbox": outbox,
            },
        )
        job = {
            "id": "test",
            "lease_token": "lease",
            "options": {"days": 1, "min_views": 10000},
            "checkpoint": {"run_id": run["id"]},
        }
        remote.post.side_effect = RuntimeError("delivery_unknown")
        with pytest.raises(RuntimeError, match="delivery_unknown"):
            run_automatic(remote, job, store, Mock(), budget, lambda *args: None)
        assert store.jobs(run["id"])[0]["outbox"]["key"] == "stable-receipt"
        remote.post.side_effect = None
        remote.post.return_value = {}
        assert (
            run_automatic(remote, job, store, Mock(), budget, lambda *args: None)[0] == "COMPLETE"
        )
        sent = [
            call.args[1]["key"]
            for call in remote.post.call_args_list
            if call.args[0] == "automatic-results"
        ]
        assert sent == ["stable-receipt", "stable-receipt"]


def test_named_production_support_is_paid_but_negation_is_not():
    item = {**relation(), "brand": "기관A", "excerpt": "제작비 지원 : 기관A"}
    video = {**record(), "description": item["excerpt"]}
    assert validate_relations(video, [item]) == [item]
    negative = {**item, "excerpt": "제작비 지원 없음 : 기관A"}
    with pytest.raises(ValueError, match="missing_paid_proof"):
        validate_relations({**video, "description": negative["excerpt"]}, [negative])


def test_invalid_relation_does_not_discard_valid_brand_and_duplicates_are_removed():
    good = relation()
    bad = {**good, "brand": "원문에없는브랜드"}

    def handler(request):
        return httpx.Response(
            200,
            json={
                "status": "completed",
                "output": [
                    {
                        "type": "message",
                        "content": [
                            {
                                "type": "output_text",
                                "text": json.dumps({"relations": [bad, good, good]}),
                            }
                        ],
                    }
                ],
            },
        )

    llm = ResearchLLM(
        "synthetic", lambda search: None, httpx.Client(transport=httpx.MockTransport(handler))
    )
    assert llm.relations(record()) == [good]


def test_official_host_allows_subdomain_but_rejects_lookalike_and_parent():
    from automation.automatic_contract import official_host_matches

    assert official_host_matches("https://kr.brand.example/terms", "https://www.brand.example")
    assert not official_host_matches("https://evilbrand.example", "https://brand.example")
    assert not official_host_matches("https://brand.example.evil.test", "https://brand.example")
    assert not official_host_matches("https://brand.example", "https://kr.brand.example")


def test_opened_official_page_counts_as_search_provenance():
    url = "https://brand.example/about"

    def handler(request):
        return httpx.Response(
            200,
            json={
                "status": "completed",
                "output": [
                    {"type": "web_search_call", "action": {"type": "open_page", "url": url}},
                    {
                        "type": "message",
                        "content": [
                            {"type": "output_text", "text": json.dumps({"source_url": url})}
                        ],
                    },
                ],
            },
        )

    llm = ResearchLLM(
        "synthetic", lambda search: None, httpx.Client(transport=httpx.MockTransport(handler))
    )
    assert llm.discover("브랜드A")["source_url"] == url


def test_search_summary_is_replaced_only_by_verified_official_excerpt():
    image = io.BytesIO()
    Image.new("RGB", (30, 20), "blue").save(image, "PNG")
    llm, http = Mock(), Mock()
    llm.discover.return_value = {
        "legal_name": "법인A",
        "website": "https://brand.example",
        "source_url": "https://brand.example",
        "brand_excerpt": "검색 요약으로 쓴 설명",
        "legal_excerpt": "검색 요약 법인A",
    }
    llm.verify_company.return_value = {
        "legal_name": "법인A",
        "source_url": "https://brand.example",
        "brand_excerpt": "브랜드A 운영 법인A",
        "legal_excerpt": "법인A",
    }
    llm.logo.return_value = True
    llm.ask.return_value = ({"permission": {"url": "", "excerpt": ""}}, set())
    http.html.return_value = (
        "https://brand.example",
        '<p>브랜드A 운영 법인A</p><img alt="logo" src="/logo.png">',
    )
    http.fetch.return_value = (
        "https://brand.example/logo.png",
        httpx.Response(200, content=image.getvalue()),
    )
    result, blob = AutomaticCompanyResearch(llm, http=http, browser=False).investigate("브랜드A")
    assert result["brand_excerpt"] == "브랜드A 운영 법인A"
    assert result["brand_excerpt"] in result["proof_text"]
    llm.verify_company.assert_called_once()


@pytest.mark.parametrize(
    "video_brand,official_brand",
    [
        ("VT코스메틱", "VT Cosmetics"),
        ("vt코스메틱", "VT Cosmetics"),
        ("VT코스메틱", "브이티코스메틱"),
        ("브이티 코스메틱", "VT COSMETICS"),
        ("브랜드-A", "브랜드 A"),
    ],
)
def test_official_brand_spelling_matches_without_changing_video_brand(video_brand, official_brand):
    from automation.automatic_contract import brand_identity_matches

    assert brand_identity_matches(
        video_brand,
        {"official_brand": official_brand, "brand_excerpt": official_brand + " 운영 회사"},
    )


@pytest.mark.parametrize(
    "video_brand,official_brand,excerpt",
    [
        ("VT코스메틱", "BT Cosmetics", "BT Cosmetics 운영 회사"),
        ("VT코스메틱", "VT COSMETICS", "VT COSMETICS_kr"),
        ("VT코스메틱", "브이티코스메틱스", "브이티코스메틱스 운영 회사"),
        ("VT코스메틱", "브이티코스메틱", "공식 이름 없음"),
        ("VT코스메틱", "브이티코스메틱", "브이티코스메틱스 운영 회사"),
        ("애플", "Apple", "Apple 운영 회사"),
        ("VT", "VT Cosmetics", "VT Cosmetics 운영 회사"),
    ],
)
def test_unproven_or_different_brand_spelling_is_rejected(video_brand, official_brand, excerpt):
    from automation.automatic_contract import brand_identity_matches

    assert not brand_identity_matches(
        video_brand, {"official_brand": official_brand, "brand_excerpt": excerpt}
    )


def test_collector_verifies_official_spelling_before_logo():
    image = io.BytesIO()
    Image.new("RGB", (30, 20), "blue").save(image, "PNG")
    llm, http = Mock(), Mock()
    proposal = {
        "legal_name": "법인A",
        "website": "https://brand.example",
        "source_url": "https://brand.example",
        "official_brand": "브이티코스메틱",
        "brand_excerpt": "브이티코스메틱 운영 법인A",
        "legal_excerpt": "법인A",
    }
    llm.discover.return_value = proposal
    llm.logo.return_value = True
    http.html.return_value = (
        "https://brand.example",
        '<p>브이티코스메틱 운영 법인A</p><img alt="logo" src="/logo.png">',
    )
    http.fetch.return_value = (
        "https://brand.example/logo.png",
        httpx.Response(200, content=image.getvalue()),
    )
    result, blob = AutomaticCompanyResearch(llm, http=http, browser=False).investigate("VT코스메틱")
    assert result["brand"] == "VT코스메틱"
    assert result["official_brand"] == "브이티코스메틱"
    llm.logo.assert_called_once_with("브이티코스메틱", blob)
    llm.verify_company.assert_not_called()


def test_collector_rejects_different_official_brand_before_logo():
    llm, http = Mock(), Mock()
    proposal = {
        "legal_name": "법인A",
        "website": "https://brand.example",
        "source_url": "https://brand.example",
        "official_brand": "BT Cosmetics",
        "brand_excerpt": "BT Cosmetics 운영 법인A",
        "legal_excerpt": "법인A",
    }
    llm.discover.return_value = proposal
    llm.verify_company.return_value = proposal
    http.html.return_value = ("https://brand.example", "<p>BT Cosmetics 운영 법인A</p>")
    with pytest.raises(LLMError, match="company_identity_mismatch"):
        AutomaticCompanyResearch(llm, http=http, browser=False).investigate("VT코스메틱")
    llm.logo.assert_not_called()
    http.fetch.assert_not_called()


def test_source_spellings_are_actual_complete_names_and_not_social_handles():
    from automation.automatic_contract import source_brand_spellings

    text = "VTcosmetics 운영 법인. VT COSMETICS_kr 계정. BT Cosmetics는 다른 회사. 상점명 브이티코스메틱 대표"
    assert set(source_brand_spellings("VT코스메틱", text)) == {"VTcosmetics", "브이티코스메틱"}
