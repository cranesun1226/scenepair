from copy import deepcopy
from unittest.mock import Mock

import pytest

from automation.automatic_contract import validate_relations
from automation.collector.promotion_review import model_source, review_promotions
from automation.collector.relationship_fallback import refine_relationships
from automation.collector.research_store import stamp
from automation.collector.tests.test_automatic import record
from automation.promotion_contract import BASIS, promotion_links
from automation.video_link_contract import checked_link


def video():
    return {
        **record(),
        "channel_id": "UCsynthetic_creator",
        "description": "브랜드A로 인터넷 가입 혜택을 챙겨보세요!\nhttps://brand.example/join?ref=secret",
    }


def proposal():
    return {
        "brand": "브랜드A",
        "source_field": "description",
        "excerpt": "브랜드A로 인터넷 가입 혜택을 챙겨보세요!",
        "link_index": 0,
        "kind": "PROMOTION",
    }


def llm(verdict="SUPPORTED", role="PROMOTED_TARGET"):
    mock = Mock()
    mock.ask.side_effect = [
        ({"candidates": [proposal()]}, set()),
        (
            {
                "checks": [
                    {
                        "index": 0,
                        "verdict": verdict,
                        "role": role,
                        "reason": "브랜드 서비스 안내와 가입 링크",
                    }
                ]
            },
            set(),
        ),
    ]
    return mock


def test_paid_flag_promotion_link_needs_no_extra_disclosure_and_no_cash_claim():
    data = video()
    model = llm()
    review = review_promotions(model, data)
    finding = review["findings"][0]
    assert finding["relationship_inferred"] is True
    assert finding["compensation"] == "UNSPECIFIED"
    assert finding["link_basis"] == BASIS
    assert "secret" not in str(model.ask.call_args_list)
    data["video_links"] = [finding]
    checked, excerpt = checked_link(data, 0)
    relation = {
        "brand": checked["brand"],
        "product": "",
        "kind": "AD_LINK",
        "source_field": "video_link:0",
        "excerpt": excerpt,
    }
    validate_relations(data, [relation])
    with pytest.raises(ValueError):
        validate_relations(data, [{**relation, "kind": "PAID"}])


@pytest.mark.parametrize("verdict", ["SELF_PROMO", "AFFILIATE", "DIFFERENT_TARGET", "UNRESOLVED"])
def test_link_does_not_override_self_promotion_affiliate_or_wrong_target(verdict):
    result = review_promotions(llm(verdict), video())
    assert result["findings"] == []
    assert result["unresolved_links"][0]["verification"]["verdict"] == verdict


@pytest.mark.parametrize(
    "mutation", ["flag", "excerpt", "url", "source", "brand_boundary", "verification"]
)
def test_server_rejects_forged_flag_source_or_link(mutation):
    data = video()
    finding = deepcopy(review_promotions(llm(), data)["findings"][0])
    if mutation == "flag":
        data["paid_promotion"] = False
    elif mutation == "excerpt":
        finding["promotion_proof"]["excerpt"] = "브랜드A 광고비를 받았다"
    elif mutation == "url":
        finding["promotion_proof"]["url"] = "https://other.example/buy"
    elif mutation == "source":
        finding["promotion_proof"]["source_field"] = "video_link:0"
    elif mutation == "brand_boundary":
        finding["brand"] = "브랜드"
    else:
        finding["verification"]["verdict"] = "AMBIGUOUS"
    data["video_links"] = [finding]
    with pytest.raises(ValueError):
        checked_link(data, 0)


def test_verified_creator_comment_with_link_can_supply_promotion_evidence():
    data = video()
    data["description"] = ""
    text = video()["description"]
    data["supplemental_sources"] = [
        {
            "kind": "creator_comment",
            "text": text,
            "video_id": data["video_id"],
            "author_channel_id": data["channel_id"],
            "checked_at": stamp(),
        }
    ]
    assert promotion_links(data)[0]["source_field"] == "creator_comment:0"
    data["supplemental_sources"][0]["author_channel_id"] = "another_channel"
    assert promotion_links(data) == []


def test_duplicate_and_redirect_links_have_stable_indexes_and_hide_queries():
    data = video()
    data["description"] += (
        "\nhttps://brand.example/join?ref=secret\nhttps://www.youtube.com/redirect?q=https%3A%2F%2Fbrand.example%2Fbuy"
    )
    links = promotion_links(data)
    assert len(links) == 2
    text = model_source(data, "description", links)
    assert text.count("[링크:0]") == 2
    assert "[링크:1]" in text
    assert "ref=secret" not in text


def test_no_link_or_no_paid_flag_spends_no_llm_calls():
    model = Mock()
    assert not review_promotions(model, {**video(), "description": "브랜드A 좋습니다"})["findings"]
    assert not review_promotions(model, {**video(), "paid_promotion": False})["findings"]
    model.ask.assert_not_called()


def test_promotion_fallback_precedes_unnecessary_caption_collection():
    fetch = Mock()
    relations, review = refine_relationships(video(), [], llm(), fetch, infer_promotions=True)
    assert relations[0]["kind"] == "AD_LINK"
    assert review["findings"][0]["relationship_inferred"]
    fetch.assert_not_called()


def test_promotion_description_and_creator_link_can_be_separate_sources():
    data = video()
    text = data["description"]
    data["description"] = proposal()["excerpt"]
    data["supplemental_sources"] = [
        {
            "kind": "creator_comment",
            "text": "가입 링크 " + text.splitlines()[1],
            "video_id": data["video_id"],
            "author_channel_id": data["channel_id"],
            "checked_at": stamp(),
        }
    ]
    finding = review_promotions(llm(), data)["findings"][0]
    assert finding["promotion_proof"]["source_field"] == "description"
    assert finding["promotion_proof"]["link_source_field"] == "creator_comment:0"
    data["video_links"] = [finding]
    assert checked_link(data, 0)[0]["brand"] == "브랜드A"


def test_rejected_promotion_reason_survives_legacy_fallback():
    model = llm("SELF_PROMO")
    model.ask.side_effect = list(model.ask.side_effect) + [({"findings": []}, set())]
    _, review = refine_relationships(video(), [], model, infer_promotions=True)
    assert (
        review["promotion_review"]["unresolved_links"][0]["verification"]["verdict"] == "SELF_PROMO"
    )


def test_normalized_excerpt_returns_exact_original_text():
    data = video()
    data["description"] = data["description"].replace("인터넷 가입", "인터넷\n가입")
    finding = review_promotions(llm(), data)["findings"][0]
    assert "인터넷\n가입" in finding["promotion_proof"]["excerpt"]
    assert finding["promotion_proof"]["excerpt"] in data["description"]


@pytest.mark.parametrize(
    "role",
    [
        "SALES_CHANNEL",
        "DISTRIBUTION_CHANNEL",
        "COMPONENT",
        "SELF_PROMO",
        "AFFILIATE",
        "MENTION",
        "UNRESOLVED",
    ],
)
def test_supported_verdict_cannot_turn_a_non_target_role_into_an_advertiser(role):
    result = review_promotions(llm(role=role), video())
    assert result["findings"] == []
    assert result["unresolved_links"][0]["verification"]["role"] == role


def test_server_rejects_supported_sales_channel_as_advertiser():
    data = video()
    finding = review_promotions(llm(), data)["findings"][0]
    finding["verification"]["role"] = "SALES_CHANNEL"
    data["video_links"] = [finding]
    with pytest.raises(ValueError):
        checked_link(data, 0)


def test_unknown_verification_role_is_an_invalid_model_response():
    from automation.collector.automatic_llm import LLMError

    with pytest.raises(LLMError, match="invalid_promotion_verification"):
        review_promotions(llm(role="UNKNOWN_ROLE"), video())
