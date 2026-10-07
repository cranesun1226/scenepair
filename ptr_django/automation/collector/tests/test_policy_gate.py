from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from automation.collector import (
    advertiser_policy,
    research,
    research_bundle,
    research_detector,
    server_worker,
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


def test_purge_and_raw_record_conversion_remain_available(tmp_path, monkeypatch):
    monkeypatch.setenv("RESEARCH_DATA_DIR", str(tmp_path))
    research.main(SimpleNamespace(mode="purge", dry_run=False), SimpleNamespace())
    record = research.video_record(
        {"id": "TEST0000000", "snippet": {"title": "synthetic raw title"}}, {}
    )
    assert record["title"] == "synthetic raw title"
