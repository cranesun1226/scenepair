import copy
import json
import stat
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock

import pytest

from automation.collector import advertiser_eval, automatic_llm
from automation.collector.advertiser_eval import grade, run_model, validate_cases
from automation.collector.automatic_llm import LLMError


def record(text="가온 유료 광고입니다. 나래 제품을 소개합니다."):
    return {
        "video_id": "ABCDEFGHIJK",
        "channel_id": "UC-eval",
        "description": text,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
    }


def item(name, text, **values):
    return {
        "name": name,
        "product": "",
        "kind": "PROMOTION",
        "source_field": "description",
        "excerpt": text,
        "link_indexes": [],
        "aliases": [],
        "keywords": [],
        **values,
    }


def case(key="many", expected=None, text=None):
    video = record(text) if text is not None else record()
    return {
        "id": key,
        "category": "1:N",
        "record": video,
        "expected_public": ["가온", "나래"] if expected is None else expected,
    }


def test_recall_and_precision_use_advertisers_instead_of_video_or_company_counts():
    value = case()
    result = grade(
        [value], {"many": {"advertisers": [item("가온", value["record"]["description"])]}}
    )
    assert (result["expected"], result["predicted"], result["matched"]) == (2, 1, 1)
    assert result["recall"] == 0.5 and result["precision"] == 1
    assert result["results"][0]["missing"] == ["나래"]


def test_false_positive_is_scored_without_assuming_all_grounded_names_are_ads():
    value = case(expected=["가온"])
    rows = [item(name, value["record"]["description"]) for name in ("가온", "나래")]
    result = grade([value], {"many": {"advertisers": rows}})
    assert result["precision"] == 0.5 and result["recall"] == 1
    assert result["results"][0]["extra"] == ["나래"]


def test_model_failure_is_unresolved_instead_of_zero_advertisers():
    result = grade([case()], {"many": {"error": "model_unresolved"}})
    assert result["unresolved"] == 1 and result["passed"] == 0
    assert result["precision"] is None and result["recall"] == 0


def test_source_mismatch_is_not_accepted_even_when_expected_name_matches():
    result = grade([case()], {"many": {"advertisers": [item("가온", "상상한 광고 근거")]}})
    assert result["results"][0]["error"] == "invalid_source_grounding"


def test_affiliate_retailer_self_promotion_are_preserved_without_public_false_positives():
    text = "가온 유료 광고. 나래 판매처. 다온 자사 제품. 라온 판매 수수료."
    value = case(expected=["가온"], text=text)
    rows = [item("가온", text)] + [
        item(name, text, kind=kind)
        for name, kind in [("나래", "RETAILER"), ("다온", "SELF_PROMO"), ("라온", "AFFILIATE")]
    ]
    result = grade([value], {"many": {"advertisers": rows}})
    assert result["passed"] == 1 and result["predicted"] == 1


def test_many_videos_share_advertiser_without_mixing_case_denominators():
    cases = [case("first", ["가온"]), case("second", ["가온", "나래"])]
    predictions = {
        value["id"]: {
            "advertisers": [
                item(name, value["record"]["description"]) for name in value["expected_public"]
            ]
        }
        for value in cases
    }
    report = grade(cases, predictions)
    assert (report["cases"], report["expected"], report["passed"]) == (2, 3, 2)


def test_affiliation_and_link_annotations_are_separate_quality_checks():
    text = "가온의 서비스 가온 모바일을 소개합니다. https://gaon.example/app"
    value = case(expected=["가온"], text=text)
    value.update(
        expected_aliases=[["가온", "가온 모바일"]],
        expected_links=[["가온", "https://gaon.example/app"]],
    )
    raw = item("가온", text)
    result = grade([value], {"many": {"advertisers": [raw]}})
    assert result["results"][0]["missing_aliases"] and result["results"][0]["missing_links"]
    raw.update(
        link_indexes=[0],
        aliases=[
            {
                "name": "가온 모바일",
                "kind": "SERVICE_ALIAS",
                "source_field": "description",
                "excerpt": text,
            }
        ],
    )
    assert grade([value], {"many": {"advertisers": [raw]}})["passed"] == 1


def test_bad_alias_grouping_fails_independent_negative_annotation():
    text = "가온과 가온 모바일은 각각의 광고주입니다."
    value = case(expected=["가온"], text=text)
    value["forbidden_aliases"] = [["가온", "가온 모바일"]]
    raw = item(
        "가온",
        text,
        aliases=[
            {
                "name": "가온 모바일",
                "kind": "SERVICE_ALIAS",
                "source_field": "description",
                "excerpt": text,
            }
        ],
    )
    report = grade([value], {"many": {"advertisers": [raw]}})
    assert report["passed"] == 0


def test_duplicate_case_ids_cannot_hide_missing_labels():
    with pytest.raises(ValueError, match="duplicate_eval_case"):
        grade([case(), case()], {})


def test_provider_eval_does_not_publish_or_discover_videos():
    llm = Mock()
    llm.advertisers.side_effect = [{"advertisers": []}, RuntimeError("secret provider body")]
    predictions = run_model([case("a"), case("b")], llm)
    assert predictions == {"a": {"advertisers": []}, "b": {"error": "model_unresolved"}}
    assert llm.advertisers.call_count == 2


def test_extra_company_link_fails_complete_link_mapping():
    text = "가온 유료 광고 https://gaon.example 나래 유료 광고 https://narae.example"
    value = case(expected=["가온"], text=text)
    value["expected_links"] = [["가온", "https://gaon.example"]]
    response = {"advertisers": [item("가온", text, link_indexes=[0, 1])]}
    report = grade([value], {"many": response})
    assert report["passed"] == 0
    assert report["results"][0]["missing_links"] == []
    assert report["results"][0]["wrong_links"] == [("가온", "https://narae.example/")]


def test_forbidden_link_is_checked_without_complete_positive_annotations():
    text = "가온 유료 광고 https://gaon.example 나래 안내 https://narae.example"
    value = case(expected=["가온"], text=text)
    value["forbidden_links"] = [["가온", "https://narae.example"]]
    response = {"advertisers": [item("가온", text, link_indexes=[1])]}
    assert grade([value], {"many": response})["passed"] == 0
    response["advertisers"][0]["link_indexes"] = [0]
    assert grade([value], {"many": response})["passed"] == 1


def test_explicit_empty_link_mapping_rejects_any_assigned_link():
    text = "가온 유료 광고 https://store.example"
    value = case(expected=["가온"], text=text)
    value["expected_links"] = []
    report = grade([value], {"many": {"advertisers": [item("가온", text, link_indexes=[0])]}})
    assert report["passed"] == 0
    assert report["results"][0]["wrong_links"] == [("가온", "https://store.example/")]


def test_negative_case_can_expect_no_public_advertiser():
    report = grade([case(expected=[], text="일반 영상입니다.")], {"many": {"advertisers": []}})
    assert report["expected"] == 0 and report["passed"] == 1


def test_invalid_prediction_diagnostics_are_unresolved():
    response = {"advertisers": [], "diagnostics": []}
    report = grade([case()], {"many": response})
    assert report["unresolved"] == 1 and report["passed"] == 0
    assert report["results"][0]["error"] == "invalid_model_diagnostics"


@pytest.mark.parametrize("reason", sorted(advertiser_eval.PROVIDER_STOPS))
def test_global_provider_failure_stops_calls_and_keeps_remaining_cases_unresolved(reason):
    cases = [case("first"), case("failed"), case("remaining")]
    completed = {"advertisers": []}
    llm = Mock()
    llm.advertisers.side_effect = [completed, LLMError(reason), AssertionError("must not call")]
    predictions = run_model(cases, llm)
    assert predictions == {
        "first": completed,
        "failed": {"error": reason},
        "remaining": {"error": reason},
    }
    assert llm.advertisers.call_count == 2
    report = grade(cases, predictions)
    assert report["unresolved"] == 2
    assert report["results"][2]["error"] == reason


def test_per_video_model_failure_still_evaluates_the_next_case():
    llm = Mock()
    llm.advertisers.side_effect = [LLMError("invalid_advertisers"), {"advertisers": []}]
    assert run_model([case("bad"), case("next")], llm) == {
        "bad": {"error": "model_unresolved"},
        "next": {"advertisers": []},
    }
    assert llm.advertisers.call_count == 2


@pytest.mark.parametrize(
    "field,value",
    [
        ("expected_public", "가온"),
        ("expected_public", ["상상 광고주"]),
        ("expected_public", ["가온", " 가온 "]),
        ("expected_aliases", "가온"),
        ("expected_aliases", [["가온"]]),
        ("expected_aliases", [["가온", 1]]),
        ("expected_aliases", [["가온", "상상 별칭"]]),
        ("forbidden_aliases", {"가온": "나래"}),
        ("expected_links", [["가온", "https://missing.example"]]),
        ("expected_links", [["가온", "http://127.0.0.1/"]]),
        ("forbidden_links", [["가온", None]]),
        ("category", []),
    ],
)
def test_invalid_independent_annotations_stop_before_provider(field, value):
    fixture = case()
    fixture[field] = value
    llm = Mock()
    with pytest.raises(ValueError, match="invalid_eval_annotations"):
        run_model([fixture], llm)
    llm.advertisers.assert_not_called()


@pytest.mark.parametrize(
    "field,value",
    [
        ("video_id", "bad"),
        ("channel_id", []),
        ("description", {}),
        ("fetched_at", "synthetic-secret"),
        ("fetched_at", datetime.now().isoformat()),
        ("fetched_at", (datetime.now(timezone.utc) - timedelta(days=31)).isoformat()),
        ("supplemental_sources", {}),
    ],
)
def test_invalid_source_records_stop_before_provider(field, value):
    fixture = case()
    fixture["record"][field] = value
    llm = Mock()
    with pytest.raises(ValueError, match="invalid_eval_record"):
        run_model([fixture], llm)
    llm.advertisers.assert_not_called()


def test_expected_name_in_url_only_is_not_a_grounded_annotation():
    fixture = case(expected=["가온"], text="링크 https://store.example/가온")
    with pytest.raises(ValueError, match="invalid_eval_annotations"):
        validate_cases([fixture])


def test_creator_comment_annotations_require_matching_author_and_video():
    fixture = case(expected=["가온"], text="")
    source = {
        "kind": "creator_comment",
        "text": "가온 유료 광고 https://gaon.example",
        "author_channel_id": fixture["record"]["channel_id"],
        "video_id": fixture["record"]["video_id"],
        "checked_at": fixture["record"]["fetched_at"],
    }
    fixture["record"]["supplemental_sources"] = [source]
    fixture["expected_links"] = [["가온", "https://gaon.example"]]
    validate_cases([fixture])
    for field in ("author_channel_id", "video_id"):
        altered = copy.deepcopy(fixture)
        altered["record"]["supplemental_sources"][0][field] = "other"
        with pytest.raises(ValueError, match="invalid_eval_record_sources"):
            validate_cases([altered])


def cli_arguments(monkeypatch, tmp_path, cases, output, *, predictions=None):
    cases_path = tmp_path / "cases.json"
    cases_path.write_text(json.dumps(cases))
    arguments = ["eval", "--cases", str(cases_path), "--output", str(output)]
    if predictions is None:
        arguments.append("--execute")
    else:
        predictions_path = tmp_path / "predictions.json"
        predictions_path.write_text(json.dumps(predictions))
        arguments.extend(["--predictions", str(predictions_path)])
    monkeypatch.setattr("sys.argv", arguments)
    monkeypatch.setenv("RESEARCH_LLM_APPROVED", "true")
    monkeypatch.setenv("RESEARCH_OPENAI_API_KEY", "synthetic")
    provider = Mock(side_effect=AssertionError("unexpected provider construction"))
    monkeypatch.setattr(automatic_llm, "ResearchLLM", provider)
    return provider


def test_cli_duplicate_ids_are_rejected_before_provider_creation(monkeypatch, tmp_path):
    output = tmp_path / "report.json"
    provider = cli_arguments(monkeypatch, tmp_path, [case(), case()], output)
    with pytest.raises(SystemExit, match="duplicate_eval_case"):
        advertiser_eval.main()
    provider.assert_not_called()
    assert not output.exists()


@pytest.mark.parametrize("destination", ["repository", "existing", "broken_symlink", "file_parent"])
def test_cli_invalid_output_stops_before_provider_creation(monkeypatch, tmp_path, destination):
    if destination == "repository":
        output = Path(advertiser_eval.__file__).resolve().parent / "eval-report-not-created.json"
    elif destination == "existing":
        output = tmp_path / "existing.json"
        output.write_text("preserved")
    elif destination == "broken_symlink":
        output = tmp_path / "link.json"
        output.symlink_to(tmp_path / "absent.json")
    else:
        parent = tmp_path / "file-parent"
        parent.write_text("preserved")
        output = parent / "report.json"
    provider = cli_arguments(monkeypatch, tmp_path, [case()], output)
    with pytest.raises(
        SystemExit, match="artifact_inside_repository|artifact_exists|eval_artifact_unavailable"
    ):
        advertiser_eval.main()
    provider.assert_not_called()
    if destination == "repository":
        assert not output.exists()
    elif destination == "existing":
        assert output.read_text() == "preserved"
    elif destination == "broken_symlink":
        assert output.is_symlink() and not (tmp_path / "absent.json").exists()


def test_offline_cli_creates_private_report_without_constructing_provider(
    monkeypatch, tmp_path, capsys
):
    fixture = case(expected=["가온"])
    predictions = {"many": {"advertisers": [item("가온", fixture["record"]["description"])]}}
    output = tmp_path / "private" / "report.json"
    provider = cli_arguments(monkeypatch, tmp_path, [fixture], output, predictions=predictions)
    advertiser_eval.main()
    provider.assert_not_called()
    assert stat.S_IMODE(output.stat().st_mode) == 0o600
    assert stat.S_IMODE(output.parent.stat().st_mode) == 0o700
    report = json.loads(output.read_text())
    assert report["execution"] == "FROZEN_OUTPUTS" and report["passed"] == 1
    assert report["publish"] is False and report["llm_calls"] == 0
    assert "가온" not in capsys.readouterr().out


def test_execute_cli_reserves_private_output_before_provider(monkeypatch, tmp_path):
    fixture = case(expected=["가온"])
    output = tmp_path / "report.json"
    provider = cli_arguments(monkeypatch, tmp_path, [fixture], output)
    llm = Mock()
    llm.calls = []
    llm.advertisers.return_value = {"advertisers": [item("가온", fixture["record"]["description"])]}

    def construct(*args):
        assert output.exists() and stat.S_IMODE(output.stat().st_mode) == 0o600
        return llm

    provider.side_effect = construct
    advertiser_eval.main()
    provider.assert_called_once()
    llm.client.close.assert_called_once()
    assert json.loads(output.read_text())["passed"] == 1


def test_execute_cli_global_failure_writes_all_unresolved_cases(monkeypatch, tmp_path, capsys):
    fixtures = [case("first"), case("second")]
    output = tmp_path / "report.json"
    provider = cli_arguments(monkeypatch, tmp_path, fixtures, output)
    llm = Mock()
    llm.calls = [{"seconds": 0.1, "usage": {}}]
    llm.advertisers.side_effect = LLMError("llm_auth_failed", {"secret": "must not be logged"})
    provider.side_effect = None
    provider.return_value = llm
    with pytest.raises(SystemExit) as error:
        advertiser_eval.main()
    assert error.value.code == 1
    assert llm.advertisers.call_count == 1
    llm.client.close.assert_called_once()
    report = json.loads(output.read_text())
    assert report["unresolved"] == 2 and report["llm_calls"] == 1
    assert all(row["error"] == "llm_auth_failed" for row in report["results"])
    assert "must not be logged" not in output.read_text() + capsys.readouterr().out


@pytest.mark.parametrize("cycle", [False, True])
def test_frozen_alias_conflict_is_unresolved_even_without_model_diagnostics(cycle):
    text = "가온과 나래의 서비스 다온 관계 안내와 세 업체의 가입 혜택입니다."
    value = case(expected=["가온", "나래", "다온"], text=text)
    rows = [item(name, text) for name in value["expected_public"]]
    for index, child in enumerate(["나래", "가온"] if cycle else ["다온", "다온"]):
        rows[index]["aliases"] = [
            {
                "name": child,
                "kind": "SERVICE_ALIAS",
                "source_field": "description",
                "excerpt": text,
            }
        ]
    report = grade([value], {value["id"]: {"advertisers": rows}})
    result = report["results"][0]
    assert result["missing"] == [] and result["extra"] == []
    assert result["unresolved"] is True
    assert report["unresolved"] == 1 and report["passed"] == 0


def test_frozen_unique_alias_duplicate_can_be_repaired_without_quality_failure():
    text = "가온이 운영하는 서비스 나래의 가입 혜택입니다. https://narae.example/join"
    value = case(expected=["가온"], text=text)
    value.update(
        expected_aliases=[["가온", "나래"]], expected_links=[["가온", "https://narae.example/join"]]
    )
    parent = item(
        "가온",
        text,
        aliases=[
            {
                "name": "나래",
                "kind": "SERVICE_ALIAS",
                "source_field": "description",
                "excerpt": text,
            }
        ],
    )
    child = item("나래", text, link_indexes=[0])
    report = grade([value], {value["id"]: {"advertisers": [parent, child]}})
    assert report["passed"] == 1 and report["unresolved"] == 0
    assert (report["expected"], report["matched"], report["predicted"]) == (1, 1, 1)


@pytest.mark.parametrize("reverse", [False, True])
def test_frozen_same_name_role_conflict_keeps_recall_but_is_unresolved(reverse):
    text = "가온 제휴 수수료 안내와 가온 유료광고 구매 혜택입니다."
    value = case(expected=["가온"], text=text)
    rows = [item("가온", text, kind="AFFILIATE"), item("가온", text, kind="PAID")]
    result = grade([value], {value["id"]: {"advertisers": rows[::-1] if reverse else rows}})
    assert (result["expected"], result["matched"], result["predicted"]) == (1, 1, 1)
    assert result["unresolved"] == 1 and result["passed"] == 0
    assert result["results"][0]["error"] == ""


@pytest.mark.parametrize("reverse", [False, True])
def test_frozen_same_name_scope_ambiguity_is_unresolved_even_with_correct_name_and_links(reverse):
    text = "가온 서울 매장 할인 https://seoul-cafe.example/offer 가온 부산 매장 예약 https://busan-cafe.example/offer"
    value = case(expected=["가온"], text=text)
    value["expected_links"] = [
        ["가온", "https://seoul-cafe.example/offer"],
        ["가온", "https://busan-cafe.example/offer"],
    ]
    rows = [item("가온", text, link_indexes=[0]), item("가온", text, link_indexes=[1])]
    result = grade([value], {"many": {"advertisers": rows[::-1] if reverse else rows}})
    assert (result["expected"], result["predicted"], result["matched"]) == (1, 1, 1)
    assert result["unresolved"] == 1 and result["passed"] == 0
    assert result["results"][0]["missing_links"] == result["results"][0]["wrong_links"] == []


@pytest.mark.parametrize("layout", ["checkout", "worktree", "packaged"])
def test_artifact_root_protects_checkout_worktree_and_packaged_sources(
    monkeypatch, tmp_path, layout
):
    root = tmp_path / layout
    runtime = root if layout == "packaged" else root / "ptr_django"
    source = runtime / "automation" / "collector" / "advertiser_eval.py"
    source.parent.mkdir(parents=True)
    if layout == "checkout":
        (root / ".git").mkdir()
    elif layout == "worktree":
        (root / ".git").write_text("gitdir: /synthetic/worktrees/fixture")
    monkeypatch.setattr(advertiser_eval, "__file__", str(source))
    assert advertiser_eval._artifact_root() == root.resolve()
    for destination in (root / "report.json", source.parent / "report.json"):
        with pytest.raises(ValueError, match="artifact_inside_repository"):
            advertiser_eval._output_path(destination)
        assert not destination.exists()
    external = tmp_path / "private" / "report.json"
    assert advertiser_eval._output_path(external) == external.resolve()
    assert not external.exists() and stat.S_IMODE(external.parent.stat().st_mode) == 0o700


def test_absolute_packaged_app_root_allows_external_report_and_rejects_source_symlink(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(advertiser_eval, "__file__", "/app/automation/collector/advertiser_eval.py")
    assert advertiser_eval._artifact_root() == Path("/app")
    with pytest.raises(ValueError, match="artifact_inside_repository"):
        advertiser_eval._output_path("/app/report-not-created.json")
    external = tmp_path / "report.json"
    assert advertiser_eval._output_path(external) == external.resolve()
    source_alias = tmp_path / "source-link"
    source_alias.symlink_to("/app", target_is_directory=True)
    with pytest.raises(ValueError, match="artifact_inside_repository"):
        advertiser_eval._output_path(source_alias / "report-not-created.json")
    assert not external.exists()


def test_packaged_runtime_offline_cli_still_creates_private_report_without_provider(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(advertiser_eval, "__file__", "/app/automation/collector/advertiser_eval.py")
    fixture = case(expected=["가온"])
    predictions = {"many": {"advertisers": [item("가온", fixture["record"]["description"])]}}
    output = tmp_path / "private" / "report.json"
    provider = cli_arguments(monkeypatch, tmp_path, [fixture], output, predictions=predictions)
    advertiser_eval.main()
    provider.assert_not_called()
    assert stat.S_IMODE(output.stat().st_mode) == 0o600
    assert stat.S_IMODE(output.parent.stat().st_mode) == 0o700
    assert json.loads(output.read_text())["passed"] == 1


def test_cli_exclusive_reservation_keeps_concurrently_created_target_and_never_starts_provider(
    monkeypatch, tmp_path
):
    output = tmp_path / "report.json"
    provider = cli_arguments(monkeypatch, tmp_path, [case()], output)
    original = advertiser_eval._output_path

    def create_after_validation(value):
        path = original(value)
        path.write_text("concurrent artifact preserved")
        return path

    monkeypatch.setattr(advertiser_eval, "_output_path", create_after_validation)
    with pytest.raises(SystemExit, match="eval_artifact_unavailable"):
        advertiser_eval.main()
    provider.assert_not_called()
    assert output.read_text() == "concurrent artifact preserved"
