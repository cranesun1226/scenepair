import json
from pathlib import Path

import pytest

from automation.collector.research_detector import suggestions
from automation.ppl_policy import POLICY_VERSION, classify


@pytest.mark.parametrize(
    "record", json.loads((Path(__file__).resolve().parents[2] / "ppl_samples.json").read_text())
)
def test_actual_random_ten(record):
    assert classify(record)["allowed"] is record["expected"], record["video_id"]


@pytest.mark.parametrize(
    "title,description,expected",
    [
        ("#유료광고", "", True),
        ("[유료광고] 메이크업", "비알머드 제품", True),
        ("제품 리뷰", "이 영상은 브랜드A의 유료광고를 포함합니다", True),
        ("제품 리뷰", "브랜드A에서 광고비를 지원받아 제작했습니다", True),
        ("", "This video contains a paid sponsorship with Nike.", True),
        ("유료광고 사례 분석", "광고 사례를 소개합니다", False),
        ("브랜드A의 유료광고를 포함하는 영상 사례 분석", "", False),
        ("#유료광고 표시 방법 설명", "", False),
        ("#유료광고 논란 뉴스", "", False),
        ("#유료광고", "본 영상은 유료광고를 포함하고 있지 않음", False),
        ("유튜브 게임 광고 모음", "유료 광고 목적으로 촬영한 것 아닙니다", False),
        ("제품", "광고 문의 / 유료 광고 문의", False),
        ("#광고 #협찬", "", False),
        ("#유료광고", "쿠팡파트너스 활동으로 수수료를 제공받습니다", False),
        ("#유료광고", "네이버 쇼핑커넥트 판매 발생 시 수수료", False),
        ("#유료광고", "브랜드A로부터 제품을 무상 제공받음", False),
        ("", "브랜드A로부터 제품을 제공받았습니다", False),
        ("", "sponsored by Nike", False),
        ("", "저희가 운영하는 브랜드A의 유료광고 포함", False),
        ("", "브랜드A의 유료광고 포함\n쿠팡파트너스 수수료", True),
        ("", "paid partnership with Nike\naffiliate links / commission", True),
        ("", "브랜드A의 유료광고 포함\n브랜드B로부터 제품을 제공받음", True),
        ("", "유료광고라는 단어가 유행이다", False),
    ],
)
def test_positive_own_disclosure_only(title, description, expected):
    result = classify({"title": title, "description": description, "paid_promotion": True})
    assert result["allowed"] is expected
    for proof in result["disclosures"]:
        value = title if proof["source_field"] == "title" else description
        assert value[proof["offset"] :].startswith(proof["excerpt"])


def test_independent_relations_and_no_inference_from_product_names():
    result = classify(
        {
            "title": "게임명 브랜드X 리뷰",
            "description": "브랜드A의 유료광고 포함\n브랜드B의 유료광고 포함\n브랜드C로부터 제품을 제공받음",
        }
    )
    assert {p["brand"] for p in result["disclosures"]} == {"브랜드A", "브랜드B"}
    result = classify({"title": "#유료광고 리니지M 리뷰", "description": ""})
    assert result["disclosures"][0]["brand"] == ""


def test_flag_false_can_pass_but_disabled_extraction_and_unavailable_cannot():
    record = {
        "video_id": "ABCDEFGHIJK",
        "url": "https://www.youtube.com/watch?v=ABCDEFGHIJK",
        "fetched_at": "2026-09-29T00:00:00+00:00",
        "title": "#유료광고",
        "description": "",
        "paid_promotion": False,
    }
    assert suggestions(record, False) == []
    assert suggestions(record, True)[0]["evidence"]["policy_version"] == POLICY_VERSION
    assert not classify({**record, "available": False})["allowed"]
