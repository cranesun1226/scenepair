"""Grounding and alias normalization regressions without provider calls or service writes."""

from copy import deepcopy
from datetime import datetime, timezone

import pytest

from automation.youtube_advertiser_contract import validate_video_advertisers


def video(text):
    return {
        "video_id": "SYNEVAL0001",
        "channel_id": "synthetic-creator",
        "description": text,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
    }


def item(name, text, *, aliases=(), **changes):
    return {
        "name": name,
        "product": "",
        "kind": "PROMOTION",
        "source_field": "description",
        "excerpt": text,
        "link_indexes": [],
        "keywords": [],
        "aliases": [
            {"name": child, "kind": "SERVICE_ALIAS", "source_field": "description", "excerpt": text}
            for child in aliases
        ],
        **changes,
    }


@pytest.mark.parametrize("child_first", [False, True])
def test_unique_direct_alias_preserves_verified_comment_links_and_metadata_without_mutating_input(
    child_first,
):
    text = "브랜드A가 운영하는 서비스B의 신규 가입 혜택을 소개합니다. 브랜드A의 유료광고입니다. https://brand.example/info"
    record = video(text)
    comment = "서비스B의 신규 요금제 가입 할인 https://service.example/join"
    record["supplemental_sources"] = [
        {
            "kind": "creator_comment",
            "text": comment,
            "author_channel_id": record["channel_id"],
            "video_id": record["video_id"],
            "comment_id": "synthetic-comment",
            "checked_at": record["fetched_at"],
        }
    ]
    parent = item(
        "브랜드A", text, aliases=["서비스B"], kind="PAID", link_indexes=[0], keywords=["통신"]
    )
    child = item(
        "서비스B",
        comment,
        source_field="creator_comment:0",
        link_indexes=[1],
        product="신규 요금제",
        keywords=["할인", "통신"],
    )
    items = [child, parent] if child_first else [parent, child]
    before = deepcopy(items)
    diagnostics = []
    result = validate_video_advertisers(record, items, diagnostics=diagnostics)
    assert items == before and diagnostics == []
    assert len(result) == 1
    merged = result[0]
    assert merged["name"] == "브랜드A" and merged["kind"] == "PAID"
    assert merged["source_field"] == "description" and merged["excerpt"] == text
    assert merged["promoted_names"] == ["브랜드A", "서비스B"]
    assert merged["product"] == "신규 요금제" and merged["keywords"] == ["통신", "할인"]
    assert merged["link_indexes"] == [0, 1]
    assert merged["links"] == [
        {"url": "https://brand.example/info", "source": "DESCRIPTION"},
        {"url": "https://service.example/join", "source": "CREATOR_COMMENT"},
    ]
    assert validate_video_advertisers(record, result) == result


def test_existing_parent_product_and_unrelated_primary_are_preserved():
    text = "브랜드A의 상품 구독권과 브랜드A가 운영하는 서비스B의 신규 요금제를 추천합니다. 브랜드C 광고입니다."
    record = video(text)
    result = validate_video_advertisers(
        record,
        [
            item("브랜드A", text, aliases=["서비스B"], product="구독권"),
            item("서비스B", text, product="신규 요금제"),
            item("브랜드C", text),
        ],
    )
    assert [value["name"] for value in result] == ["브랜드A", "브랜드C"]
    assert result[0]["product"] == "구독권"
    assert result[0]["promoted_names"] == ["브랜드A", "서비스B"]


def test_prefix_and_shared_short_link_do_not_create_aliases():
    text = "브랜드A와 브랜드A모바일의 가입 혜택을 각각 소개합니다. https://short.example/shared"
    record = video(text)
    result = validate_video_advertisers(
        record,
        [
            item("브랜드A", text, link_indexes=[0]),
            item("브랜드A모바일", text, link_indexes=[0]),
        ],
    )
    assert [value["name"] for value in result] == ["브랜드A", "브랜드A모바일"]
    assert all(not value["aliases"] for value in result)


def test_multiple_parents_remove_only_conflicting_aliases_and_keep_unrelated_valid_merge():
    text = "브랜드A와 브랜드C가 서비스B의 운영 관계를 각각 주장합니다. 브랜드D의 서비스E는 브랜드D가 운영합니다. 모두 가입 혜택을 소개합니다."
    record = video(text)
    diagnostics = []
    result = validate_video_advertisers(
        record,
        [
            item("브랜드A", text, aliases=["서비스B"]),
            item("서비스B", text),
            item("브랜드C", text, aliases=["서비스B"]),
            item("브랜드D", text, aliases=["서비스E"]),
            item("서비스E", text),
        ],
        diagnostics=diagnostics,
    )
    assert [value["name"] for value in result] == ["브랜드A", "서비스B", "브랜드C", "브랜드D"]
    assert [value["aliases"] for value in result[:3]] == [[], [], []]
    assert result[3]["promoted_names"] == ["브랜드D", "서비스E"]
    assert diagnostics == ["conflicting_advertiser_alias", "conflicting_advertiser_alias"]
    assert validate_video_advertisers(record, result) == result


@pytest.mark.parametrize("cycle", [("브랜드A", "브랜드B"), ("브랜드A", "브랜드B", "브랜드C")])
def test_cycles_keep_primary_items_and_unrelated_valid_alias(cycle):
    text = "브랜드A와 브랜드B와 브랜드C의 관계 판정이 상충합니다. 브랜드A가 운영하는 서비스D와 브랜드E는 가입 혜택을 소개합니다."
    record = video(text)
    entries = [
        item(name, text, aliases=[cycle[(index + 1) % len(cycle)]])
        for index, name in enumerate(cycle)
    ]
    entries[0]["aliases"].extend(item("브랜드A", text, aliases=["서비스D"])["aliases"])
    entries.extend([item("서비스D", text), item("브랜드E", text)])
    diagnostics = []
    result = validate_video_advertisers(record, entries, diagnostics=diagnostics)
    assert [value["name"] for value in result] == [*cycle, "브랜드E"]
    assert result[0]["promoted_names"] == ["브랜드A", "서비스D"]
    assert all(not value["aliases"] for value in result[1:])
    assert diagnostics == ["cyclic_advertiser_alias"] * len(cycle)


def test_nested_chain_does_not_fabricate_transitive_affiliation():
    text = "브랜드A가 운영하는 서비스B, 서비스B가 운영하는 서비스C를 소개합니다. 브랜드A의 서비스D는 별도로 가입 혜택을 안내합니다. 브랜드E 광고입니다."
    record = video(text)
    diagnostics = []
    result = validate_video_advertisers(
        record,
        [
            item("브랜드A", text, aliases=["서비스B", "서비스D"]),
            item("서비스B", text, aliases=["서비스C"]),
            item("서비스C", text),
            item("서비스D", text),
            item("브랜드E", text),
        ],
        diagnostics=diagnostics,
    )
    assert [value["name"] for value in result] == ["브랜드A", "서비스B", "서비스C", "브랜드E"]
    assert result[0]["promoted_names"] == ["브랜드A", "서비스D"]
    assert result[1]["aliases"] == []
    assert diagnostics == ["nested_advertiser_alias", "nested_advertiser_alias"]


@pytest.mark.parametrize("kind", ["SELF_PROMO", "RETAILER", "AFFILIATE", "UNKNOWN"])
@pytest.mark.parametrize("alias_kind", ["SERVICE_ALIAS", "SAME_ENTITY"])
def test_nonpublic_parent_cannot_absorb_or_upgrade_public_child(kind, alias_kind):
    text = "브랜드A와 서비스B의 관계 안내입니다. 서비스B의 가입 혜택을 소개합니다."
    record = video(text)
    parent = item("브랜드A", text, kind=kind, aliases=["서비스B"])
    parent["aliases"][0]["kind"] = alias_kind
    diagnostics = []
    result = validate_video_advertisers(
        record, [parent, item("서비스B", text, kind="PAID")], diagnostics=diagnostics
    )
    assert [value["kind"] for value in result] == [kind, "PAID"]
    assert all(not value["aliases"] for value in result)
    assert diagnostics == ["conflicting_advertiser_alias_role"]


@pytest.mark.parametrize("kind", ["SELF_PROMO", "RETAILER", "AFFILIATE", "UNKNOWN"])
def test_nonpublic_child_observation_is_retained_for_role_audit(kind):
    text = "브랜드A의 서비스B를 소개합니다. 브랜드A 광고의 관련 이름입니다."
    record = video(text)
    diagnostics = []
    result = validate_video_advertisers(
        record,
        [
            item("브랜드A", text, aliases=["서비스B"]),
            item("서비스B", text, kind=kind),
        ],
        diagnostics=diagnostics,
    )
    assert [value["kind"] for value in result] == ["PROMOTION", kind]
    assert result[0]["promoted_names"] == ["브랜드A", "서비스B"]
    assert result[1]["name"] == "서비스B" and diagnostics == []


def test_metadata_limit_preserves_child_without_silently_dropping_source_links():
    excerpt = "브랜드A가 운영하는 서비스B의 신규 가입 혜택을 소개합니다."
    record = video(excerpt + " " + " ".join(f"https://offer.example/{i}" for i in range(51)))
    diagnostics = []
    result = validate_video_advertisers(
        record,
        [
            item("브랜드A", excerpt, aliases=["서비스B"], link_indexes=list(range(49))),
            item("서비스B", excerpt, link_indexes=[49, 50]),
        ],
        diagnostics=diagnostics,
    )
    assert len(result) == 2 and result[0]["aliases"] == []
    assert len(result[0]["links"]) == 49 and len(result[1]["links"]) == 2
    assert diagnostics == ["advertiser_alias_metadata_limit"]


@pytest.mark.parametrize("reverse", [False, True])
def test_same_name_product_and_alias_conflicts_keep_valid_name_and_all_links(reverse):
    text = "브랜드A의 서비스B와 구독권, 요금제를 소개합니다. https://brand.example/a https://brand.example/b"
    record = video(text)
    first = item("브랜드A", text, aliases=["서비스B"], product="구독권", link_indexes=[0])
    second = item("브랜드A", text, aliases=["서비스B"], product="요금제", link_indexes=[1])
    second["aliases"][0]["kind"] = "BRAND_PRODUCT"
    rows = [second, first] if reverse else [first, second]
    before = deepcopy(rows)
    diagnostics = []
    result = validate_video_advertisers(record, rows, diagnostics=diagnostics)
    assert rows == before and len(result) == 1
    merged = result[0]
    assert merged["name"] == "브랜드A" and merged["product"] in {"구독권", "요금제"}
    assert merged["product"] in text and merged["aliases"] == []
    assert merged["link_indexes"] == [0, 1] and len(merged["links"]) == 2
    assert set(diagnostics) == {
        "conflicting_duplicate_advertiser_product",
        "conflicting_duplicate_advertiser_alias",
    }
    assert validate_video_advertisers(record, result) == result


def test_same_name_union_limits_are_diagnosed_and_do_not_break_source_revalidation():
    text = "브랜드A의 가입 혜택 " + " ".join(f"https://b.example/{index}" for index in range(51))
    record = video(text)
    rows = [
        item(
            "브랜드A", text[:1000], link_indexes=list(range(50)), keywords=["할인", "추천", "배송"]
        ),
        item("브랜드A", text[:1000], link_indexes=[50], keywords=["구매", "예약", "가입"]),
    ]
    diagnostics = []
    result = validate_video_advertisers(record, rows, diagnostics=diagnostics)
    assert len(result) == 1 and len(result[0]["links"]) == 50 and len(result[0]["keywords"]) == 5
    assert diagnostics and set(diagnostics) == {"duplicate_advertiser_metadata_limit"}
    assert validate_video_advertisers(record, result) == result


def test_same_name_duplicates_still_require_every_source_and_do_not_merge_prefixes():
    text = "브랜드A와 브랜드A모바일의 홍보 혜택입니다."
    record = video(text)
    with pytest.raises(ValueError, match="ungrounded_advertiser"):
        validate_video_advertisers(record, [item("브랜드A", text), item("브랜드A", "조작된 발췌")])
    result = validate_video_advertisers(
        record, [item("브랜드A", text), item("브랜드A모바일", text)]
    )
    assert [row["name"] for row in result] == ["브랜드A", "브랜드A모바일"]


def test_same_name_alias_union_limit_keeps_grounded_primary_and_requests_review():
    children = [f"서비스{index:02}" for index in range(21)]
    text = "브랜드A가 운영하는 " + ", ".join(children) + "의 가입 혜택입니다."
    record = video(text)
    diagnostics = []
    result = validate_video_advertisers(
        record,
        [
            item("브랜드A", text, aliases=children[:20]),
            item("브랜드A", text, aliases=children[20:]),
        ],
        diagnostics=diagnostics,
    )
    assert result[0]["name"] == "브랜드A" and len(result[0]["aliases"]) == 20
    assert diagnostics == ["duplicate_advertiser_metadata_limit"]
    assert validate_video_advertisers(record, result) == result


@pytest.mark.parametrize("reverse", [False, True])
def test_same_name_conflicting_nonpublic_roles_never_become_public(reverse):
    text = "브랜드A 판매처 안내와 브랜드A 제휴 수수료 안내입니다."
    rows = [item("브랜드A", text, kind="RETAILER"), item("브랜드A", text, kind="AFFILIATE")]
    diagnostics = []
    result = validate_video_advertisers(
        video(text), rows[::-1] if reverse else rows, diagnostics=diagnostics
    )
    assert len(result) == 1 and result[0]["kind"] == "UNKNOWN"
    assert diagnostics == ["conflicting_duplicate_advertiser_role"]
