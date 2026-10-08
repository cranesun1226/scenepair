import json
from unittest.mock import Mock

import pytest

from automation.collector.automatic_llm import LLMError
from automation.collector.automatic_worker import AutomaticCache
from automation.collector.decision_shadow import evaluate, load_records, output_directory, summarize
from automation.collector.research_store import Store, stamp


def records():
    return [{"video_id": "abcdefghijk", "description": "브랜드A 광고", "fetched_at": stamp()}]


def model():
    llm = Mock()
    llm.calls = []
    return llm


def setup_reviews(monkeypatch):
    baseline = Mock(return_value={"findings": [{"brand": "브랜드A", "relation": "ADVERTISEMENT"}]})
    new = Mock(return_value={"findings": [], "shadow_only": True})
    monkeypatch.setattr("automation.collector.decision_shadow.review_links", baseline)
    monkeypatch.setattr("automation.collector.decision_shadow.review_decisions", new)
    return baseline, new


def test_identical_input_resume_does_not_repeat_calls(tmp_path, monkeypatch):
    baseline, new = setup_reviews(monkeypatch)
    rows = records()
    with Store(tmp_path) as store:
        cache = AutomaticCache(store)
        first = evaluate(rows, tmp_path, model(), model(), cache)
        again = evaluate(rows, tmp_path, model(), model(), cache)
    baseline.assert_called_once()
    new.assert_called_once()
    assert first == again
    assert first[0]["comparison"]["disagreement"] is True
    assert (tmp_path / "comparison.json").stat().st_mode & 0o777 == 0o600
    assert summarize(first)["accuracy"] == "NOT_MEASURED"


def test_input_change_recalculates_both_stages(tmp_path, monkeypatch):
    baseline, new = setup_reviews(monkeypatch)
    rows = records()
    with Store(tmp_path) as store:
        cache = AutomaticCache(store)
        evaluate(rows, tmp_path, model(), model(), cache)
        evaluate([{**rows[0], "description": "new source"}], tmp_path, model(), model(), cache)
    assert baseline.call_count == new.call_count == 2


def test_failed_unknown_request_held_until_explicit_retry(tmp_path, monkeypatch):
    baseline, new = setup_reviews(monkeypatch)
    new.side_effect = LLMError("decision_request_failed")
    rows = records()
    with Store(tmp_path) as store:
        cache = AutomaticCache(store)
        first = evaluate(rows, tmp_path, model(), model(), cache)
        second = evaluate(rows, tmp_path, model(), model(), cache)
        assert first == second
        assert first[0]["comparison"]["disagreement"] is None
        assert new.call_count == 1
        new.side_effect = None
        evaluate(rows, tmp_path, model(), model(), cache, retry_failed=True)
        assert new.call_count == 2
        baseline.assert_called_once()


def test_stale_and_duplicate_samples_rejected(tmp_path):
    path = tmp_path / "sample.json"
    path.write_text(json.dumps(records() * 2))
    with pytest.raises(ValueError, match="invalid_sample_video"):
        load_records(path)
    path.write_text(json.dumps([{**records()[0], "fetched_at": "2020-01-01T00:00:00+00:00"}]))
    with pytest.raises(ValueError, match="expired_sample_source"):
        load_records(path)


def test_comparison_cannot_write_inside_git_repository(tmp_path):
    (tmp_path / ".git").mkdir()
    with pytest.raises(ValueError, match="output_must_be_outside_repository"):
        output_directory(tmp_path / "output")


def test_classification_failure_not_counted_as_no_advertiser(tmp_path, monkeypatch):
    _, new = setup_reviews(monkeypatch)
    new.return_value = {
        "findings": [],
        "classification_failed": True,
        "unresolved_links": [{"brand": "브랜드A"}],
    }
    with Store(tmp_path) as store:
        result = evaluate(records(), tmp_path, model(), model(), AutomaticCache(store))
    summary = summarize(result)
    assert summary["both_complete"] == 0
    assert summary["stage_failures"] == 1
    assert result[0]["decisions"]["result"]["unresolved_links"][0]["brand"] == "브랜드A"


def test_verification_failure_not_counted_as_complete(tmp_path, monkeypatch):
    baseline, _ = setup_reviews(monkeypatch)
    baseline.return_value = {"findings": [], "verification_failed": True}
    with Store(tmp_path) as store:
        result = evaluate(records(), tmp_path, model(), model(), AutomaticCache(store))
    assert result[0]["baseline"]["state"] == "FAILED"
    assert summarize(result)["both_complete"] == 0
    assert result[0]["comparison"]["disagreement"] is None


def test_retry_preserves_previous_paid_call_measurements(tmp_path, monkeypatch):
    baseline, _ = setup_reviews(monkeypatch)
    responses = model()

    def fail(*args):
        responses.calls.append({"api": "responses", "status": "FAILED", "usage": {}, "seconds": 1})
        raise LLMError("llm_request_failed")

    baseline.side_effect = fail
    rows = records()
    with Store(tmp_path) as store:
        cache = AutomaticCache(store)
        evaluate(rows, tmp_path, responses, model(), cache)
        baseline.side_effect = None
        result = evaluate(rows, tmp_path, responses, model(), cache, retry_failed=True)
    assert len(result[0]["baseline"]["calls"]) == 1
    assert len(result[0]["baseline"]["attempts"]) == 2
    assert summarize(result)["usage"]["baseline:responses"]["failed_requests"] == 1


def test_shared_contract_change_invalidates_algorithm_fingerprint(monkeypatch):
    from pathlib import Path

    from automation.collector.decision_shadow import algorithm_fingerprint

    previous = algorithm_fingerprint()
    read = Path.read_bytes

    def changed(path):
        return b"changed validator" if path.name == "automatic_contract.py" else read(path)

    monkeypatch.setattr(Path, "read_bytes", changed)
    assert algorithm_fingerprint() != previous


def test_expired_snapshots_and_comparison_are_deleted_by_store(tmp_path, monkeypatch):
    setup_reviews(monkeypatch)
    with Store(tmp_path) as store:
        evaluate(records(), tmp_path, model(), model(), AutomaticCache(store))
        store.connection.execute("UPDATE exports SET expires_at='2020-01-01T00:00:00+00:00'")
        store.connection.commit()
        store.purge()
    assert not (tmp_path / "abcdefghijk-input.json").exists()
    assert not (tmp_path / "comparison.json").exists()


def test_hundred_video_checkpoint_and_resume_without_api_calls(tmp_path, monkeypatch):
    baseline, new = setup_reviews(monkeypatch)
    rows = [{**records()[0], "video_id": f"v{index:010d}"} for index in range(100)]
    with Store(tmp_path) as store:
        cache = AutomaticCache(store)
        result = evaluate(rows, tmp_path, model(), model(), cache)
        assert summarize(result)["both_complete"] == 100
        assert baseline.call_count == new.call_count == 100
        restarted = evaluate(rows, tmp_path, model(), model(), cache)
        assert restarted == result
        assert baseline.call_count == new.call_count == 100
    assert len(list(tmp_path.glob("*-input.json"))) == 100
