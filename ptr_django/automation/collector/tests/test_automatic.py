import io
import json
from datetime import datetime, timedelta
from unittest.mock import ANY, Mock, call

import httpx
import pytest
from PIL import Image

from automation.automatic_contract import validate_relations
from automation.collector.automatic_company import AutomaticCompanyResearch
from automation.collector.automatic_llm import LLMError, ResearchLLM
from automation.collector.automatic_worker import CACHE_VERSION, AutomaticCache, run_automatic
from automation.collector.research_http import FetchError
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
        return httpx.Response(500, json={"error": "private-key-and-title"})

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
    monkeypatch.setattr("automation.collector.automatic_worker.supplement", lambda *args: ([], []))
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
                "outbox_algorithm": CACHE_VERSION,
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


@pytest.mark.parametrize(
    "language,title,description,allowed",
    [
        ("ko-KR", "English title", "", True),
        ("en", "한글 자막", "", False),
        ("", "한국어 제목", "", True),
        ("", "English", "설명" * 20, True),
        ("", "English", "안녕", False),
    ],
)
def test_korean_video_filter_respects_declared_audio(language, title, description, allowed):
    from automation.automatic_contract import korean_video

    assert (
        korean_video(
            {"default_audio_language": language, "title": title, "description": description}
        )
        is allowed
    )


@pytest.mark.parametrize(
    "selection,valid",
    [
        ({"document": 0, "brand_segment": 0, "legal_segment": 0}, True),
        ({"document": -1, "brand_segment": 0, "legal_segment": 0}, False),
        ({"document": 0, "brand_segment": 99, "legal_segment": 0}, False),
        ({"document": False, "brand_segment": 0, "legal_segment": 0}, False),
    ],
)
def test_company_proof_uses_exact_source_segments(selection, valid):
    llm = ResearchLLM("synthetic", lambda search: None)
    llm.ask = Mock(
        return_value=({**selection, "official_brand": "브랜드A", "legal_name": "법인A"}, set())
    )
    original = "브랜드A 운영 법인A & 원문 기호"
    documents = [{"url": "https://brand.example/about", "text": original}]
    if valid:
        value = llm.verify_company("브랜드A", documents)
        assert value["brand_excerpt"] == original
        assert value["legal_excerpt"] == original
        assert value["source_url"] == documents[0]["url"]
    else:
        with pytest.raises(LLMError, match="company_proof_mismatch"):
            llm.verify_company("브랜드A", documents)
    llm.client.close()


def test_company_proof_can_select_footer_without_rewriting_excerpt():
    llm = ResearchLLM("synthetic", lambda search: None)
    text = "메뉴 내용 " * 4000 + "브랜드A 운영 법인A"

    def answer(instructions, data, schema):
        segments = data["documents"][0]["segments"]
        index = next(i for i, t in enumerate(segments) if "브랜드A 운영 법인A" in t)
        return {
            "document": 0,
            "brand_segment": index,
            "legal_segment": index,
            "official_brand": "브랜드A",
            "legal_name": "법인A",
        }, set()

    llm.ask = answer
    value = llm.verify_company("브랜드A", [{"url": "https://brand.example/about", "text": text}])
    assert value["brand_excerpt"] in text
    assert "브랜드A 운영 법인A" in value["brand_excerpt"]
    llm.client.close()


def test_company_feedback_retry_is_bounded_and_uses_failure_reason():
    llm = Mock()
    llm.discover.side_effect = [
        LLMError("uncited_company"),
        LLMError("uncited_company"),
        LLMError("uncited_company"),
    ]
    http = Mock()
    with pytest.raises(LLMError, match="uncited_company"):
        AutomaticCompanyResearch(llm, http=http).investigate("브랜드A")
    assert llm.discover.call_count == 3
    assert llm.discover.call_args.kwargs["feedback"]["reason"] == "uncited_company"
    http.html.assert_not_called()


def test_unrelated_source_is_rejected_before_fetch():
    llm, http = Mock(), Mock()
    llm.discover.return_value = {
        "website": "https://brand.example/",
        "source_url": "https://unrelated.example/about",
    }
    with pytest.raises(LLMError, match="company_domain_mismatch"):
        AutomaticCompanyResearch(llm, http=http).investigate("브랜드A")
    http.html.assert_not_called()


def test_joint_official_redirect_keeps_original_discovery_and_verifies_final_host():
    llm, http = Mock(), Mock()
    llm.discover.return_value = {
        "website": "https://old.example/",
        "source_url": "https://old.example/about",
        "brand_excerpt": "브랜드A 운영 법인A",
        "legal_name": "법인A",
        "legal_excerpt": "법인A",
    }
    http.html.side_effect = [
        ("https://new.example/about", "<p>브랜드A 운영 법인A</p>"),
        ("https://new.example/", "<p>브랜드A 운영 법인A</p>"),
    ]
    research = AutomaticCompanyResearch(llm, http=http, browser=False)
    # No logo is present: reaching this stage proves the paired redirect was accepted.
    with pytest.raises(LLMError, match="logo_unavailable"):
        research.investigate("브랜드A")
    proposal = llm.discover.return_value
    assert proposal["website"] == "https://new.example/"
    assert proposal["source_url"] == "https://new.example/about"
    assert proposal["discovered_source_url"] == "https://old.example/about"


def test_automatic_language_filter_does_not_call_llm(tmp_path, monkeypatch):
    monkeypatch.setenv("RESEARCH_LLM_APPROVED", "true")
    llm = Mock()
    monkeypatch.setattr("automation.collector.automatic_worker.ResearchLLM", lambda *args: llm)
    remote, budget = Mock(), Mock()
    budget.stats = {}
    remote.post.return_value = {"held": 1}
    with Store(tmp_path) as store:
        run = store.new_run(utcnow() - timedelta(days=1), utcnow(), tmp_path / "exports")
        store.save_job(
            run["id"],
            {
                "key": "refresh:language",
                "done": False,
                "records": [{**record(), "default_audio_language": "en"}],
                "next_token": None,
                "index": 0,
            },
        )
        job = {
            "id": "job",
            "lease_token": "lease",
            "options": {"version": 1, "days": 1, "min_views": 1},
            "checkpoint": {"run_id": run["id"]},
        }
        assert (
            run_automatic(remote, job, store, Mock(), budget, lambda *args: None)[0] == "COMPLETE"
        )
    llm.relations.assert_not_called()
    assert remote.post.call_args.args[1]["result"]["reason"] == "outside_language"


def test_repeated_failed_brand_is_investigated_only_once_per_day(tmp_path, monkeypatch):
    monkeypatch.setenv("RESEARCH_LLM_APPROVED", "true")
    llm = Mock()
    llm.relations.return_value = [relation()]
    research = Mock()
    research.investigate.side_effect = LLMError("company_unidentified")
    monkeypatch.setattr("automation.collector.automatic_worker.ResearchLLM", lambda *args: llm)
    monkeypatch.setattr(
        "automation.collector.automatic_worker.AutomaticCompanyResearch",
        lambda *args, **kwargs: research,
    )
    remote, budget = Mock(), Mock()
    budget.stats = {}
    remote.post.return_value = {"held": 1}
    with Store(tmp_path) as store:
        run = store.new_run(utcnow() - timedelta(days=1), utcnow(), tmp_path / "exports")
        store.save_job(
            run["id"],
            {
                "key": "refresh:cache",
                "done": False,
                "records": [record(), {**record(), "video_id": "LMNOPQRSTUV"}],
                "next_token": None,
                "index": 0,
            },
        )
        job = {
            "id": "job",
            "lease_token": "lease",
            "options": {"version": 1, "days": 1, "min_views": 1},
            "checkpoint": {"run_id": run["id"]},
        }
        assert (
            run_automatic(remote, job, store, Mock(), budget, lambda *args: None)[0] == "COMPLETE"
        )
    assert llm.relations.call_count == 2
    research.investigate.assert_called_once_with(
        "브랜드A",
        context={"title": record()["title"], "advertising_excerpt": relation()["excerpt"]},
    )
    assert remote.post.call_count == 2


def test_ungrounded_relation_can_be_repaired_once_by_source_segment():
    llm = ResearchLLM("synthetic", lambda search: None)
    llm.ask = Mock(
        side_effect=[
            ({"relations": [{**relation(), "excerpt": "모델이 바꾼 문장"}]}, set()),
            (
                {
                    "relations": [
                        {
                            "brand": "브랜드A",
                            "product": "제품",
                            "kind": "PAID",
                            "source_field": "description",
                            "segment": 0,
                        }
                    ]
                },
                set(),
            ),
        ]
    )
    llm.candidates = Mock(return_value=[relation()])
    result = llm.relations(record())
    assert result[0]["excerpt"] == record()["description"]
    assert llm.ask.call_count == 2
    llm.client.close()


def test_repair_does_not_promote_product_gift_to_paid():
    video = {**record(), "description": "브랜드A의 제품을 무상 제공받았습니다."}
    llm = ResearchLLM("synthetic", lambda search: None)
    llm.ask = Mock(
        return_value=(
            {
                "relations": [
                    {
                        "brand": "브랜드A",
                        "product": "제품",
                        "kind": "PAID",
                        "source_field": "description",
                        "segment": 0,
                    }
                ]
            },
            set(),
        )
    )
    assert llm.repair_relations(video)[0]["kind"] == "UNKNOWN"
    llm.client.close()


@pytest.mark.parametrize("brand", ["B브랜드", "C브랜드"])
def test_paid_disclosure_cannot_confirm_adjacent_unpaid_brand(brand):
    text = "A브랜드의 유료광고를 포함합니다.\nB브랜드는 개인적으로 구매했습니다.\nC브랜드 제품을 무상 제공받았습니다."
    with pytest.raises(ValueError, match="missing_paid_proof"):
        validate_relations(
            {**record(), "description": text}, [{**relation(), "brand": brand, "excerpt": text}]
        )


def test_paid_brand_with_spaces_and_brackets_is_directly_linked():
    text = "이 영상은 [프로젝트 프로덕트]의 부분 유료 광고가 포함되어 있습니다."
    assert validate_relations(
        {**record(), "description": text},
        [{**relation(), "brand": "프로젝트 프로덕트", "excerpt": text}],
    )


def test_same_name_in_different_context_has_separate_company_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("RESEARCH_LLM_APPROVED", "true")
    llm, research, remote, budget = Mock(), Mock(), Mock(), Mock()
    llm.relations.return_value = [relation()]
    research.investigate.side_effect = LLMError("company_unidentified")
    remote.post.return_value = {"held": 1}
    budget.stats = {}
    monkeypatch.setattr("automation.collector.automatic_worker.ResearchLLM", lambda *args: llm)
    monkeypatch.setattr(
        "automation.collector.automatic_worker.AutomaticCompanyResearch",
        lambda *args, **kwargs: research,
    )
    with Store(tmp_path) as store:
        run = store.new_run(utcnow() - timedelta(days=1), utcnow(), tmp_path / "exports")
        store.save_job(
            run["id"],
            {
                "key": "refresh:contexts",
                "done": False,
                "records": [
                    record(),
                    {**record(), "title": "동명 화장품 후기", "video_id": "LMNOPQRSTUV"},
                ],
                "next_token": None,
                "index": 0,
            },
        )
        job = {
            "id": "job",
            "lease_token": "lease",
            "options": {"days": 1, "min_views": 1},
            "checkpoint": {"run_id": run["id"]},
        }
        assert (
            run_automatic(remote, job, store, Mock(), budget, lambda *args: None)[0] == "COMPLETE"
        )
    assert research.investigate.call_count == 2


def test_stale_watermark_does_not_extend_beyond_recent_week(tmp_path, monkeypatch):
    monkeypatch.setenv("RESEARCH_LLM_APPROVED", "true")
    remote, client, budget = Mock(), Mock(), Mock()
    remote.post.return_value = {}
    budget.stats = {}
    client.search.return_value.list.return_value.execute.return_value = {"items": []}
    monkeypatch.setattr(ResearchLLM, "relations", lambda *args: [])
    boundary = utcnow() - timedelta(days=12)
    with Store(tmp_path) as store:
        cache = AutomaticCache(store)
        cache.set("watermark", {"covered_until": boundary.isoformat()})
        job = {"id": "job", "lease_token": "lease", "options": {"days": 7, "min_views": 1}}
        assert (
            run_automatic(remote, job, store, client, budget, lambda *args: None)[0] == "COMPLETE"
        )
        ranges = [call.kwargs for call in client.search.return_value.list.call_args_list]
        assert datetime.fromisoformat(
            min(row["publishedAfter"] for row in ranges)
        ) >= utcnow() - timedelta(days=7, seconds=1)
        assert cache.get("watermark")["covered_until"] > boundary.isoformat()


def test_lease_heartbeat_runs_during_blocked_external_call_and_propagates_stop():
    import threading

    from automation.collector.server_worker import LeaseHeartbeat, Stopped

    renewed = threading.Event()

    def renew(stats, checkpoint=None):
        renewed.set()
        raise Stopped()

    with LeaseHeartbeat(renew, {}, interval=0.01) as pulse:
        assert renewed.wait(1)
        with pytest.raises(Stopped):
            pulse({})


def test_previous_algorithm_outbox_is_recomputed_from_original_record(tmp_path, monkeypatch):
    monkeypatch.setattr("automation.collector.automatic_worker.supplement", lambda *args: ([], []))
    monkeypatch.setenv("RESEARCH_LLM_APPROVED", "true")
    llm, remote, budget = Mock(), Mock(), Mock()
    llm.relations.return_value = []
    remote.post.return_value = {"held": 1}
    budget.stats = {}
    monkeypatch.setattr("automation.collector.automatic_worker.ResearchLLM", lambda *args: llm)
    with Store(tmp_path) as store:
        run = store.new_run(utcnow() - timedelta(days=1), utcnow(), tmp_path / "exports")
        store.save_job(
            run["id"],
            {
                "key": "refresh:old",
                "done": False,
                "records": [record()],
                "index": 0,
                "next_token": None,
                "outbox": {
                    "key": "old-key",
                    "result": {"relations": [{"relation": {**relation(), "brand": "wrong-brand"}}]},
                },
            },
        )
        job = {
            "id": "job",
            "lease_token": "lease",
            "options": {"days": 1, "min_views": 1},
            "checkpoint": {"run_id": run["id"]},
        }
        assert (
            run_automatic(remote, job, store, Mock(), budget, lambda *args: None)[0] == "COMPLETE"
        )
    llm.relations.assert_called_once()
    assert llm.relations.call_args.args[0]["video_id"] == "ABCDEFGHIJK"
    payload = remote.post.call_args.args[1]
    assert payload["key"] != "old-key"
    assert payload["result"]["relations"] == []


@pytest.mark.parametrize(
    "excerpt",
    [
        "‘가온’ 브랜드로부터 제품 및 경제적 대가를 지원받아 제작되었습니다.",
        '"가온"으로부터 경제적 대가를 제공받았습니다.',
        "가온에서 제작비를 지원받아 제작되었습니다.",
    ],
)
def test_financial_disclosure_variations_remain_grounded(excerpt):
    video = record()
    video["description"] = excerpt
    item = {**relation(), "brand": "가온", "excerpt": excerpt}
    assert validate_relations(video, [item]) == [item]
    with pytest.raises(ValueError):
        validate_relations(video, [{**item, "brand": "다른기업"}])


@pytest.mark.parametrize(
    "excerpt",
    [
        "가온 브랜드로부터 제품만 지원받았습니다.",
        "가온의 할인 링크입니다. 나래의 유료광고를 포함합니다.",
        "가온에게 판매 수수료를 받았습니다.",
        "가온에서 경제적 대가를 받은 적 없습니다.",
        "가온 브랜드로부터 제품 및 경제적 대가를 지원받은 것은 아닙니다.",
        "가온 브랜드로부터 경제적 대가를 지원받지 못했습니다.",
        "가온으로부터 경제적 대가를 지원받을 예정입니다.",
        "가온 브랜드로부터 경제적 대가를 받을 예정입니다.",
        "가온 브랜드로부터 경제적 대가를 받은 게 아닙니다.",
    ],
)
def test_nonfinancial_or_other_brand_disclosures_are_not_paid(excerpt):
    video = record()
    video["description"] = excerpt
    with pytest.raises(ValueError):
        validate_relations(video, [{**relation(), "brand": "가온", "excerpt": excerpt}])


@pytest.mark.parametrize(
    "excerpt", ["가온이 만드는 공간", "가온의 공식 제품", "가온에서 만나요", "가온 공식몰"]
)
def test_korean_brand_particles_are_not_different_brands(excerpt):
    from automation.automatic_contract import brand_identity_matches, source_brand_spellings

    assert brand_identity_matches("가온", {"official_brand": "가온", "brand_excerpt": excerpt})
    assert "가온" in source_brand_spellings("가온", excerpt)


@pytest.mark.parametrize("excerpt", ["가온스포츠 공식몰", "슈퍼가온", "가온_kr", "가온나라 공식몰"])
def test_brand_prefixes_are_not_promoted_to_exact_identity(excerpt):
    from automation.automatic_contract import brand_identity_matches

    assert not brand_identity_matches("가온", {"official_brand": "가온", "brand_excerpt": excerpt})


def test_blocked_official_source_is_researched_again_with_previous_urls():
    from automation.collector.research_http import FetchError

    llm, http = Mock(), Mock()
    first = {"website": "https://brand.example/", "source_url": "https://brand.example/blocked"}
    second = {"website": "https://brand.example/", "source_url": "https://brand.example/open"}
    llm.discover.side_effect = [first, second]
    research = AutomaticCompanyResearch(llm, http=http, browser=False)
    research._investigate = Mock(
        side_effect=[FetchError("robots_disallowed"), ({"verified": True}, b"logo")]
    )
    assert research.investigate("가온") == ({"verified": True}, b"logo")
    feedback = llm.discover.call_args.kwargs["feedback"]
    assert feedback["failures"][0]["source_url"] == first["source_url"]
    assert research._investigate.call_count == 2


def test_identical_failed_source_is_not_fetched_repeatedly():
    from automation.collector.research_http import FetchError

    llm, http = Mock(), Mock()
    llm.discover.return_value = {
        "website": "https://brand.example/",
        "source_url": "https://brand.example/blocked",
    }
    research = AutomaticCompanyResearch(llm, http=http, browser=False)
    research._investigate = Mock(side_effect=FetchError("http_403"))
    with pytest.raises(LLMError, match="http_403"):
        research.investigate("가온")
    assert research._investigate.call_count == 1
    assert llm.discover.call_count == 3


def test_lazy_logo_in_named_container_uses_actual_asset_first():
    from automation.collector.company_research import parse_page

    _, _, _, urls, _ = parse_page(
        "https://brand.example/",
        '<div class="brand-logo"><img src="/placeholder.png" data-src="/brandmark.webp"></div>',
    )
    assert urls == ["https://brand.example/brandmark.webp", "https://brand.example/placeholder.png"]


def test_browser_timeout_kills_owned_group_without_credentials(monkeypatch):
    import subprocess

    from automation.collector.research_http import FetchError, PublicHTTP

    monkeypatch.setenv("RESEARCH_OPENAI_API_KEY", "synthetic-do-not-forward")
    monkeypatch.setenv("RESEARCH_API_TOKEN", "synthetic-do-not-forward")
    process = Mock(pid=1234)
    process.communicate.side_effect = [subprocess.TimeoutExpired("browser", 90), (b"", b"")]
    popen = Mock(return_value=process)
    kill = Mock()
    monkeypatch.setattr("automation.collector.research_http.subprocess.Popen", popen)
    monkeypatch.setattr("automation.collector.research_http.os.killpg", kill)
    http = PublicHTTP()
    with pytest.raises(FetchError, match="browser_time_limit"):
        http.rendered_assets("https://brand.example/")
    assert "RESEARCH_OPENAI_API_KEY" not in popen.call_args.kwargs["env"]
    assert "RESEARCH_API_TOKEN" not in popen.call_args.kwargs["env"]
    assert popen.call_args.kwargs["start_new_session"] is True
    kill.assert_called_once()
    http.client.close()


def test_browser_interruption_cleans_owned_group(monkeypatch):
    from automation.collector.research_http import PublicHTTP

    process = Mock(pid=1234)
    process.communicate.side_effect = KeyboardInterrupt
    kill = Mock()
    monkeypatch.setattr(
        "automation.collector.research_http.subprocess.Popen", Mock(return_value=process)
    )
    monkeypatch.setattr("automation.collector.research_http.os.killpg", kill)
    http = PublicHTTP()
    with pytest.raises(KeyboardInterrupt):
        http.rendered_assets("https://brand.example/")
    kill.assert_called_once()
    process.wait.assert_called_once_with(timeout=5)
    http.client.close()


def test_unknown_with_direct_paid_evidence_is_consistent():
    from automation.collector.automatic_llm import grounded_relation

    assert grounded_relation(record(), {**relation(), "kind": "UNKNOWN"})["kind"] == "PAID"
    video = {**record(), "description": "브랜드A 제품을 무상 제공받았습니다."}
    assert (
        grounded_relation(
            video, {**relation(), "kind": "UNKNOWN", "excerpt": video["description"]}
        )["kind"]
        == "UNKNOWN"
    )


def test_verified_source_is_rechecked_without_discovery():
    llm, http = Mock(), Mock()
    research = AutomaticCompanyResearch(llm, http=http)
    proposal = {"website": "https://brand.example", "source_url": "https://brand.example/about"}
    research._investigate = Mock(return_value=({**proposal, "checked_at": stamp()}, b"image"))
    research.investigate("가온", context={"title": "후기"}, verified_source=proposal)
    research._investigate.assert_called_once_with("가온", proposal)
    llm.discover.assert_not_called()


def test_changed_verified_source_falls_back_with_failure_evidence():
    llm, http = Mock(), Mock()
    research = AutomaticCompanyResearch(llm, http=http)
    proposal = {"website": "https://brand.example", "source_url": "https://brand.example/old"}
    fresh = {"website": "https://brand.example", "source_url": "https://brand.example/new"}
    llm.discover.return_value = fresh
    research._investigate = Mock(
        side_effect=[LLMError("company_proof_mismatch"), (fresh, b"image")]
    )
    assert research.investigate("가온", verified_source=proposal) == (fresh, b"image")
    assert (
        llm.discover.call_args.kwargs["feedback"]["failures"][0]["source_url"]
        == proposal["source_url"]
    )


def test_transient_verified_source_failure_does_not_replace_identity():
    llm, http = Mock(), Mock()
    research = AutomaticCompanyResearch(llm, http=http)
    research._investigate = Mock(side_effect=FetchError("network_error"))
    with pytest.raises(FetchError, match="network_error"):
        research.investigate("가온", verified_source={"website": "https://brand.example"})
    llm.discover.assert_not_called()


def test_expired_company_reuses_source_but_changed_context_does_not(tmp_path, monkeypatch):
    monkeypatch.setenv("RESEARCH_LLM_APPROVED", "true")
    llm, research, remote, budget = Mock(), Mock(), Mock(), Mock()
    llm.relations.return_value = [relation()]
    company = {
        "website": "https://brand.example",
        "source_url": "https://brand.example/about",
        "proof_text": "임시 원문",
        "logo": {"url": "https://brand.example/logo.png"},
    }
    research.investigate.return_value = (company, b"image")
    budget.stats = {}
    monkeypatch.setattr("automation.collector.automatic_worker.ResearchLLM", lambda *args: llm)
    monkeypatch.setattr(
        "automation.collector.automatic_worker.AutomaticCompanyResearch",
        lambda *args, **kwargs: research,
    )
    with Store(tmp_path) as store:

        def transmit(*args):
            # Fresh proof cache expiry simulates passage of thirty days, not source expiry.
            store.connection.execute("DELETE FROM automatic_cache WHERE key LIKE 'company:%'")
            store.connection.commit()
            return {"completed": 1}

        remote.post.side_effect = transmit
        run = store.new_run(utcnow() - timedelta(days=1), utcnow(), tmp_path / "exports")
        store.save_job(
            run["id"],
            {
                "key": "refresh:reuse",
                "done": False,
                "records": [
                    record(),
                    {**record(), "video_id": "LMNOPQRSTUV"},
                    {**record(), "video_id": "ZYXWVUTSRQP", "title": "동명 다른 브랜드"},
                ],
                "next_token": None,
                "index": 0,
            },
        )
        job = {
            "id": "job",
            "lease_token": "lease",
            "options": {"days": 1, "min_views": 1},
            "checkpoint": {"run_id": run["id"]},
        }
        assert (
            run_automatic(remote, job, store, Mock(), budget, lambda *args: None)[0] == "COMPLETE"
        )
    calls = research.investigate.call_args_list
    assert len(calls) == 3
    assert "verified_source" not in calls[0].kwargs
    assert calls[1].kwargs["verified_source"] == {
        "website": company["website"],
        "source_url": company["source_url"],
    }
    assert "verified_source" not in calls[2].kwargs
    assert llm.relations.call_count == 3


def test_resumed_record_cannot_extend_relation_retention():
    from automation.collector.automatic_worker import relation_retention_days

    assert (
        0.99
        < relation_retention_days({"fetched_at": (utcnow() - timedelta(days=29)).isoformat()})
        <= 1
    )
    assert relation_retention_days({"fetched_at": (utcnow() - timedelta(days=31)).isoformat()}) == 0
    assert relation_retention_days({}) == 0


def test_uncited_discovery_keeps_actual_search_sources_for_retry():
    llm = ResearchLLM("synthetic", lambda search: None)
    llm.ask = Mock(
        return_value=(
            {"website": "https://brand.example", "source_url": "https://brand.example/guessed"},
            {"https://brand.example/about"},
        )
    )
    with pytest.raises(LLMError) as error:
        llm.discover("가온")
    assert error.value.feedback["cited_urls"] == ["https://brand.example/about"]
    assert str(error.value) == "uncited_company"
    llm.client.close()


def test_official_linked_terms_can_supply_missing_company_proof():
    llm, http = Mock(), Mock()
    home, terms = "https://brand.example", "https://brand.example/terms"
    llm.verify_company.side_effect = [
        LLMError("company_proof_mismatch"),
        {
            "source_url": terms,
            "official_brand": "가온",
            "legal_name": "가온법인",
            "brand_excerpt": "가온 운영 가온법인",
            "legal_excerpt": "가온법인",
        },
    ]
    http.html.side_effect = [
        (home, '<a href="/terms">이용약관</a>'),
        (terms, '<p>가온 운영 가온법인</p><img alt="logo" src="/logo.png">'),
    ]
    image = io.BytesIO()
    Image.new("RGB", (30, 20), "blue").save(image, "PNG")
    http.fetch.return_value = (home + "/logo.png", httpx.Response(200, content=image.getvalue()))
    llm.logo.return_value = True
    result, _ = AutomaticCompanyResearch(llm, http=http, browser=False)._investigate(
        "가온", {"website": home, "source_url": home}
    )
    assert result["source_url"] == terms
    assert llm.verify_company.call_count == 2


def test_unrelated_linked_site_is_not_company_proof():
    llm, http = Mock(), Mock()
    http.html.return_value = (
        "https://brand.example",
        '<a href="https://other.example/terms">이용약관</a>',
    )
    llm.verify_company.side_effect = LLMError("company_proof_mismatch")
    with pytest.raises(LLMError, match="company_proof_mismatch"):
        AutomaticCompanyResearch(llm, http=http)._investigate(
            "가온", {"website": "https://brand.example", "source_url": "https://brand.example"}
        )
    http.html.assert_called_once()


def test_unchanged_official_body_reuses_proof_but_rechecks_logo():
    llm, http = Mock(), Mock()
    home = "https://brand.example"
    text = "가온 운영 가온법인"
    http.html.return_value = (home, "<p>" + text + '</p><img alt="logo" src="/logo.png">')
    image = io.BytesIO()
    Image.new("RGB", (30, 20), "blue").save(image, "PNG")
    http.fetch.return_value = (home + "/logo.png", httpx.Response(200, content=image.getvalue()))
    llm.logo.return_value = True
    research = AutomaticCompanyResearch(llm, http=http, browser=False)
    company, _ = research._investigate(
        "가온",
        {
            "website": home,
            "source_url": home,
            "legal_name": "가온법인",
            "official_brand": "가온",
            "brand_excerpt": text,
            "legal_excerpt": "가온법인",
        },
    )
    pointer = {
        k: company[k]
        for k in ("website", "source_url", "legal_name", "official_brand", "_proof_snapshot")
    }
    research.investigate("가온", verified_source=pointer)
    llm.verify_company.assert_not_called()
    llm.discover.assert_not_called()
    assert llm.logo.call_count == 2
    assert "가온 운영" not in json.dumps(pointer["_proof_snapshot"], ensure_ascii=False)


def test_changed_official_body_does_not_reuse_old_proof():
    from automation.automatic_contract import fingerprint

    llm, http = Mock(), Mock()
    home = "https://brand.example"
    http.html.return_value = (home, "<p>가온 운영 새법인</p>")
    llm.verify_company.side_effect = LLMError("company_proof_mismatch")
    with pytest.raises(LLMError, match="company_proof_mismatch"):
        AutomaticCompanyResearch(llm, http=http)._investigate(
            "가온",
            {
                "website": home,
                "source_url": home,
                "official_brand": "가온",
                "legal_name": "옛법인",
                "_proof_snapshot": {
                    "digest": fingerprint("가온 운영 옛법인"),
                    "brand_excerpt": [0, 9],
                    "legal_excerpt": [6, 9],
                },
            },
        )
    llm.verify_company.assert_called_once()
    http.fetch.assert_not_called()


def test_company_proof_in_middle_of_long_official_body_is_available():
    llm = ResearchLLM("synthetic", lambda search: None)
    text = "메뉴 내용 " * 3000 + "브랜드A 운영 주식회사 법인A" + " 상품 목록" * 3000

    def answer(instructions, data, schema):
        segments = data["documents"][0]["segments"]
        index = next(i for i, t in enumerate(segments) if "브랜드A 운영 주식회사 법인A" in t)
        assert sum(len(s) for s in segments) < 13000
        return {
            "document": 0,
            "brand_segment": index,
            "legal_segment": index,
            "official_brand": "브랜드A",
            "legal_name": "주식회사 법인A",
        }, set()

    llm.ask = answer
    result = llm.verify_company("브랜드A", [{"url": "https://brand.example/terms", "text": text}])
    assert result["legal_excerpt"] in text
    llm.client.close()


def test_blocked_source_can_use_independently_allowed_home():
    llm, http = Mock(), Mock()
    home = "https://brand.example"
    http.html.side_effect = [
        FetchError("robots_disallowed"),
        (home, '<p>가온 운영 가온법인</p><img alt="logo" src="/logo.png">'),
    ]
    llm.verify_company.return_value = {
        "source_url": home,
        "official_brand": "가온",
        "legal_name": "가온법인",
        "brand_excerpt": "가온 운영 가온법인",
        "legal_excerpt": "가온법인",
    }
    image = io.BytesIO()
    Image.new("RGB", (30, 20), "blue").save(image, "PNG")
    http.fetch.return_value = (home + "/logo.png", httpx.Response(200, content=image.getvalue()))
    llm.logo.return_value = True
    result, _ = AutomaticCompanyResearch(llm, http=http, browser=False)._investigate(
        "가온", {"website": home, "source_url": home + "/blocked", "brand_excerpt": "과거 근거"}
    )
    assert result["source_url"] == home
    assert result["source_fallback_reason"] == "robots_disallowed"
    assert http.html.call_args_list == [call(home + "/blocked"), call(home)]
    llm.verify_company.assert_called_once()


def test_blocked_source_and_home_remain_blocked():
    llm, http = Mock(), Mock()
    http.html.side_effect = FetchError("robots_disallowed")
    with pytest.raises(FetchError, match="robots_disallowed"):
        AutomaticCompanyResearch(llm, http=http)._investigate(
            "가온",
            {"website": "https://brand.example", "source_url": "https://brand.example/terms"},
        )
    assert http.html.call_count == 2
    llm.verify_company.assert_not_called()


def test_sparse_script_page_uses_safe_rendered_original_for_company_proof():
    llm, http = Mock(), Mock()
    home = "https://brand.example"
    http.html.return_value = (home, '<div id="root"></div><script src="/app.js"></script>')
    http.rendered.return_value = (home, '<p>가온 운영 가온법인</p><img alt="logo" src="/logo.png">')
    llm.verify_company.return_value = {
        "source_url": home,
        "official_brand": "가온",
        "legal_name": "가온법인",
        "brand_excerpt": "가온 운영 가온법인",
        "legal_excerpt": "가온법인",
    }
    image = io.BytesIO()
    Image.new("RGB", (30, 20), "blue").save(image, "PNG")
    http.fetch.return_value = (home + "/logo.png", httpx.Response(200, content=image.getvalue()))
    llm.logo.return_value = True
    result, _ = AutomaticCompanyResearch(llm, http=http)._investigate(
        "가온", {"website": home, "source_url": home}
    )
    assert result["legal_name"] == "가온법인"
    http.rendered.assert_called_once_with(home)


def test_rendered_company_page_cannot_change_to_unrelated_domain():
    llm, http = Mock(), Mock()
    http.html.return_value = ("https://brand.example", '<script src="/app.js"></script>')
    http.rendered.return_value = ("https://other.example", "가온 운영 가온법인")
    with pytest.raises(LLMError, match="company_domain_mismatch"):
        AutomaticCompanyResearch(llm, http=http)._investigate(
            "가온", {"website": "https://brand.example", "source_url": "https://brand.example"}
        )
    llm.verify_company.assert_not_called()


def test_joint_official_redirect_can_render_new_host_without_rejecting_old_host():
    llm, http = Mock(), Mock()
    old, new = "https://old.example", "https://new.example"
    http.html.side_effect = [
        (new + "/about", '<script src="/app.js"></script>'),
        (new, "<p>가온 운영 가온법인</p>"),
    ]
    http.rendered.return_value = (
        new + "/about",
        '<p>가온 운영 가온법인</p><img alt="logo" src="/logo.png">',
    )
    llm.verify_company.return_value = {
        "source_url": new + "/about",
        "official_brand": "가온",
        "legal_name": "가온법인",
        "brand_excerpt": "가온 운영 가온법인",
        "legal_excerpt": "가온법인",
    }
    image = io.BytesIO()
    Image.new("RGB", (30, 20), "blue").save(image, "PNG")
    http.fetch.return_value = (new + "/logo.png", httpx.Response(200, content=image.getvalue()))
    llm.logo.return_value = True
    result, _ = AutomaticCompanyResearch(llm, http=http)._investigate(
        "가온", {"website": old, "source_url": old + "/about"}
    )
    assert result["website"] == new
    assert result["source_url"] == new + "/about"
    http.rendered.assert_called_once_with(new + "/about")


def test_empty_worker_volume_restores_expired_server_video_ids(tmp_path, monkeypatch):
    monkeypatch.setenv("RESEARCH_LLM_APPROVED", "true")
    remote, client, budget = Mock(), Mock(), Mock()
    budget.stats = {}

    def post(operation, payload):
        if operation == "refresh-videos":
            return {"video_ids": ["ABCDEFGHIJK"], "next_cursor": ""}
        return {"held": 1}

    remote.post.side_effect = post
    client.search.return_value.list.return_value.execute.return_value = {"items": []}
    client.videos.return_value.list.return_value.execute.return_value = {"items": []}
    job = {
        "id": "test",
        "lease_token": "lease",
        "options": {"days": 1, "min_views": 10000, "refresh_feed_version": 1},
    }
    with Store(tmp_path) as store, store.locked():
        assert run_automatic(remote, job, store, client, budget, lambda *args: None) == (
            "COMPLETE",
            "",
        )
        assert client.videos.return_value.list.call_args_list[0].kwargs["id"] == "ABCDEFGHIJK"
        transmitted = next(
            c.args[1]["result"]
            for c in remote.post.call_args_list
            if c.args[0] == "automatic-results"
        )
        assert transmitted["record"]["video_id"] == "ABCDEFGHIJK"
        assert transmitted["reason"] == "unavailable"
        assert budget.stats["llm_calls"] == 0


def test_refresh_feed_cursor_loop_is_rejected_without_llm_calls(tmp_path, monkeypatch):
    monkeypatch.setenv("RESEARCH_LLM_APPROVED", "true")
    remote, budget = Mock(), Mock()
    budget.stats = {}
    remote.post.return_value = {"video_ids": ["ABCDEFGHIJK"], "next_cursor": "ABCDEFGHIJK"}
    job = {
        "id": "test",
        "lease_token": "lease",
        "options": {"days": 1, "min_views": 10000, "refresh_feed_version": 1},
    }
    with Store(tmp_path) as store, pytest.raises(LLMError, match="invalid_refresh_feed"):
        run_automatic(remote, job, store, Mock(), budget, lambda *args: None)
    assert remote.post.call_count == 2


def test_free_transcript_failure_continues_without_daily_budget(tmp_path, monkeypatch):
    monkeypatch.setenv("RESEARCH_LLM_APPROVED", "true")
    monkeypatch.setenv(
        "RESEARCH_TRANSCRIPT_DAILY_CALLS", "0"
    )  # 삭제된 설정은 무료 경로를 막지 않는다.
    monkeypatch.setenv("RESEARCH_BROWSER", "false")
    client = Mock()
    client.commentThreads.return_value.list.return_value.execute.return_value = {"items": []}
    llm, remote, budget = Mock(), Mock(), Mock()
    llm.relations.return_value = []
    budget.stats = {}
    remote.post.return_value = {"held": 1}
    monkeypatch.setattr("automation.collector.automatic_worker.ResearchLLM", lambda *args: llm)
    from automation.collector.transcript_source import TranscriptUnavailable

    monkeypatch.setattr("automation.collector.transcript_source.time.sleep", lambda _: None)
    fetch = Mock(side_effect=TranscriptUnavailable("transcript_request_failed"))
    monkeypatch.setattr("automation.collector.automatic_worker.fetch_free_transcript", fetch)
    monkeypatch.setattr(
        "automation.collector.promotion_review.review_promotions",
        lambda *args: {"findings": [], "status": "UNRESOLVED"},
    )
    monkeypatch.setattr(
        "automation.collector.relationship_fallback.review_links",
        lambda *args: {"findings": [], "status": "UNRESOLVED"},
    )
    with Store(tmp_path) as store:
        run = store.new_run(utcnow() - timedelta(days=1), utcnow(), tmp_path / "exports")
        store.save_job(
            run["id"],
            {
                "key": "refresh:no-transcript",
                "done": False,
                "records": [
                    {**record(), "description": "오늘 영상 소개입니다."},
                    {**record(), "video_id": "LMNOPQRSTUV", "description": "다음 영상입니다."},
                ],
                "next_token": None,
                "index": 0,
            },
        )
        job = {
            "id": "job",
            "lease_token": "lease",
            "options": {"version": 1, "days": 1, "min_views": 1, "video_links_version": 2},
            "checkpoint": {"run_id": run["id"]},
        }
        assert run_automatic(remote, job, store, client, budget, lambda *args: None) == (
            "COMPLETE",
            "",
        )
        assert store.jobs(run["id"])[0]["done"] is True
    assert fetch.call_count == 2
    assert remote.post.call_count == 2
    assert {c.args[1]["result"]["record"]["video_id"] for c in remote.post.call_args_list} == {
        "ABCDEFGHIJK",
        "LMNOPQRSTUV",
    }


def test_brand_keywords_ride_with_results_and_relation_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("RESEARCH_LLM_APPROVED", "true")
    llm = Mock()
    llm.relations.return_value = [relation()]
    llm.last_keywords = {"브랜드a": ["선크림", "자외선 차단제"]}
    research = Mock()
    research.investigate.side_effect = LLMError("company_unidentified")
    monkeypatch.setattr("automation.collector.automatic_worker.ResearchLLM", lambda *args: llm)
    monkeypatch.setattr(
        "automation.collector.automatic_worker.AutomaticCompanyResearch",
        lambda *args, **kwargs: research,
    )
    remote, budget = Mock(), Mock()
    budget.stats = {}
    remote.post.return_value = {"held": 1}
    with Store(tmp_path) as store:
        for attempt in ("first", "cached"):
            run = store.new_run(utcnow() - timedelta(days=1), utcnow(), tmp_path / "exports")
            store.save_job(
                run["id"],
                {
                    "key": "refresh:" + attempt,
                    "done": False,
                    "records": [record()],
                    "next_token": None,
                    "index": 0,
                },
            )
            job = {
                "id": "job-" + attempt,
                "lease_token": "lease",
                "options": {"version": 1, "days": 1, "min_views": 1},
                "checkpoint": {"run_id": run["id"]},
            }
            run_automatic(remote, job, store, Mock(), budget, lambda *args: None)
            item = remote.post.call_args.args[1]["result"]["relations"][0]
            assert item["relation"] == relation()
            assert item["keywords"] == ["선크림", "자외선 차단제"]
            llm.last_keywords = {}
    # 두 번째 실행은 같은 원문의 관계 캐시와 키워드를 재사용하고 판정을 다시 부르지 않는다.
    assert llm.relations.call_count == 1
