from unittest.mock import Mock

from automation.collector.target_identity import organize_targets


def data():
    chunk = {
        "id": "description:0:1",
        "video_id": "abcdefghijk",
        "text": "회사A 공식 온라인 숍 상점B",
        "source": "description",
    }
    return {"video_id": "abcdefghijk", "chunks": [chunk]}, {
        "findings": [{"brand": name, "relation": "ADVERTISEMENT"} for name in ("회사A", "상점B")]
    }


def identities():
    return [
        {
            "index": i,
            "kind": kind,
            "entity_name": "회사A",
            "source_id": "description:0:1",
            "excerpt": "회사A 공식 온라인 숍 상점B",
        }
        for i, kind in enumerate(("COMPANY", "BRAND"))
    ]


def test_source_proven_shop_alias_groups_without_legal_company_claim():
    llm = Mock()
    llm.ask.side_effect = [
        ({"identities": identities()}, set()),
        (
            {
                "checks": [
                    {"index": i, "verdict": "SUPPORTED", "reason": "운영 관계 명시"}
                    for i in range(2)
                ]
            },
            set(),
        ),
    ]
    bundle, result = data()
    organized = organize_targets(llm, bundle, result)
    assert organized["findings"] == result["findings"]
    assert len(organized["target_groups"]) == 1
    assert organized["target_groups"][0]["observed_names"] == ["회사A", "상점B"]
    assert organized["target_groups"][0]["official_company_verified"] is False


def test_cooccurrence_alone_cannot_merge_entities():
    llm = Mock()
    llm.ask.side_effect = [
        ({"identities": identities()}, set()),
        (
            {
                "checks": [
                    {"index": i, "verdict": "AMBIGUOUS", "reason": "비교 대상"} for i in range(2)
                ]
            },
            set(),
        ),
    ]
    bundle, result = data()
    organized = organize_targets(llm, bundle, result)
    assert not organized["target_groups"]
    assert len(organized["unassigned_targets"]) == 2


def test_invented_operator_cannot_group_and_raw_proofs_survive():
    llm = Mock()
    rows = identities()
    rows[1]["entity_name"] = "없는기업"
    llm.ask.return_value = ({"identities": rows}, set())
    bundle, result = data()
    organized = organize_targets(llm, bundle, result)
    assert organized["target_identity_failed"]
    assert organized["findings"] == result["findings"]
    assert not organized["target_groups"]


def test_one_invalid_identity_does_not_discard_valid_company_identity():
    llm = Mock()
    rows = identities()
    rows[1]["entity_name"] = "없는기업"
    llm.ask.side_effect = [
        ({"identities": rows}, set()),
        ({"checks": [{"index": 0, "verdict": "SUPPORTED", "reason": "원문 확인"}]}, set()),
    ]
    bundle, result = data()
    organized = organize_targets(llm, bundle, result)
    assert organized["target_identity_status"] == "PARTIAL"
    assert organized["target_groups"][0]["entity_name"] == "회사A"
    assert organized["target_identity_failures"][0]["brand"] == "상점B"


def test_twelve_targets_have_explicit_indices_and_a_twelve_item_verifier():
    names = [f"브랜드{i}" for i in range(12)]
    text = "\n".join(f"회사A 공식 {name}" for name in names)
    bundle = {
        "video_id": "abcdefghijk",
        "chunks": [
            {
                "id": "description:0:12",
                "source": "description",
                "video_id": "abcdefghijk",
                "text": text,
            }
        ],
    }
    result = {"findings": [{"brand": name, "relation": "ADVERTISEMENT"} for name in names]}
    llm = Mock()
    llm.ask.side_effect = [
        (
            {
                "identities": [
                    {
                        "index": i,
                        "kind": "BRAND",
                        "entity_name": "회사A",
                        "source_id": "description:0:12",
                        "excerpt": f"회사A 공식 {name}",
                    }
                    for i, name in enumerate(names)
                ]
            },
            set(),
        ),
        (
            {
                "checks": [
                    {"index": i, "verdict": "SUPPORTED", "reason": "소속 원문"} for i in range(12)
                ]
            },
            set(),
        ),
    ]
    organized = organize_targets(llm, bundle, result)
    assert len(organized["target_groups"][0]["observed_names"]) == 12
    assert [f["index"] for f in llm.ask.call_args_list[0].args[1]["findings"]] == list(range(12))
    assert llm.ask.call_args_list[1].args[2]["properties"]["checks"]["maxItems"] == 12


def test_product_name_without_operator_does_not_inflate_entity_count():
    llm = Mock()
    bundle, result = data()
    rows = identities()
    rows[1].update(kind="PRODUCT", entity_name="상점B")
    llm.ask.side_effect = [
        ({"identities": rows}, set()),
        (
            {
                "checks": [
                    {"index": i, "verdict": "SUPPORTED", "reason": "원문 명칭"} for i in range(2)
                ]
            },
            set(),
        ),
    ]
    organized = organize_targets(llm, bundle, result)
    assert len(organized["target_groups"]) == 1
    assert organized["unassigned_targets"][0]["entity_status"] == "OPERATOR_UNCONFIRMED"
