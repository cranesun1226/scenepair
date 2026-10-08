from unittest.mock import Mock

import pytest

from automation.collector import validation_sample as sample
from automation.collector.tests.test_automatic import record


def test_plan_is_fixed_and_excludes_old_ids():
    plan = sample.make_plan(["old", "old"])
    assert plan["target"] == 100 and plan["exclude_ids"] == ["old"]
    assert plan["publish"] is False


def test_select_freezes_all_eligible_videos_without_success_bias(monkeypatch):
    rows = {f"v{i:010d}": {**record(), "video_id": f"v{i:010d}"} for i in range(150)}
    ids = list(rows)
    rows[ids[1]]["views"] = 1
    rows[ids[2]]["paid_promotion"] = False
    rows[ids[3]].update(title="English", description="English", default_audio_language="en")
    client = Mock()
    client.search.return_value.list.return_value.execute.side_effect = [
        {"items": [{"id": {"videoId": vid}} for vid in ids[n : n + 50]], "nextPageToken": str(n)}
        for n in (0, 50, 100)
    ]
    monkeypatch.setattr(sample, "details", lambda client, ids, tags: [rows[vid] for vid in ids])
    result = sample.select(sample.make_plan([ids[0]]), client)
    assert len(result["records"]) == 100
    assert not set(ids[:4]) & {r["video_id"] for r in result["records"]}
    assert client.search.return_value.list.call_args.kwargs["videoPaidProductPlacement"] == "true"
    assert "q" not in client.search.return_value.list.call_args.kwargs


def test_short_sample_fails_without_pretending_one_hundred():
    client = Mock()
    client.search.return_value.list.return_value.execute.return_value = {"items": []}
    with pytest.raises(ValueError, match="insufficient_unseen_sample"):
        sample.select(sample.make_plan([]), client)


def test_artifact_is_private_and_cannot_replace_previous_sample(tmp_path):
    path = tmp_path / "sample.json"
    sample.save(path, {"records": []})
    assert path.stat().st_mode & 0o777 == 0o600
    with pytest.raises(ValueError, match="artifact_exists"):
        sample.save(path, {})


def test_artifact_inside_source_is_rejected():
    from pathlib import Path

    with pytest.raises(ValueError, match="artifact_inside_repository"):
        sample.save(Path(sample.__file__).parent / "synthetic-sample.json", {})
