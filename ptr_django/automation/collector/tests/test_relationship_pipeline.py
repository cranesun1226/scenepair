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
