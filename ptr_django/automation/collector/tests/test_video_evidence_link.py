from unittest.mock import Mock

import pytest

from automation.collector.video_evidence import ground_review, resolve_excerpt, retrieve_evidence
from automation.collector.video_evidence_link import review_links


def bundle():
    return {
        "video_id": "ABCDEFGHIJK",
        "transcript_available": True,
        "retrieval_truncated": False,
        "chunks": [
            {
                "id": "a",
                "video_id": "ABCDEFGHIJK",
                "text": "가온 게임을 만든 개발자와 홍보 협업을 진행했습니다.",
            },
            {"id": "b", "video_id": "ABCDEFGHIJK", "text": "이 영상은 유료 홍보 콘텐츠입니다."},
        ],
    }


def proposal():
    return {
        "brand": "가온",
        "source_id": "a",
        "relation": "ADVERTISEMENT",
        "reason": "협업 범위 연결",
        "target_excerpt": "가온 게임",
        "disclosure_source_id": "b",
        "disclosure_excerpt": "이 영상은 유료 홍보 콘텐츠입니다.",
        "bridge_source_id": "a",
        "bridge_excerpt": "가온 게임을 만든 개발자와 홍보 협업을 진행했습니다.",
        "link_basis": "EXPLICIT_SCOPE",
    }


def test_distant_sources_kept_separately_without_cash_claim():
    result = ground_review(bundle(), {"findings": [proposal()]})
    item = result["findings"][0]
    assert item["link_evidence"]["target"]["source"]["id"] == "a"
    assert item["link_evidence"]["disclosure"]["source"]["id"] == "b"
    assert item["compensation"] == "UNSPECIFIED"


@pytest.mark.parametrize(
    "change",
    [
        {"bridge_excerpt": "창작한 연결 문장"},
        {"disclosure_source_id": "other"},
        {"target_excerpt": "홍보 협업"},
        {"link_basis": "NONE"},
    ],
)
def test_fabricated_or_unlinked_proof_rejected(change):
    with pytest.raises(ValueError):
        ground_review(bundle(), {"findings": [{**proposal(), **change}]})


def test_cross_video_chunk_rejected():
    data = bundle()
    data["chunks"][1]["video_id"] = "other"
    with pytest.raises(ValueError):
        ground_review(data, {"findings": [proposal()]})


def test_late_disclosure_survives_retrieval_budget():
    text = "YouTube transcript\nVideo ID: ABCDEFGHIJK\n\n"
    lines = [
        f"[{i}:00] 할인 이야기" if i % 30 == 0 else f"[{i}:01] 일반 이야기" for i in range(100)
    ]
    lines.append("[100:00] 이 영상은 유료 홍보 콘텐츠입니다.")
    data = retrieve_evidence(
        {"video_id": "ABCDEFGHIJK", "description": "가온 홍보 협업"},
        text + "\n".join(lines),
        limit=2,
    )
    assert any("유료 홍보 콘텐츠" in c["text"] for c in data["chunks"])
    assert data["retrieval_truncated"]


def test_ambiguous_target_preserved_without_acceptance():
    llm = Mock()
    llm.ask.side_effect = [
        ({"findings": [proposal()]}, set()),
        ({"checks": [{"index": 0, "verdict": "AMBIGUOUS", "reason": "여러 대상"}]}, set()),
    ]
    result = review_links(llm, bundle())
    assert result["status"] == "UNRESOLVED"
    assert not result["findings"]
    assert len(result["unresolved_links"]) == 1


def test_verifier_must_cover_every_link():
    llm = Mock()
    llm.ask.side_effect = [({"findings": [proposal()]}, set()), ({"checks": []}, set())]
    result = review_links(llm, bundle())
    assert result["verification_failed"]
    assert result["status"] == "UNRESOLVED"
    assert result["unresolved_links"][0]["link_evidence"]["target"]["excerpt"] == "가온 게임"


def test_clipped_negative_disclosure_rejected():
    data = bundle()
    data["chunks"][1]["text"] = "이 영상은 유료 홍보가 아닙니다."
    item = {**proposal(), "disclosure_excerpt": "이 영상은 유료 홍보"}
    with pytest.raises(ValueError):
        ground_review(data, {"findings": [item]})


def test_invalid_peer_does_not_discard_valid_link():
    llm = Mock()
    llm.ask.side_effect = [
        ({"findings": [{**proposal(), "source_id": "invented"}, proposal()]}, set()),
        ({"checks": [{"index": 0, "verdict": "SUPPORTED", "reason": "연결 확인"}]}, set()),
    ]
    result = review_links(llm, bundle())
    assert len(result["findings"]) == 1
    assert len(result["rejected_links"]) == 1


def test_whitespace_and_timestamp_normalization_keeps_original_quote():
    text = "[0:00] 가온 게임을 만든 개발자와\n[0:01] 홍보 협업을 진행했습니다."
    quote = resolve_excerpt(text, "가온 게임을 만든 개발자와 홍보 협업을 진행했습니다.")
    assert "[0:01]" in quote
    assert quote in text
    with pytest.raises(ValueError):
        resolve_excerpt(text, "가온 게임에 광고비를 지급했습니다.")


def test_negative_disclosure_across_caption_lines_rejected():
    data = bundle()
    data["chunks"][1]["text"] = "[0:00] 가온의 유료 광고\n[0:01] 가 아닙니다"
    item = {**proposal(), "disclosure_excerpt": "가온의 유료 광고"}
    with pytest.raises(ValueError):
        ground_review(data, {"findings": [item]})


def test_supported_unknown_remains_unresolved():
    llm = Mock()
    llm.ask.side_effect = [
        ({"findings": [{**proposal(), "relation": "UNRESOLVED", "link_basis": "NONE"}]}, set()),
        ({"checks": [{"index": 0, "verdict": "SUPPORTED", "reason": "불명확함에 동의"}]}, set()),
    ]
    result = review_links(llm, bundle())
    assert result["status"] == "UNRESOLVED"
    assert not result["findings"]
    assert result["unresolved_links"][0]["relation"] == "UNRESOLVED"
