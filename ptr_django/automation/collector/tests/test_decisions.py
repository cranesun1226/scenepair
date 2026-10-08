import json
from unittest.mock import Mock

import httpx
import pytest

from automation.collector.automatic_llm import LLMError
from automation.collector.decision_llm import DecisionLLM, validate_answers
from automation.collector.decision_review import full_evidence, review_decisions


def choice(name, value, values, confidence=0.99):
    return {
        "name": name,
        "type": "choice",
        "choice": value,
        "confidence": confidence,
        "probabilities": [{"value": v, "probability": 1.0 if v == value else 0.0} for v in values],
    }


def test_fixed_endpoint_independent_questions_and_usage():
    question = {"name": "disclosure", "type": "predicate", "instructions": "explicit ad only"}

    def handle(request):
        assert str(request.url) == "https://api.openai.com/v1/decisions"
        payload = json.loads(request.content)
        assert payload["model"] == "gpt-6-luna"
        assert "tools" not in payload and "store" not in payload
        return httpx.Response(
            200,
            json={
                "answers": [{"name": "disclosure", "type": "predicate", "probability": 0.7}],
                "usage": {"input_tokens": 50, "output_tokens": 0},
            },
        )

    reserve = Mock()
    llm = DecisionLLM(
        "synthetic-secret", reserve, httpx.Client(transport=httpx.MockTransport(handle))
    )
    assert llm.ask({"text": "source"}, [question])["disclosure"]["probability"] == 0.7
    assert llm.calls[0]["usage"]["input_tokens"] == 50
    reserve.assert_called_once_with(False)


@pytest.mark.parametrize(
    "answers",
    [
        [],
        [{"name": "other", "type": "predicate", "probability": 1}],
        [{"name": "a", "type": "predicate", "probability": float("nan")}],
        [{"name": "a", "type": "predicate", "probability": True}],
        [{"name": "a", "type": "predicate", "probability": 1.1}],
        [{"name": "a", "type": "choice", "choice": "x"}],
    ],
)
def test_malformed_answers_are_not_decisions(answers):
    with pytest.raises((ValueError, KeyError)):
        validate_answers({"answers": answers}, [{"name": "a", "type": "predicate"}])


def test_api_failure_does_not_leak_or_automatically_retry():
    handler = Mock(return_value=httpx.Response(429, text="synthetic-secret"))
    llm = DecisionLLM(
        "synthetic-secret", Mock(), httpx.Client(transport=httpx.MockTransport(handler))
    )
    with pytest.raises(LLMError, match="^decision_request_failed$"):
        llm.ask("source", [{"name": "a", "type": "predicate"}])
    assert handler.call_count == 1
    assert "synthetic-secret" not in str(llm.calls)


def row():
    return {"video_id": "abcdefghijk", "description": "브랜드A와 협업하여 만든 유료 광고입니다."}


def proposal():
    text = row()["description"]
    return {
        "brand": "브랜드A",
        "source_id": "description:0:1",
        "target_excerpt": text,
        "disclosure_source_id": "description:0:1",
        "disclosure_excerpt": text,
        "bridge_source_id": "description:0:1",
        "bridge_excerpt": text,
        "link_basis": "DIRECT",
    }


def fake_decisions(confidence=0.99):
    decisions = Mock()
    decisions.ask.return_value = {
        "disclosure": {"name": "disclosure", "type": "predicate", "probability": 0.1},
        "window:0": {"name": "window:0", "type": "predicate", "probability": 0.1},
    }
    decisions.classify.return_value = {
        "relation:0": choice(
            "relation:0", "ADVERTISEMENT", ["ADVERTISEMENT", "UNRESOLVED"], confidence
        ),
        "payment:0": choice("payment:0", "UNSPECIFIED", ["UNSPECIFIED", "CASH_EXPLICIT"]),
    }
    return decisions


def test_low_screen_does_not_skip_brand_extraction_or_infer_cash():
    responses = Mock()
    responses.candidates.return_value = []
    responses.ask.return_value = ({"candidates": [proposal()]}, set())
    result = review_decisions(responses, fake_decisions(), row())
    assert result["findings"][0]["brand"] == "브랜드A"
    assert result["findings"][0]["compensation"] == "UNSPECIFIED"
    assert result["shadow_only"] is True
    assert "verification" not in result["findings"][0]
    responses.ask.assert_called_once()


def test_uncertain_explicit_ad_runs_existing_model_fallback(monkeypatch):
    responses = Mock()
    responses.candidates.return_value = []
    responses.ask.return_value = ({"candidates": [proposal()]}, set())
    fallback = Mock(return_value={"findings": [], "status": "UNRESOLVED"})
    monkeypatch.setattr("automation.collector.video_evidence_link.review_links", fallback)
    result = review_decisions(responses, fake_decisions(0.88), row())
    assert result["routing"] == "RESPONSES_FALLBACK"
    assert len(result["unresolved_links"]) == 1
    fallback.assert_called_once()


def test_decision_cannot_promote_nonexistent_ad_disclosure():
    record = {**row(), "description": "브랜드A 제품을 소개합니다."}
    candidate = {
        key: (record["description"] if key.endswith("excerpt") else value)
        for key, value in proposal().items()
    }
    responses = Mock()
    responses.candidates.return_value = []
    responses.ask.return_value = ({"candidates": [candidate]}, set())
    result = review_decisions(responses, fake_decisions(), record)
    assert result["findings"] == []
    assert result["unresolved_links"][0]["reason"] == "decision_source_proof_rejected"


def test_cross_video_native_source_rejected_and_contacts_redacted():
    with pytest.raises(ValueError, match="transcript_video_mismatch"):
        full_evidence(row(), "YouTube transcript\nVideo ID: other\n\n[1:00] 광고")
    data, _ = full_evidence({**row(), "description": "문의 secret@example.test"})
    assert "secret@example.test" not in str(data)


def test_distant_native_target_and_disclosure_preserved_in_full_input():
    transcript = (
        "YouTube transcript\nVideo ID: abcdefghijk\n\n[0:00] 브랜드A와 협업\n"
        + "[1:00] 일상 이야기\n" * 300
        + "[20:00] 이 영상은 유료 광고를 포함합니다."
    )
    data, windows = full_evidence(row(), transcript)
    assert "[0:00] 브랜드A" in data["documents"][1]["text"]
    assert "[20:00] 이 영상은 유료 광고" in data["documents"][1]["text"]
    assert windows[-1]["end_time"] == "20:00"


def test_choice_conflicts_with_distribution_rejected():
    answer = choice("a", "ADVERTISEMENT", ["ADVERTISEMENT", "UNRESOLVED"])
    answer["probabilities"][0]["probability"] = 0.01
    answer["probabilities"][1]["probability"] = 0.99
    with pytest.raises(ValueError, match="contradictory_decision_choice"):
        validate_answers(
            {"answers": [answer]},
            [
                {
                    "name": "a",
                    "type": "choice",
                    "choices": [{"value": "ADVERTISEMENT"}, {"value": "UNRESOLVED"}],
                }
            ],
        )


def test_oversize_line_is_recorded_as_extraction_gap():
    data, windows = full_evidence({**row(), "description": "일반 문장" * 1000})
    assert windows == []
    assert data["extraction_oversize_lines"] == 1


def test_classification_failure_preserves_grounded_candidates():
    responses = Mock()
    responses.candidates.return_value = []
    responses.ask.return_value = ({"candidates": [proposal()]}, set())
    decisions = fake_decisions()
    decisions.classify.side_effect = LLMError("decision_request_failed")
    result = review_decisions(responses, decisions, row())
    assert result["classification_failed"] is True
    assert result["unresolved_links"][0]["brand"] == "브랜드A"
    assert result["unresolved_links"][0]["target_excerpt"] == row()["description"]


def test_explicit_joint_disclosure_overrides_uncertainty_without_cash_claim():
    record = {
        **row(),
        "description": "해당 영상은 '브랜드A'의 협찬과 '브랜드B'의 지원을 받아 제작된 유료 광고 영상입니다.",
    }
    candidate = {
        key: (record["description"] if key.endswith("excerpt") else value)
        for key, value in proposal().items()
    }
    responses = Mock()
    responses.candidates.return_value = []
    responses.ask.return_value = ({"candidates": [candidate]}, set())
    decisions = fake_decisions(0.59)
    decisions.classify.return_value["payment:0"]["confidence"] = 0.7
    result = review_decisions(responses, decisions, record)
    assert result["findings"][0]["reason"] == "explicit_brand_disclosure"
    assert result["findings"][0]["compensation"] == "UNSPECIFIED"
    assert result["findings"][0]["payment_unconfirmed"] is True
    responses.ask.assert_called_once()


def test_metadata_fast_path_does_not_send_full_native_to_decisions():
    record = {**row(), "description": "#광고 #브랜드A"}
    responses = Mock()
    responses.candidates.return_value = [
        {
            "brand": "브랜드A",
            "product": "",
            "kind": "UNKNOWN",
            "source_field": "description",
            "excerpt": record["description"],
        }
    ]
    decisions = fake_decisions()
    transcript = "YouTube transcript\nVideo ID: abcdefghijk\n\n[0:00] 긴 자막 이야기"
    result = review_decisions(responses, decisions, record, transcript)
    assert result["metadata_fast_path"] is True
    assert result["findings"][0]["brand"] == "브랜드A"
    assert decisions.classify.call_args.args[0]["documents"] == [
        {"source": "description", "text": "#광고 #브랜드A"}
    ]
    decisions.ask.assert_not_called()
    responses.ask.assert_not_called()


def test_disclosure_reselected_from_later_segment_and_counterchecked():
    from automation.collector.decision_review import classify_candidates
    from automation.video_evidence import retrieve_evidence

    record = {
        **row(),
        "description": "브랜드A 할인 안내\n브랜드A와 홍보 협업\n이 영상은 유료 광고를 포함합니다.",
    }
    bundle = retrieve_evidence(record)
    key = bundle["chunks"][0]["id"]
    bad = {
        **proposal(),
        "source_id": key,
        "disclosure_source_id": key,
        "bridge_source_id": key,
        "target_excerpt": "브랜드A 할인 안내",
        "disclosure_excerpt": "브랜드A 할인 안내",
        "bridge_excerpt": "브랜드A와 홍보 협업",
        "link_basis": "EXPLICIT_SCOPE",
    }
    fixed = {**bad, "disclosure_excerpt": "이 영상은 유료 광고를 포함합니다."}
    responses = Mock()
    responses.ask.side_effect = [
        ({"candidates": [fixed]}, set()),
        ({"checks": [{"index": 0, "verdict": "SUPPORTED", "reason": "명시적 홍보 범위"}]}, set()),
    ]
    result = classify_candidates(responses, fake_decisions(), record, "", {}, bundle, [bad], [], {})
    assert result["findings"][0]["reason"] == "disclosure_reselected"
    assert result["findings"][0]["compensation"] == "UNSPECIFIED"
    assert not result["unresolved_links"]
    assert responses.ask.call_count == 2


def test_reselection_cannot_invent_brand_or_skip_countercheck():
    from automation.collector.decision_review import repair_candidates
    from automation.video_evidence import retrieve_evidence

    responses = Mock()
    responses.ask.return_value = ({"candidates": [{**proposal(), "brand": "새로운브랜드"}]}, set())
    recovered, _ = repair_candidates(responses, retrieve_evidence(row()), [proposal()])
    assert recovered == []


@pytest.mark.parametrize(
    "text,expected",
    [
        ("42:22 새로운브랜드 PPL", True),
        ("두 번째 광고 하나 듣고 이어갈게요", True),
        ("요즘 광고 산업이 어렵습니다", False),
        ("광고 문의 연락처", False),
        ("새로운브랜드 할인 쿠폰", False),
    ],
)
def test_disclosure_patterns_are_not_general_commercial_mentions(text, expected):
    from automation.video_evidence import has_disclosure

    assert has_disclosure(text) is expected


def test_repair_windows_are_internal_and_not_sent_to_initial_extraction():
    responses = Mock()
    responses.candidates.return_value = []
    responses.ask.return_value = ({"candidates": [proposal()]}, set())
    review_decisions(responses, fake_decisions(), row())
    assert "repair_windows" not in responses.ask.call_args.args[1]


def test_model_bundle_bounds_long_sources_without_copying_repair_corpus():
    from automation.collector.decision_review import model_bundle

    bundle = {
        "chunks": [{"id": str(i), "text": "x" * 2400} for i in range(28)],
        "repair_windows": ["x" * 150000],
    }
    data = model_bundle(bundle)
    assert "repair_windows" not in data
    assert sum(len(c["text"]) for c in data["chunks"]) <= 40000


@pytest.mark.parametrize(
    "text", ["가온 소개입니다. 이 영상은 광고를 포함하지 않습니다.", "가온 PPL은 아닙니다."]
)
def test_clipped_negative_plain_ad_and_ppl_cannot_become_ad(text):
    from automation.video_evidence import ground_review

    chunk = {"id": "source", "video_id": "abcdefghijk", "text": text, "source": "description"}
    excerpt = "이 영상은 광고를 포함" if "영상" in text else "가온 PPL"
    finding = {
        "brand": "가온",
        "source_id": "source",
        "target_excerpt": "가온",
        "disclosure_source_id": "source",
        "disclosure_excerpt": excerpt,
        "bridge_source_id": "source",
        "bridge_excerpt": "가온",
        "link_basis": "DIRECT",
        "relation": "ADVERTISEMENT",
    }
    with pytest.raises(ValueError):
        ground_review(
            {
                "video_id": "abcdefghijk",
                "chunks": [chunk],
                "transcript_available": False,
                "retrieval_truncated": False,
            },
            {"findings": [finding]},
        )


def test_direct_paid_disclosure_corrects_product_target_quote_without_new_names():
    from automation.collector.decision_review import explicit_candidate
    from automation.video_evidence import retrieve_evidence

    record = {
        **row(),
        "description": "이 영상은 '브랜드A'의 유료광고를 포함하고 있습니다\n제품X 소개",
    }
    bundle = retrieve_evidence(record)
    key = bundle["chunks"][0]["id"]
    candidate = {
        **proposal(),
        "source_id": key,
        "target_excerpt": "제품X 소개",
        "disclosure_source_id": key,
        "disclosure_excerpt": "이 영상은 '브랜드A'의 유료광고를 포함하고 있습니다",
        "bridge_source_id": key,
    }
    fixed = explicit_candidate(bundle, candidate)
    assert fixed["brand"] == "브랜드A"
    assert "브랜드A" in fixed["target_excerpt"]
    assert fixed["link_basis"] == "DIRECT"


def test_ad_segment_with_split_caption_timestamps_is_detected():
    from automation.video_evidence import has_disclosure

    assert has_disclosure("[67:02] 광고 하나\n[67:04] 듣고 이야기를 이어갑니다")


def test_model_view_cap_updates_persisted_retrieval_metadata():
    from automation.collector.decision_review import model_bundle

    bundle = {
        "chunks": [{"id": str(i), "text": "x" * 3000} for i in range(20)],
        "retrieval_truncated": False,
    }
    model_bundle(bundle)
    assert bundle["retrieval_truncated"] is True
    assert len(bundle["model_views"][0]["chunk_ids"]) == 13
