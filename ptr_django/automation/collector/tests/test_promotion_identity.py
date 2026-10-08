from copy import deepcopy
from unittest.mock import Mock

import pytest

from automation.collector.promotion_review import review_promotions
from automation.collector.relationship_fallback import refine_relationships
from automation.collector.tests.test_promotion_review import video
from automation.promotion_identity import context_segments
from automation.video_link_contract import checked_link


def check(index=0, **kwargs):
    return {
        "index": index,
        "verdict": "SUPPORTED",
        "role": "PROMOTED_TARGET",
        "reason": "원문에서 홍보와 링크를 확인",
        "creator_relation": "UNKNOWN",
        "ownership_segments": [],
        "same_advertiser_as": -1,
        "identity_kind": "NONE",
        "identity_segments": [],
        **kwargs,
    }


def model(names, checks, kind="PROMOTION"):
    mock = Mock()
    mock.ask.side_effect = [
        (
            {
                "candidates": [
                    {"brand": name, "source_field": "description", "link_index": 0, "kind": kind}
                    for name in names
                ]
            },
            set(),
        ),
        ({"checks": checks}, set()),
    ]
    return mock


def identity_video():
    return {
        **video(),
        "description": "브랜드A의 공식 온라인몰 서비스B를 소개합니다. 구매 혜택을 확인하세요!\nhttps://brand.example/join?ref=secret",
    }


def test_owned_creator_product_is_excluded_without_legacy_or_caption_calls():
    data = {
        **video(),
        "channel_name": "제작자A",
        "description": "제작자A 채널이 직접 만든 브랜드A 상품을 자체몰에서 판매합니다.\nhttps://brand.example/buy",
    }
    mock = model(
        ["브랜드A"], [check(creator_relation="OWNED", ownership_segments=[1])], kind="SELF_PROMO"
    )
    fetch = Mock()
    relations, result = refine_relationships(data, [], mock, fetch, infer_promotions=True)
    assert relations == []
    assert result["status"] == "SELF_PROMO_ONLY"
    assert result["unresolved_links"][0]["creator_ownership"]["status"] == "OWNED"
    assert mock.ask.call_count == 2
    fetch.assert_not_called()


@pytest.mark.parametrize("segments", [[], [999], [True]])
def test_unproved_self_promotion_does_not_become_a_new_exclusion_gate(segments):
    mock = model(
        ["브랜드A"],
        [
            check(
                verdict="SELF_PROMO",
                role="SELF_PROMO",
                creator_relation="OWNED",
                ownership_segments=segments,
            )
        ],
    )
    result = review_promotions(mock, video())
    assert result["findings"][0]["brand"] == "브랜드A"
    assert result["findings"][0]["creator_ownership"]["status"] == "UNKNOWN"
    assert result["findings"][0]["ownership_review"]["verdict"] == "SELF_PROMO"
    assert mock.ask.call_count == 2


def test_external_ownership_confirmation_is_not_required():
    result = review_promotions(model(["브랜드A"], [check()]), video())
    assert result["findings"][0]["creator_ownership"]["status"] == "UNKNOWN"
    assert result["findings"][0]["compensation"] == "UNSPECIFIED"


def test_owned_and_external_promotions_remain_separate():
    data = {
        **video(),
        "description": "우리 채널이 직접 만든 브랜드A 상품입니다.\n브랜드B 가입 혜택을 확인해보세요.\nhttps://brand.example/buy",
    }
    result = review_promotions(
        model(
            ["브랜드A", "브랜드B"],
            [check(creator_relation="OWNED", ownership_segments=[1]), check(1)],
        ),
        data,
    )
    assert [f["brand"] for f in result["findings"]] == ["브랜드B"]
    assert result["unresolved_links"][0]["brand"] == "브랜드A"


def test_service_aliases_are_one_research_unit_with_all_original_proofs():
    data = identity_video()
    mock = model(
        ["브랜드A", "서비스B"],
        [
            check(),
            check(1, same_advertiser_as=0, identity_kind="SERVICE_ALIAS", identity_segments=[1]),
        ],
    )
    result = review_promotions(mock, data)
    assert len(result["findings"]) == 1
    finding = result["findings"][0]
    assert finding["brand"] == "브랜드A"
    assert finding["related_promotions"][0]["brand"] == "서비스B"
    data["video_links"] = [finding]
    assert checked_link(data, 0)[0]["related_promotions"][0]["promotion_proof"]["url"].endswith(
        "ref=secret"
    )
    assert "secret" not in str(mock.ask.call_args_list)
    assert "documents" in mock.ask.call_args_list[0].args[1]
    assert "documents" not in mock.ask.call_args_list[1].args[1]
    assert mock.ask.call_count == 2


@pytest.mark.parametrize("change", ["missing", "bad_index", "other_name", "different_target"])
def test_uncertain_identity_does_not_discard_or_block_candidates(change):
    data = identity_video()
    checks = [
        check(),
        check(1, same_advertiser_as=0, identity_kind="SERVICE_ALIAS", identity_segments=[1]),
    ]
    if change == "missing":
        checks[1]["identity_segments"] = []
    elif change == "bad_index":
        checks[1]["identity_segments"] = [99]
    elif change == "other_name":
        checks[1]["identity_segments"] = [2]
    else:
        checks[1]["same_advertiser_as"] = 9
    result = review_promotions(model(["브랜드A", "서비스B"], checks), data)
    assert [f["brand"] for f in result["findings"]] == ["브랜드A", "서비스B"]


@pytest.mark.parametrize("change", ["source", "member_link", "nested", "missing_name"])
def test_shared_server_contract_rejects_forged_identity_metadata(change):
    data = identity_video()
    finding = review_promotions(
        model(
            ["브랜드A", "서비스B"],
            [
                check(),
                check(
                    1, same_advertiser_as=0, identity_kind="SERVICE_ALIAS", identity_segments=[1]
                ),
            ],
        ),
        data,
    )["findings"][0]
    member = finding["related_promotions"][0]
    if change == "source":
        member["identity_to_representative"]["evidence"][0]["excerpt"] = "만들어낸 소속 관계"
    elif change == "member_link":
        member["promotion_proof"]["url"] = "https://another.example/"
    elif change == "nested":
        member["related_promotions"] = [deepcopy(member)]
    else:
        member["identity_to_representative"]["evidence"][0]["excerpt"] = "구매 혜택을 확인하세요!"
    data["video_links"] = [finding]
    with pytest.raises(ValueError):
        checked_link(data, 0)


def test_grouped_names_are_preserved_in_relation_product_for_company_history():
    data = identity_video()
    mock = model(
        ["브랜드A", "서비스B"],
        [
            check(),
            check(1, same_advertiser_as=0, identity_kind="SERVICE_ALIAS", identity_segments=[1]),
        ],
    )
    relations, _ = refine_relationships(data, [], mock, infer_promotions=True)
    assert len(relations) == 1
    assert relations[0]["product"] == "서비스B"


def test_identity_segments_resolve_actual_fields_and_skip_unverified_comments():
    data = identity_video()
    data["supplemental_sources"] = [
        {"kind": "creator_comment", "text": "허위 원문", "author_channel_id": "wrong"}
    ]
    segments = context_segments(data, ["description", "creator_comment:0"])
    assert all(s["source_field"] == "description" for s in segments)


def test_model_input_masks_contact_and_donation_numbers():
    data = video()
    data["description"] += "\n후원 계좌 123456-12-123456 / 연락 010-1234-5678 / test@example.test"
    mock = model(["브랜드A"], [check()])
    review_promotions(mock, data)
    payloads = str(mock.ask.call_args_list)
    assert "123456-12-123456" not in payloads
    assert "010-1234-5678" not in payloads
    assert "test@example.test" not in payloads


@pytest.mark.parametrize(
    "owned_text",
    ["우리 채널은 브랜드B를 직접 만들었습니다.", "우리 채널은 브랜드A플러스를 직접 만들었습니다."],
)
def test_other_product_ownership_does_not_exclude_actual_candidate(owned_text):
    data = video()
    data["description"] = (
        "브랜드A 가입 혜택을 확인하세요!\n" + owned_text + "\nhttps://brand.example/join"
    )
    mock = model(
        ["브랜드A"],
        [
            check(
                verdict="SELF_PROMO",
                role="SELF_PROMO",
                creator_relation="OWNED",
                ownership_segments=[2],
            )
        ],
    )
    result = review_promotions(mock, data)
    assert result["findings"][0]["brand"] == "브랜드A"
    assert result["findings"][0]["creator_ownership"]["status"] == "UNKNOWN"
    assert result["status"] == "REVIEW_PROPOSAL"


def test_proven_self_promotion_clears_stale_links_and_old_candidate():
    data = {
        **video(),
        "description": "제작자A 채널이 직접 만든 브랜드A 상품입니다.\nhttps://brand.example/buy",
        "video_links": [{"brand": "stale"}],
    }
    old = {
        "brand": "브랜드A",
        "kind": "UNKNOWN",
        "product": "",
        "source_field": "description",
        "excerpt": "브랜드A",
    }
    mock = model(["브랜드A"], [check(creator_relation="OWNED", ownership_segments=[1])])
    relations, _ = refine_relationships(data, [old], mock, infer_promotions=True)
    assert relations == []
    assert data["video_links"] == []
    assert mock.ask.call_count == 2


@pytest.mark.parametrize(
    "description",
    [
        "브랜드A 추천 혜택입니다.\n공식 인증된 브랜드A모바일에서 확인하세요.\nhttps://brand.example/buy",
        "브랜드A의 앰버서더입니다.\n이번에 새로 나온 서비스B 상품을 추천합니다.\nhttps://brand.example/buy",
    ],
)
def test_partial_name_or_separate_co_promotion_does_not_merge_entities(description):
    data = {**video(), "description": description}
    names = ["브랜드A", "브랜드A모바일" if "모바일" in description else "서비스B"]
    result = review_promotions(
        model(
            names,
            [
                check(),
                check(
                    1, same_advertiser_as=0, identity_kind="BRAND_PRODUCT", identity_segments=[1, 2]
                ),
            ],
        ),
        data,
    )
    assert [f["brand"] for f in result["findings"]] == names


def test_shared_contract_rejects_separated_name_cooccurrence_as_identity_proof():
    data = identity_video()
    finding = review_promotions(
        model(
            ["브랜드A", "서비스B"],
            [
                check(),
                check(
                    1, same_advertiser_as=0, identity_kind="SERVICE_ALIAS", identity_segments=[1]
                ),
            ],
        ),
        data,
    )["findings"][0]
    data["description"] += "\n브랜드A의 혜택입니다.\n서비스B를 추천합니다."
    finding["related_promotions"][0]["identity_to_representative"]["evidence"] = [
        {"source_field": "description", "excerpt": "브랜드A의 혜택입니다."},
        {"source_field": "description", "excerpt": "서비스B를 추천합니다."},
    ]
    data["video_links"] = [finding]
    with pytest.raises(ValueError, match="ungrounded_promotion_identity"):
        checked_link(data, 0)


def test_service_name_with_korean_copula_remains_a_grounded_promotion():
    data = {
        **video(),
        "description": "브랜드A의 공식 온라인몰 서비스B입니다.\nhttps://brand.example/join",
    }
    result = review_promotions(
        model(
            ["브랜드A", "서비스B"],
            [
                check(),
                check(
                    1, same_advertiser_as=0, identity_kind="SERVICE_ALIAS", identity_segments=[1]
                ),
            ],
        ),
        data,
    )
    assert len(result["findings"]) == 1
    data["video_links"] = result["findings"]
    assert checked_link(data, 0)[0]["related_promotions"][0]["brand"] == "서비스B"


def test_mutual_alias_pointers_are_normalized_without_an_extra_llm_call():
    data = identity_video()
    mock = model(
        ["브랜드A", "서비스B"],
        [
            check(same_advertiser_as=1, identity_kind="SAME_ENTITY", identity_segments=[1]),
            check(1, same_advertiser_as=0, identity_kind="SERVICE_ALIAS", identity_segments=[1]),
        ],
    )
    result = review_promotions(mock, data)
    assert len(result["findings"]) == 1
    assert result["findings"][0]["brand"] == "브랜드A"
    assert result["findings"][0]["related_promotions"][0]["brand"] == "서비스B"
    assert mock.ask.call_count == 2
    data["video_links"] = result["findings"]
    checked_link(data, 0)


def test_unproved_mutual_pointers_keep_both_candidates():
    data = identity_video()
    result = review_promotions(
        model(
            ["브랜드A", "서비스B"],
            [
                check(same_advertiser_as=1, identity_kind="SAME_ENTITY"),
                check(1, same_advertiser_as=0, identity_kind="SERVICE_ALIAS"),
            ],
        ),
        data,
    )
    assert [f["brand"] for f in result["findings"]] == ["브랜드A", "서비스B"]


def test_identity_chain_does_not_create_an_unsupported_transitive_member():
    data = {
        **video(),
        "description": "브랜드A가 운영하는 서비스B입니다.\n서비스B의 상품C를 소개합니다.\nhttps://brand.example/buy",
    }
    result = review_promotions(
        model(
            ["브랜드A", "서비스B", "상품C"],
            [
                check(),
                check(
                    1, same_advertiser_as=0, identity_kind="SERVICE_ALIAS", identity_segments=[1]
                ),
                check(
                    2, same_advertiser_as=1, identity_kind="BRAND_PRODUCT", identity_segments=[2]
                ),
            ],
        ),
        data,
    )
    assert [f["brand"] for f in result["findings"]] == ["브랜드A", "상품C"]
    assert [f["brand"] for f in result["findings"][0]["related_promotions"]] == ["서비스B"]
