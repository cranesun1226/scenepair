import json
import stat
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from automation.collector.advertiser_eval import grade, validate_cases
from automation.collector.advertiser_eval_samples import main, samples


def indexed_cases():
    return {case["id"]: case for case in samples()}


def prediction(case, name, **changes):
    return {
        "name": name,
        "product": "",
        "kind": "PROMOTION",
        "source_field": "description",
        "excerpt": case["record"]["description"],
        "link_indexes": [],
        "aliases": [],
        "keywords": [],
        **changes,
    }


def test_independently_annotated_cases_are_fresh_synthetic_and_contract_valid():
    before = datetime.now(timezone.utc)
    cases = samples()
    validate_cases(cases)
    assert len(cases) == 26 and len({case["id"] for case in cases}) == 26
    assert len({case["record"]["video_id"] for case in cases}) == 26
    assert all(case["record"]["video_id"].startswith("SYNEVAL") for case in cases)
    assert all(case["record"]["channel_id"] == "synthetic-creator" for case in cases)
    assert all(
        before <= datetime.fromisoformat(case["record"]["fetched_at"]) <= datetime.now(timezone.utc)
        for case in cases
    )
    assert {
        "0",
        "1:1",
        "1:7",
        "N:1",
        "SERVICE_ALIAS",
        "BRAND_PRODUCT",
        "SAME_ENTITY",
        "mixed_roles",
        "creator_comment",
        "platform_ad_unconfirmed",
        "banner_only_unconfirmed",
    }.issubset({case["category"] for case in cases})


def test_many_ads_and_repeated_video_labels_are_not_derived_from_predictions():
    cases = indexed_cases()
    seven = cases["seven_independent_ads"]
    assert len(seven["expected_public"]) == 7
    assert (
        cases["repeat_brand_first"]["expected_public"]
        == cases["repeat_brand_second"]["expected_public"]
        == ["합성누리"]
    )
    # A six-advertiser output still fails recall; successful schema validation is not model quality.
    output = [
        prediction(seven, name, link_indexes=[index])
        for index, name in enumerate(seven["expected_public"][:6])
    ]
    report = grade([seven], {seven["id"]: {"advertisers": output}})
    assert report["passed"] == 0 and report["results"][0]["missing"] == ["합성광고g"]


def test_prefix_grouping_and_wrong_shop_link_fail_independent_negative_annotations():
    cases = indexed_cases()
    prefix = cases["prefix_without_affiliation"]
    grouped = prediction(
        prefix,
        "합성통신",
        link_indexes=[0],
        aliases=[
            {
                "name": "합성통신모바일",
                "kind": "SERVICE_ALIAS",
                "source_field": "description",
                "excerpt": prefix["record"]["description"],
            }
        ],
    )
    report = grade([prefix], {prefix["id"]: {"advertisers": [grouped]}})
    assert report["results"][0]["wrong_aliases"] and report["passed"] == 0
    wrong_link = cases["unrelated_owned_shop_link"]
    report = grade(
        [wrong_link],
        {
            wrong_link["id"]: {
                "advertisers": [prediction(wrong_link, "합성클린별", link_indexes=[0])]
            }
        },
    )
    assert report["results"][0]["wrong_links"] and report["passed"] == 0


def test_creator_comment_annotations_cannot_be_reassigned_to_viewer():
    case = indexed_cases()["verified_creator_comment"]
    assert case["expected_public"] == ["합성댓글광고"]
    case["record"]["supplemental_sources"][0]["author_channel_id"] = "synthetic-viewer"
    with pytest.raises(ValueError, match="invalid_eval_record_sources"):
        validate_cases([case])


def test_export_is_new_private_offline_json_and_never_overwrites(tmp_path, capsys):
    path = tmp_path / "synthetic-cases.json"
    main(["--output", str(path)])
    exported = json.loads(path.read_text())
    validate_cases(exported)
    assert len(exported) == 26
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert json.loads(capsys.readouterr().out) == {
        "cases": 26,
        "synthetic": True,
        "api_calls": 0,
        "publish": False,
    }
    original = path.read_bytes()
    with pytest.raises(SystemExit, match="artifact_exists"):
        main(["--output", str(path)])
    assert path.read_bytes() == original


def test_real_failure_categories_have_independent_positive_and_negative_labels():
    cases = indexed_cases()
    assert cases["owned_co_brand"]["record"]["channel_name"] == "합성방송"
    assert cases["owned_co_brand"]["expected_public"] == ["합성쿠키"]
    assert cases["brand_generic_product"]["expected_public"] == ["합성명장"]
    for key, fabricated in (
        ("unnamed_product_benefits", "애플망고"),
        ("participant_brand_list", "합성치킨"),
        ("owned_separate_name", "합성지식톡"),
    ):
        case = cases[key]
        assert case["expected_public"] == []
        report = grade([case], {key: {"advertisers": [prediction(case, fabricated)]}})
        assert report["passed"] == 0
        assert report["results"][0]["extra"]


def test_stale_case_creation_time_is_rejected_before_export(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "automation.collector.advertiser_eval_samples.samples",
        lambda: samples(datetime.now(timezone.utc) - timedelta(days=31)),
    )
    path = tmp_path / "stale.json"
    with pytest.raises(SystemExit, match="invalid_eval_record_time"):
        main(["--output", str(path)])
    assert not path.exists()


def test_export_rejects_repository_destination_before_creating_file():
    path = Path(__file__).resolve().parent / "prohibited-synthetic-eval.json"
    assert not path.exists()
    with pytest.raises(SystemExit, match="artifact_inside_repository"):
        main(["--output", str(path)])
    assert not path.exists()
