from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from automation.collector import (
    advertiser_policy,
    main,
    research,
    research_bundle,
    research_detector,
    server_worker,
    sheets_client,
)
from automation.collector.research_store import Store


@pytest.fixture(autouse=True)
def no_live_approval_connection(monkeypatch):
    monkeypatch.delenv("RESEARCH_API_ORIGIN", raising=False)
    monkeypatch.delenv("RESEARCH_API_TOKEN", raising=False)
    monkeypatch.setenv("YOUTUBE_EXTRACTION_APPROVED", "true")


@pytest.mark.parametrize(
    "state",
    [
        {},
        {"approved": False, "scope": advertiser_policy.ADVERTISER_SCOPE},
        {"approved": True, "scope": "analytics-only"},
        {"approved": 1, "scope": advertiser_policy.ADVERTISER_SCOPE},
    ],
)
def test_generic_worker_flag_or_wrong_server_scope_never_approves(state):
    remote = Mock()
    remote.post.return_value = {"ready": True, "advertiser_derivation": state}
    with pytest.raises(ValueError):
        advertiser_policy.require_server_approval(remote)
    remote.post.assert_called_once_with("approval", {})


def test_valid_server_scope_and_unavailability_are_distinguished():
    remote = Mock()
    remote.post.return_value = {
        "advertiser_derivation": {"approved": True, "scope": advertiser_policy.ADVERTISER_SCOPE}
    }
    advertiser_policy.require_server_approval(remote)
    remote.post.side_effect = RuntimeError("do-not-expose-token")
    with pytest.raises(ValueError, match="승인 상태") as error:
        advertiser_policy.require_server_approval(remote)
    assert "do-not-expose-token" not in str(error.value)


@pytest.mark.parametrize(
    "entrypoint",
    [
        lambda: research.perform(None, None, None, None, extraction=True),
        lambda: server_worker.collect(None, None, None, None, None, None, extraction=True),
        lambda: research_bundle.export_bundle(None, None, [], []),
        lambda: research_bundle.write_part(None, None, None, [], [], {}, 1, 1),
        lambda: research_detector.suggestions({}, enabled=True),
        lambda: Store.save_proposal(None, {}, "", None, ""),
    ],
)
def test_direct_derivation_and_export_calls_fail_before_side_effects(entrypoint):
    with pytest.raises(ValueError, match="내부 API"):
        entrypoint()


def test_legacy_dry_run_is_held_before_youtube_or_output(monkeypatch, capsys):
    monkeypatch.setattr(main, "parse_args", lambda: SimpleNamespace(mode="search", dry_run=True))
    monkeypatch.setattr(main.config, "load_settings", lambda: SimpleNamespace())
    collect = Mock(side_effect=AssertionError("YouTube call forbidden"))
    monkeypatch.setattr(main, "collect", collect)
    with pytest.raises(SystemExit, match="내부 API"):
        main.main()
    collect.assert_not_called()
    assert capsys.readouterr().out == ""


def test_sheets_write_is_held_but_existing_raw_ids_can_be_read():
    sheet = Mock()
    sheet.col_values.return_value = ["videoId", "TEST0000000"]
    assert sheets_client.get_existing_video_ids(sheet) == {"TEST0000000"}
    with pytest.raises(ValueError):
        sheets_client.append_rows(sheet, [["synthetic derived brand"]])
    with pytest.raises(ValueError):
        sheets_client.ensure_headers(sheet)
    sheet.append_rows.assert_not_called()
    sheet.update.assert_not_called()


def test_purge_and_raw_record_conversion_remain_available(tmp_path, monkeypatch):
    monkeypatch.setenv("RESEARCH_DATA_DIR", str(tmp_path))
    research.main(SimpleNamespace(mode="purge", dry_run=False), SimpleNamespace())
    record = research.video_record(
        {"id": "TEST0000000", "snippet": {"title": "synthetic raw title"}}, {}
    )
    assert record["title"] == "synthetic raw title"


@pytest.mark.parametrize("revoke_during", ["collect", "extract"])
def test_legacy_revocation_during_work_blocks_derivation_or_output(
    monkeypatch, capsys, revoke_during
):
    approved = {"value": True}

    def require():
        if not approved["value"]:
            raise ValueError("목적별 승인 철회")

    def collect(*args):
        if revoke_during == "collect":
            approved["value"] = False
        return [
            {"videoId": "RACE0000001", "title": "합성 유료광고", "description": "합성 유료광고"}
        ]

    def extract(*args):
        approved["value"] = False
        return ["노출되면 안 되는 파생 브랜드"]

    monkeypatch.setattr(main, "parse_args", lambda: SimpleNamespace(mode="search", dry_run=True))
    monkeypatch.setattr(main.config, "load_settings", lambda: SimpleNamespace())
    monkeypatch.setattr(main.config, "validate_for_collect", lambda _: None)
    monkeypatch.setattr(main.advertiser_policy, "require_server_approval", require)
    monkeypatch.setattr(main, "collect", collect)
    monkeypatch.setattr(main, "is_paid_ad", lambda *args: (True, ["유료광고"]))
    detector = Mock(side_effect=extract)
    monkeypatch.setattr(main, "extract_advertisers", detector)
    with pytest.raises(ValueError, match="승인 철회"):
        main.main()
    output = capsys.readouterr().out
    assert "파생 브랜드" not in output
    assert "[판별]" not in output
    if revoke_during == "collect":
        detector.assert_not_called()
