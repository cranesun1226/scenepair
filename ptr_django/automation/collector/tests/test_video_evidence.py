import pytest

from automation.automatic_contract import relationship_attributes, validate_relations
from automation.collector.automatic_llm import grounded_relation
from automation.collector.tests.test_automatic import record, relation
from automation.collector.video_evidence import ground_review, retrieve_evidence


def test_ad_is_not_cash_and_adjacent_hashtag_is_grounded():
    text = "#브랜드A #광고 #캠페인"
    assert validate_relations({**record(), "description": text}, [{**relation(), "excerpt": text}])
    assert relationship_attributes("PAID")["compensation"] == "UNSPECIFIED"


def test_discount_does_not_prove_commission():
    text = "브랜드A 구매 링크 할인 30%"
    item = {**relation(), "kind": "AFFILIATE", "excerpt": text}
    assert grounded_relation({**record(), "description": text}, item)["kind"] == "UNKNOWN"


def test_transcript_identity_and_source_integrity():
    video = record()
    with pytest.raises(ValueError):
        retrieve_evidence(video, "YouTube transcript\nVideo ID: OTHER\n\n[0:00] 광고")
    bundle = retrieve_evidence({**video, "description": "브랜드A 광고 문의 x@example.com"})
    assert "x@example.com" not in str(bundle)
    with pytest.raises(ValueError):
        ground_review(
            bundle,
            {
                "findings": [
                    {"brand": "브랜드A", "source_id": "invented", "relation": "ADVERTISEMENT"}
                ]
            },
        )
    result = ground_review(bundle, {"findings": []})
    assert result["status"] == "UNRESOLVED"
    assert result["human_qa"] == "UNREVIEWED"


def test_rag_retains_time_and_bounds():
    text = "YouTube transcript\nVideo ID: ABCDEFGHIJK\nCaptions: auto-generated\n\n[0:00] 시작\n[0:01] 브랜드A 광고입니다\n[0:02] 끝"
    bundle = retrieve_evidence(record(), text)
    chunk = next(c for c in bundle["chunks"] if c["source"] == "native_transcript")
    assert chunk["start_time"] == "0:00"
    assert chunk["auto_generated"]
    assert bundle["absence_is_not_negative"]


def test_compound_sponsors_share_explicit_ad_disclosure():
    text = "'브랜드A'의 협찬과 '브랜드B'의 지원을 받아 제작된 유료 광고 영상입니다."
    for brand in ["브랜드A", "브랜드B"]:
        assert validate_relations(
            {**record(), "description": text}, [{**relation(), "brand": brand, "excerpt": text}]
        )


@pytest.mark.parametrize(
    "text",
    [
        "브랜드A에서 수수료를 받지 않습니다",
        "브랜드A 제품 소개. 브랜드B 링크로 구매하면 수수료를 받습니다",
    ],
)
def test_affiliate_denial_and_other_brand(text):
    item = {**relation(), "kind": "AFFILIATE", "excerpt": text}
    assert grounded_relation({**record(), "description": text}, item)["kind"] == "UNKNOWN"


def test_oversized_evidence_is_incomplete():
    bundle = retrieve_evidence({**record(), "description": "광고" + "가" * 3001})
    assert bundle["retrieval_truncated"]
    assert bundle["oversize_chunks_skipped"] == 1


@pytest.mark.parametrize(
    "text",
    [
        "브랜드A 제품 소개이며 브랜드B 링크로 구매하면 수수료를 받습니다",
        "브랜드A 링크로 구매하면 수수료를 지급하지 않습니다",
        "브랜드A 링크로 구매하면 수수료를 제공받은 것은 아닙니다",
    ],
)
def test_affiliate_subject_and_extended_denials(text):
    item = {**relation(), "kind": "AFFILIATE", "excerpt": text}
    assert grounded_relation({**record(), "description": text}, item)["kind"] == "UNKNOWN"


@pytest.mark.parametrize(
    "text",
    [
        "브랜드A 파트너스 활동의 일환으로 일정액의 수수료를 제공받습니다",
        "브랜드A 링크로 구매하면 수수료를 받습니다",
    ],
)
def test_explicit_affiliate_still_supported(text):
    item = {**relation(), "kind": "AFFILIATE", "excerpt": text}
    assert grounded_relation({**record(), "description": text}, item)["kind"] == "AFFILIATE"
