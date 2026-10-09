from unittest.mock import Mock

import pytest

from automation.automatic_contract import relationship_attributes, validate_relations
from automation.collector.automatic_llm import ResearchLLM
from automation.collector.relationship_sources import supplement
from automation.collector.research_store import stamp
from automation.collector.tests.test_automatic import record, relation


@pytest.mark.parametrize(
    "text",
    [
        "브랜드A의 지원을 받아 제작되었으며 유료 광고를 포함합니다.",
        "브랜드A 유료 협찬 광고를 포함합니다.",
        "[브랜드A]의 유료 프로모션이 포함되어 있습니다.",
    ],
)
def test_general_paid_disclosures(text):
    video = {**record(), "description": text}
    assert validate_relations(video, [{**relation(), "excerpt": text}])


@pytest.mark.parametrize(
    "text",
    [
        "브랜드A 제품만 제공받고 브랜드B의 유료 광고를 포함합니다.",
        "브랜드A 유료 프로모션이 아닙니다.",
        "브랜드A로부터 제작비를 받은 적 없습니다.",
        "브랜드A 가입 고객에게 30만원을 지원합니다.",
    ],
)
def test_paid_denials_and_other_beneficiaries(text):
    with pytest.raises(ValueError):
        validate_relations({**record(), "description": text}, [{**relation(), "excerpt": text}])


def test_candidate_kept_when_compensation_unknown():
    item = {**relation(), "kind": "UNKNOWN"}
    llm = ResearchLLM("synthetic", lambda search: None)
    llm.ask = Mock(side_effect=[({"relations": [item]}, set()), ({"relations": []}, set())])
    assert llm.relations(record()) == [item]
    assert llm.ask.call_count == 2
    llm.client.close()


def test_external_creator_only_and_link_never_paid():
    text = "브랜드A의 유료광고를 포함합니다."
    video = {
        **record(),
        "channel_id": "owner",
        "supplemental_sources": [
            {
                "kind": "creator_comment",
                "checked_at": stamp(),
                "text": text,
                "author_channel_id": "owner",
                "video_id": "ABCDEFGHIJK",
            },
            {"kind": "linked_page", "checked_at": stamp(), "text": text},
        ],
    }
    assert validate_relations(video, [{**relation(), "source_field": "creator_comment:0"}])
    with pytest.raises(ValueError):
        validate_relations(video, [{**relation(), "source_field": "linked_page:1"}])
    video["supplemental_sources"][0]["author_channel_id"] = "viewer"
    with pytest.raises(ValueError):
        validate_relations(video, [{**relation(), "source_field": "creator_comment:0"}])


def test_support_and_venue_are_not_money():
    assert relationship_attributes("SUPPORT")["compensation"] == "UNSPECIFIED"
    assert relationship_attributes("VENUE_GIFT")["compensation"] == "SERVICE_OR_VENUE"


def test_supplement_rejects_viewer_comment_and_caps_links():
    client, http = Mock(), Mock()
    client.commentThreads().list().execute.return_value = {
        "items": [
            {
                "snippet": {
                    "topLevelComment": {
                        "id": "1",
                        "snippet": {"authorChannelId": {"value": "viewer"}, "textDisplay": "광고"},
                    }
                }
            },
            {
                "snippet": {
                    "topLevelComment": {
                        "id": "2",
                        "snippet": {
                            "authorChannelId": {"value": "owner"},
                            "textDisplay": "브랜드A의 유료광고",
                        },
                    }
                }
            },
        ]
    }
    http.html.return_value = ("https://shop.example", "<title>브랜드A</title>")
    video = {
        **record(),
        "channel_id": "owner",
        "description": "https://a.example https://b.example https://c.example",
    }
    sources, errors = supplement(video, client, http)
    assert not errors
    assert [x["kind"] for x in sources] == ["creator_comment", "linked_page", "linked_page"]
    assert http.html.call_count == 2


def test_expired_external_source_is_not_accepted():
    from datetime import timedelta

    from automation.collector.research_store import utcnow

    video = {
        **record(),
        "channel_id": "owner",
        "supplemental_sources": [
            {
                "kind": "creator_comment",
                "checked_at": (utcnow() - timedelta(days=31)).isoformat(),
                "text": relation()["excerpt"],
                "author_channel_id": "owner",
                "video_id": "ABCDEFGHIJK",
            }
        ],
    }
    with pytest.raises(ValueError):
        validate_relations(video, [{**relation(), "source_field": "creator_comment:0"}])


def test_partial_failure_preserves_good_and_repaired_relations():
    llm = ResearchLLM("synthetic", lambda search: None)
    llm.ask = Mock(
        return_value=({"relations": [relation(), {**relation(), "brand": "다른"}]}, set())
    )
    llm.repair_relations = Mock(return_value=[])
    assert llm.classify_relations(record()) == [relation()]
    llm.repair_relations.assert_called_once()
    llm.client.close()


def test_partial_support_excerpt_uses_same_original_paid_sentence():
    from automation.collector.automatic_llm import grounded_relation

    text = "브랜드A의 지원을 받아 제작되었으며 유료 광고를 포함합니다."
    item = {**relation(), "kind": "SUPPORT", "excerpt": "브랜드A의 지원을 받아 제작되었으며"}
    result = grounded_relation({**record(), "description": text}, item)
    assert result["kind"] == "PAID" and result["excerpt"] == text
    text = "브랜드A의 지원을 받아 제작되었으며 브랜드B의 유료 광고를 포함합니다."
    assert grounded_relation({**record(), "description": text}, item)["kind"] == "SUPPORT"


@pytest.mark.parametrize("kind", ["UNKNOWN", "SUPPORT", "PAID"])
def test_clipped_negative_context_cannot_be_promoted(kind):
    from automation.collector.automatic_llm import grounded_relation

    video = {**record(), "description": "브랜드A의 유료광고가 아닙니다."}
    item = {**relation(), "kind": kind, "excerpt": "브랜드A의 유료광고"}
    assert grounded_relation(video, item)["kind"] != "PAID"
    with pytest.raises(ValueError):
        validate_relations(video, [{**item, "kind": "PAID"}])


def test_creator_comment_links_take_priority_and_keep_origin_without_paid_claim():
    client, http = Mock(), Mock()
    client.commentThreads().list().execute.return_value = {
        "items": [
            {
                "snippet": {
                    "topLevelComment": {
                        "id": "owner-comment",
                        "snippet": {
                            "authorChannelId": {"value": "owner"},
                            "textDisplay": "브랜드A의 광고 안내 https://short.example/campaign",
                        },
                    }
                }
            }
        ]
    }
    http.html.return_value = (
        "https://shop.example/product?tracking=secret",
        "<title>브랜드A 공식 상품</title>",
    )
    video = {**record(), "channel_id": "owner", "description": "https://unrelated.example"}
    sources, errors = supplement(video, client, http)
    assert not errors
    linked = next(source for source in sources if source["kind"] == "linked_page")
    assert linked["origin_field"] == "creator_comment:0"
    assert linked["destination"] == "https://shop.example/product"
    assert linked["purpose"] == "IDENTITY_LEAD_ONLY"
    assert linked["pinned_status"] == "UNKNOWN"
    assert "https://" not in linked["origin_excerpt"]
    assert http.html.call_args_list[0].args[0] == "https://short.example/campaign"


def test_similar_domain_is_not_mistaken_for_excluded_social_host():
    client, http = Mock(), Mock()
    client.commentThreads().list().execute.return_value = {"items": []}
    http.html.return_value = ("https://notyoutube.com", "<title>브랜드A</title>")
    supplement({**record(), "description": "https://notyoutube.com"}, client, http)
    http.html.assert_called_once()


def test_unavailable_url_is_preserved_as_a_provenance_lead_not_company_proof():
    from automation.collector.relationship_sources import company_link_leads
    from automation.collector.research_http import FetchError

    client, http = Mock(), Mock()
    client.commentThreads().list().execute.return_value = {"items": []}
    http.html.side_effect = FetchError("robots")
    video = {
        **record(),
        "description": "브랜드A의 광고 제품 https://short.example/a?tracking=secret",
    }
    sources, errors = supplement(video, client, http)
    video["supplemental_sources"] = sources
    assert errors == ["link_unavailable"]
    assert video["link_candidates"][0]["resolution"] == "ACCESS_UNAVAILABLE"
    leads = company_link_leads(video, "브랜드A")
    assert leads[0]["destination"] == "https://short.example/a"
    assert leads[0]["official_company_verified"] is False
    assert company_link_leads(video, "다른브랜드") == []


def test_company_lead_cannot_use_fabricated_surrounding_brand_context():
    from automation.collector.relationship_sources import company_link_leads

    video = {
        **record(),
        "description": "다른 제품 https://short.example/a",
        "link_candidates": [
            {
                "url": "https://short.example/a",
                "origin_field": "description",
                "origin_excerpt": "브랜드A [링크 생략]",
            }
        ],
    }
    assert company_link_leads(video, "브랜드A") == []


def test_classification_returns_brand_keywords_without_changing_relation_contract():
    from automation.automatic_contract import clean_keywords

    item = relation()
    llm = ResearchLLM("synthetic", lambda search: None)
    llm.ask = Mock(
        side_effect=[
            ({"relations": [{**item, "kind": "UNKNOWN"}]}, set()),
            (
                {
                    "relations": [item],
                    "keywords": [
                        {
                            "brand": "브랜드A",
                            "keywords": [
                                "선크림",
                                "선 크림",
                                "브랜드A",
                                "https://x.test",
                                "자외선 차단제",
                            ],
                        },
                        {"brand": "", "keywords": ["무시"]},
                    ],
                },
                set(),
            ),
            ({"relations": [{**item, "kind": "UNKNOWN"}]}, set()),
            ({"relations": [item]}, set()),
        ]
    )
    assert llm.relations(record()) == [item]
    assert set(llm.relations(record())[0]) == set(item)
    # 두 번째 영상의 응답에 키워드가 없으면 앞 영상의 키워드를 남기지 않는다.
    assert llm.last_keywords == {}
    assert clean_keywords(["선크림", "선 크림", "브랜드A", "12345", "a" * 21], "브랜드A") == [
        "선크림"
    ]
    llm.client.close()


def test_keyword_order_is_preserved_and_limited():
    from automation.automatic_contract import clean_keywords

    words = ["토너", "패드", "세럼", "크림", "앰플", "마스크팩"]
    assert clean_keywords(words) == words[:5]
    assert clean_keywords("선크림") == []
    assert clean_keywords([None, 3, " 수분  크림 "]) == ["수분 크림"]
