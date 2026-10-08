from unittest.mock import Mock

import httpx
import pytest

from automation.automatic_contract import validate_relations
from automation.collector.relationship_fallback import refine_relationships
from automation.collector.research_store import stamp
from automation.collector.tests.test_automatic import record, relation
from automation.collector.transcript_source import TranscriptUnavailable, fetch_transcript
from automation.collector.video_evidence_link import review_links
from automation.video_evidence import retrieve_evidence
from automation.video_link_contract import checked_link


def test_compound_ad_subjects_are_both_advertisements():
    text = "'브랜드A'의 협찬과 '브랜드B'의 지원을 받아 제작된 유료 광고 영상입니다."
    data = retrieve_evidence({**record(), "description": text})
    chunk = data["chunks"][0]["id"]
    finding = {
        "brand": "브랜드B",
        "source_id": chunk,
        "relation": "SUPPORT",
        "reason": "지원",
        "target_excerpt": "'브랜드B'의 지원",
        "disclosure_source_id": chunk,
        "disclosure_excerpt": text,
        "bridge_source_id": chunk,
        "bridge_excerpt": text,
        "link_basis": "DIRECT",
    }
    llm = Mock()
    llm.ask.side_effect = [
        ({"findings": [finding]}, set()),
        ({"checks": [{"index": 0, "verdict": "SUPPORTED", "reason": "공동 광고"}]}, set()),
    ]
    assert review_links(llm, data)["findings"][0]["relation"] == "ADVERTISEMENT"


def test_quote_repair_is_bounded_and_revalidated():
    text = "브랜드A의 유료 광고입니다."
    data = retrieve_evidence({**record(), "description": text})
    chunk = data["chunks"][0]["id"]
    finding = {
        "brand": "브랜드A",
        "source_id": chunk,
        "relation": "ADVERTISEMENT",
        "reason": "광고",
        "target_excerpt": "브랜드A",
        "disclosure_source_id": chunk,
        "disclosure_excerpt": text,
        "bridge_source_id": chunk,
        "bridge_excerpt": text,
        "link_basis": "DIRECT",
    }
    llm = Mock()
    llm.ask.side_effect = [
        ({"findings": [{**finding, "bridge_excerpt": "없는 문장"}]}, set()),
        ({"findings": [finding]}, set()),
        ({"checks": [{"index": 0, "verdict": "SUPPORTED", "reason": "확인"}]}, set()),
    ]
    assert review_links(llm, data)["findings"][0]["brand"] == "브랜드A"
    assert llm.ask.call_count == 3


def test_transcript_api_native_only_and_fixed_host():
    requests = []

    def handle(request):
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "lang": "ko",
                "content": [{"text": "브랜드A의 유료 광고입니다.", "offset": 1000}],
            },
        )

    reserve = Mock()
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        source = fetch_transcript(record(), "synthetic", reserve, client)
    assert source["video_id"] == record()["video_id"]
    assert "[0:01]" in source["text"]
    assert requests[0].url.host == "api.supadata.ai"
    assert requests[0].url.params["mode"] == "native"
    reserve.assert_called_once()


def test_transcript_failure_is_safe_and_existing_paid_skips_fallback():
    with pytest.raises(TranscriptUnavailable, match="not_configured"):
        fetch_transcript(record(), "", Mock())
    llm = Mock()
    fetch = Mock()
    assert refine_relationships(record(), [relation()], llm, fetch)[1]["status"] == "not_needed"
    llm.ask.assert_not_called()
    fetch.assert_not_called()


def test_ad_link_requires_exact_current_source_and_cannot_be_paid():
    video = {**record(), "description": "브랜드A 광고 협업"}
    transcript = (
        "YouTube transcript\nVideo ID: ABCDEFGHIJK\n\n[0:01] 이 영상은 유료 홍보 콘텐츠입니다."
    )
    video["transcript_source"] = {
        "provider": "native_export",
        "video_id": video["video_id"],
        "checked_at": stamp(),
        "text": transcript,
    }
    data = retrieve_evidence(video, transcript)
    a = next(c["id"] for c in data["chunks"] if c["source"] == "description")
    b = next(c["id"] for c in data["chunks"] if c["source"] == "native_transcript")
    finding = {
        "brand": "브랜드A",
        "source_id": a,
        "relation": "ADVERTISEMENT",
        "reason": "연결",
        "target_excerpt": "브랜드A",
        "disclosure_source_id": b,
        "disclosure_excerpt": "이 영상은 유료 홍보 콘텐츠입니다.",
        "bridge_source_id": a,
        "bridge_excerpt": "브랜드A 광고 협업",
        "link_basis": "EXPLICIT_SCOPE",
        "verification": {"verdict": "SUPPORTED"},
    }
    video["video_links"] = [finding]
    _, excerpt = checked_link(video, 0)
    link = {**relation(), "kind": "AD_LINK", "source_field": "video_link:0", "excerpt": excerpt}
    assert validate_relations(video, [link])
    with pytest.raises(ValueError):
        validate_relations(video, [{**link, "kind": "PAID"}])
    video["transcript_source"]["video_id"] = "OTHER"
    with pytest.raises(ValueError):
        validate_relations(video, [link])


def test_worker_link_candidate_reaches_company_and_logo_research(tmp_path, monkeypatch):
    from automation.collector.automatic_worker import run_automatic
    from automation.collector.research_store import Store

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
                    "title": "한국어 게임",
                    "description": "브랜드A 홍보 협업",
                    "publishedAt": stamp(),
                },
                "paidProductPlacementDetails": {"hasPaidProductPlacement": True},
                "statistics": {"viewCount": "20000"},
            }
        ]
    }
    monkeypatch.setenv("RESEARCH_LLM_APPROVED", "true")
    monkeypatch.setattr("automation.collector.automatic_worker.supplement", lambda *args: ([], []))
    monkeypatch.setattr(
        "automation.collector.automatic_worker.ResearchLLM.relations",
        lambda self, value: [{**relation(), "kind": "UNKNOWN", "excerpt": value["description"]}],
    )

    def refine(video, relations, llm, fetch, *, infer_promotions=False):
        text = (
            "YouTube transcript\nVideo ID: ABCDEFGHIJK\n\n[0:01] 이 영상은 유료 홍보 콘텐츠입니다."
        )
        video["transcript_source"] = {
            "provider": "native_export",
            "video_id": video["video_id"],
            "checked_at": stamp(),
            "text": text,
        }
        data = retrieve_evidence(video, text)
        a = next(c["id"] for c in data["chunks"] if c["source"] == "description")
        b = next(c["id"] for c in data["chunks"] if c["source"] == "native_transcript")
        video["video_links"] = [
            {
                "brand": "브랜드A",
                "source_id": a,
                "relation": "ADVERTISEMENT",
                "reason": "연결",
                "target_excerpt": "브랜드A",
                "disclosure_source_id": b,
                "disclosure_excerpt": "이 영상은 유료 홍보 콘텐츠입니다.",
                "bridge_source_id": a,
                "bridge_excerpt": "브랜드A 홍보 협업",
                "link_basis": "EXPLICIT_SCOPE",
                "verification": {"verdict": "SUPPORTED"},
            }
        ]
        _, excerpt = checked_link(video, 0)
        return [
            {**relation(), "kind": "AD_LINK", "source_field": "video_link:0", "excerpt": excerpt}
        ], {"status": "REVIEW_PROPOSAL"}

    monkeypatch.setattr("automation.collector.automatic_worker.refine_relationships", refine)
    researcher = Mock()
    researcher.investigate.return_value = (
        {
            "legal_name": "법인A",
            "website": "https://brand.example",
            "source_url": "https://brand.example",
            "brand_excerpt": "브랜드A",
            "legal_excerpt": "법인A",
        },
        b"synthetic-logo",
    )
    monkeypatch.setattr(
        "automation.collector.automatic_worker.AutomaticCompanyResearch",
        lambda *args, **kwargs: researcher,
    )
    job = {
        "id": "test",
        "lease_token": "lease",
        "options": {"days": 1, "min_views": 10000, "video_links_version": 1},
    }
    with Store(tmp_path) as store:
        assert (
            run_automatic(remote, job, store, client, budget, lambda *args: None)[0] == "COMPLETE"
        )
    researcher.investigate.assert_called_once()
    result = next(
        call.args[1]["result"]
        for call in remote.post.call_args_list
        if call.args[0] == "automatic-results"
    )
    assert result["relations"][0]["relation"]["kind"] == "AD_LINK"
    assert result["relations"][0]["company"]["legal_name"] == "법인A"
    assert result["relations"][0]["logo_base64"]
    assert result["reason"] == ""


def test_free_transcript_same_video_korean_and_timestamps():
    from automation.collector.transcript_source import fetch_free_transcript

    api = Mock()
    api.fetch.return_value.video_id = record()["video_id"]
    api.fetch.return_value.language_code = "ko"
    api.fetch.return_value.to_raw_data.return_value = [
        {"text": "브랜드A 광고입니다", "start": 61.5}
    ]
    reserve = Mock()
    result = fetch_free_transcript(record(), reserve, api=api)
    assert result["provider"] == "youtube_native"
    assert "[1:01] 브랜드A 광고입니다" in result["text"]
    reserve.assert_called_once_with()
    api.fetch.assert_called_once_with(record()["video_id"], languages=["ko"])


@pytest.mark.parametrize("language,video", [("en", None), ("ko", "abcdefghijk")])
def test_free_transcript_rejects_other_source(language, video):
    from automation.collector.transcript_source import fetch_free_transcript

    api = Mock()
    api.fetch.return_value.video_id = video or record()["video_id"]
    api.fetch.return_value.language_code = language
    with pytest.raises(TranscriptUnavailable, match="invalid_transcript_source"):
        fetch_free_transcript(record(), lambda: None, api=api)


def test_free_transcript_ip_block_does_not_call_paid_provider():
    from youtube_transcript_api._errors import RequestBlocked

    from automation.collector.transcript_source import fetch_free_transcript

    api = Mock()
    api.fetch.side_effect = RequestBlocked(record()["video_id"])
    with pytest.raises(TranscriptUnavailable, match="transcript_ip_blocked"):
        fetch_free_transcript(record(), lambda: None, api=api)
    assert api.fetch.call_count == 1


def test_free_transcript_process_timeout_is_held(monkeypatch):
    import subprocess

    from automation.collector.transcript_source import fetch_free_transcript

    monkeypatch.setenv("RESEARCH_OPENAI_API_KEY", "synthetic-secret")
    run = Mock(side_effect=subprocess.TimeoutExpired("synthetic", 65))
    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(TranscriptUnavailable, match="transcript_deadline"):
        fetch_free_transcript(record(), lambda: None)
    assert run.call_args.kwargs["timeout"] == 65
    assert "RESEARCH_OPENAI_API_KEY" not in run.call_args.kwargs["env"]
