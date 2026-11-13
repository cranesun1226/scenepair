import copy
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from automation.collector.research_store import Store, utcnow
from automation.collector.server_worker import process, purge


@pytest.mark.parametrize("kind", ["research", "enrich", "unknown"])
def test_retired_workflow_never_opens_store_or_calls_provider(tmp_path, monkeypatch, kind):
    from automation.collector import server_worker

    remote = Mock()
    monkeypatch.setattr(server_worker, "Store", Mock(side_effect=AssertionError("no store")))
    provider = Mock(side_effect=AssertionError("no API"))
    job = {
        "id": "old-job",
        "lease_token": "old-lease",
        "kind": kind,
        "options": {"policy_version": 2},
        "checkpoint": {"run_id": "retained-run"},
    }
    before = copy.deepcopy(job)
    process(remote, job, tmp_path, SimpleNamespace(youtube_api_key="synthetic"), provider)
    remote.post.assert_called_once_with(
        "finish",
        {
            "job_id": "old-job",
            "lease_token": "old-lease",
            "status": "STOPPED",
            "reason": "retired_workflow",
        },
    )
    assert job == before
    provider.assert_not_called()
    assert list(tmp_path.iterdir()) == []


def test_idle_purge_clears_expired_outbox_and_api_raw(tmp_path):
    with Store(tmp_path / "job") as store:
        store.connection.execute(
            "CREATE TABLE outbox (id TEXT PRIMARY KEY, content BLOB, digest TEXT, expires_at TEXT)"
        )
        old = (utcnow() - timedelta(days=31)).isoformat()
        store.connection.execute("INSERT INTO outbox VALUES ('batch',X'01','digest',?)", (old,))
        store.save_video({"video_id": "ABCDEFGHIJK", "fetched_at": old})
        store.connection.commit()
    purge(tmp_path)
    with Store(tmp_path / "job") as store:
        assert store.connection.execute("SELECT count(*) FROM outbox").fetchone()[0] == 0
        assert store.video("ABCDEFGHIJK") is None


@pytest.mark.parametrize("fresh_cleanup", [True, False])
def test_claim_reuses_only_the_store_cleaned_in_the_same_poll(tmp_path, monkeypatch, fresh_cleanup):
    from automation.collector import automatic_worker

    directory = tmp_path / "automatic"
    with Store(directory) as store:
        store.save_video(
            {"video_id": "ABCDEFGHIJK", "fetched_at": (utcnow() - timedelta(days=31)).isoformat()}
        )
        store.connection.execute(
            "CREATE TABLE outbox (id TEXT PRIMARY KEY, content BLOB, digest TEXT, expires_at TEXT)"
        )
        store.connection.execute(
            "INSERT INTO outbox VALUES ('expired',X'01','digest',?)",
            ((utcnow() - timedelta(days=1)).isoformat(),),
        )
        store.connection.commit()
    original = Store.purge
    cleanups = []

    def cleanup(store):
        cleanups.append(store.directory)
        original(store)

    monkeypatch.setattr(Store, "purge", cleanup)
    purged = purge(tmp_path) if fresh_cleanup else {tmp_path / "other-store"}

    def run(remote, job, store, *args):
        assert store.video("ABCDEFGHIJK") is None
        assert store.connection.execute("SELECT count(*) FROM outbox").fetchone()[0] == 0
        return "COMPLETE", ""

    monkeypatch.setattr(automatic_worker, "run_automatic", run)
    remote = Mock()
    remote.post.return_value = {"stop": False}
    process(
        remote,
        {"kind": "automatic", "id": "auto-job", "lease_token": "lease"},
        tmp_path,
        SimpleNamespace(youtube_api_key="synthetic"),
        lambda key: Mock(),
        purged_directories=purged,
    )
    assert cleanups == [directory.resolve()]
    assert remote.post.call_args.args[0] == "finish"


def test_locked_store_is_not_marked_as_cleaned(tmp_path):
    with Store(tmp_path / "automatic") as store, store.locked():
        assert store.directory not in purge(tmp_path)


def test_cleanup_result_is_reused_across_claims_until_the_next_hour(tmp_path, monkeypatch):
    from automation.collector import server_worker

    event = server_worker.threading.Event()
    monkeypatch.setattr(event, "wait", lambda *args: event.is_set())
    monkeypatch.setattr(server_worker, "SHUTDOWN", event)
    monkeypatch.setattr(server_worker.time, "monotonic", lambda: 4000)
    monkeypatch.setattr(server_worker.config, "load_settings", lambda: Mock())
    remote = Mock()
    remote.post.side_effect = [None, {"kind": "automatic"}, {"kind": "automatic"}]
    monkeypatch.setattr(server_worker, "Remote", Mock(return_value=remote))
    monkeypatch.setattr(server_worker, "Path", lambda *args: tmp_path / "progress")
    directories = {tmp_path / "automatic"}
    cleanup = Mock(return_value=directories)
    monkeypatch.setattr(server_worker, "purge", cleanup)
    observed = []

    def process(*args, purged_directories):
        observed.append(purged_directories)
        if len(observed) == 2:
            event.set()

    monkeypatch.setattr(server_worker, "process", process)
    server_worker.main()
    assert observed == [directories, directories]
    cleanup.assert_called_once()


def test_startup_claims_before_cleanup_and_reuses_only_completed_cleanup(tmp_path, monkeypatch):
    from automation.collector import server_worker

    event = server_worker.threading.Event()
    monkeypatch.setattr(event, "wait", lambda *args: event.is_set())
    monkeypatch.setattr(server_worker, "SHUTDOWN", event)
    monkeypatch.setattr(server_worker.config, "load_settings", lambda: Mock())
    remote = Mock()
    remote.post.return_value = {"kind": "automatic"}
    monkeypatch.setattr(server_worker, "Remote", Mock(return_value=remote))
    monkeypatch.setattr(server_worker, "Path", lambda *args: tmp_path / "progress")
    cleanup = Mock(side_effect=AssertionError("Startup cleanup must be leased"))
    monkeypatch.setattr(server_worker, "purge", cleanup)
    observed = []
    directory = (tmp_path / "automatic").resolve()

    def process(*args, purged_directories):
        observed.append(set(purged_directories))
        # Actual process adds the store only after locked cleanup completes.
        purged_directories.add(directory)
        if len(observed) == 2:
            event.set()

    monkeypatch.setattr(server_worker, "process", process)
    server_worker.main()
    assert observed == [set(), {directory}]
    cleanup.assert_not_called()


def test_lease_is_renewed_during_slow_cleanup_before_analysis(tmp_path, monkeypatch):
    from automation.collector import automatic_worker, server_worker

    cleaning = server_worker.threading.Event()
    renewed = server_worker.threading.Event()
    original_pulse = server_worker.LeaseHeartbeat
    monkeypatch.setattr(
        server_worker,
        "LeaseHeartbeat",
        lambda callback, stats: original_pulse(callback, stats, interval=0.01),
    )

    def cleanup(store):
        cleaning.set()
        assert renewed.wait(2), "the lease must remain active while storage cleanup runs"

    def post(operation, body):
        if operation == "heartbeat":
            assert body["checkpoint"] == {"run_id": "preserved"}
            if cleaning.is_set():
                renewed.set()
        return {"stop": False}

    monkeypatch.setattr(Store, "purge", cleanup)
    monkeypatch.setattr(automatic_worker, "run_automatic", Mock(return_value=("COMPLETE", "")))
    remote = Mock()
    remote.post.side_effect = post
    process(
        remote,
        {
            "kind": "automatic",
            "id": "same-job",
            "lease_token": "same-lease",
            "checkpoint": {"run_id": "preserved"},
        },
        tmp_path,
        SimpleNamespace(youtube_api_key="synthetic"),
        lambda key: Mock(),
    )
    assert renewed.is_set()
    assert remote.post.call_args.args[0] == "finish"


@pytest.mark.parametrize(
    "outcome", [("COMPLETE", ""), ("PARTIAL", "analysis_pending"), ("PARTIAL", "quotaExceeded")]
)
def test_automatic_runtime_keeps_finish_and_closes_store(tmp_path, monkeypatch, outcome):
    import sqlite3

    from automation.collector import automatic_worker, server_worker

    opened = []

    def open_store(directory):
        value = Store(directory)
        opened.append(value)
        return value

    monkeypatch.setattr(server_worker, "Store", open_store)
    runner = Mock(return_value=outcome)
    monkeypatch.setattr(automatic_worker, "run_automatic", runner)
    remote = Mock()
    remote.post.return_value = {"stop": False}
    process(
        remote,
        {"kind": "automatic", "id": "auto-job", "lease_token": "lease"},
        tmp_path,
        SimpleNamespace(youtube_api_key="synthetic"),
        lambda key: Mock(),
    )
    runner.assert_called_once()
    finish = [call.args[1] for call in remote.post.call_args_list if call.args[0] == "finish"]
    assert len(finish) == 1 and (finish[0]["status"], finish[0]["reason"]) == outcome
    assert len(opened) == 1
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        opened[0].connection.execute("SELECT 1")


@pytest.mark.parametrize(
    "reason,status,category", [("api_error", 404, None), ("temporary_api_error", 429, "HTTP429")]
)
def test_provider_failure_logs_safe_diagnostics_and_preserves_finish_contract(
    tmp_path, monkeypatch, capsys, reason, status, category
):
    import json

    from automation.collector import automatic_worker
    from automation.collector.research import APIError

    monkeypatch.setattr(
        automatic_worker,
        "run_automatic",
        Mock(
            side_effect=APIError(
                reason, resource="playlistItems", http_status=status, category=category
            )
        ),
    )
    remote = Mock()
    remote.post.return_value = {"stop": False}
    process(
        remote,
        {"kind": "automatic", "id": "auto-job", "lease_token": "synthetic-secret"},
        tmp_path,
        SimpleNamespace(youtube_api_key="synthetic-api-key"),
        lambda key: Mock(),
    )
    output = capsys.readouterr().out
    assert "synthetic-secret" not in output and "synthetic-api-key" not in output
    assert json.loads(output) == {
        "stage": "youtube",
        "reason": reason,
        "resource": "playlistItems",
        "http_status": status,
        "category": category,
    }
    finish = remote.post.call_args.args[1]
    assert finish["reason"] == ("network_error" if status == 429 else reason)
    assert finish["status"] == ("PARTIAL" if status == 429 else "FAILED")
    assert "diagnostics" not in finish


def test_heartbeat_snapshots_and_throttles_without_suppressing_failure():
    from automation.collector.server_worker import LeaseHeartbeat, Stopped

    callback = Mock()
    stats = {"videos": 1}
    pulse = LeaseHeartbeat(callback, stats)
    pulse(stats, {"run_id": "same"})
    for _ in range(100):
        stats["videos"] += 1
        pulse(stats)
    assert callback.call_count == 1
    assert pulse.stats["videos"] == 101
    stats["videos"] = 999
    assert pulse.stats["videos"] == 101
    pulse.failure = Stopped()
    with pytest.raises(Stopped):
        pulse(stats)


@pytest.mark.parametrize("shutdown", [False, True])
def test_process_shutdown_hands_off_but_operator_stop_stays_stopped(
    tmp_path, monkeypatch, shutdown
):
    from automation.collector import automatic_worker, server_worker

    event = server_worker.threading.Event()
    if shutdown:
        event.set()
    monkeypatch.setattr(server_worker, "SHUTDOWN", event)
    monkeypatch.setattr(automatic_worker, "run_automatic", Mock(return_value=("COMPLETE", "")))
    remote = Mock()
    remote.post.return_value = {"stop": not shutdown}
    process(
        remote,
        {"kind": "automatic", "id": "auto-job", "lease_token": "lease"},
        tmp_path,
        SimpleNamespace(youtube_api_key="synthetic"),
        lambda key: Mock(),
    )
    finish = [call.args[1] for call in remote.post.call_args_list if call.args[0] == "finish"]
    assert len(finish) == 1
    if shutdown:
        assert (finish[0]["status"], finish[0]["reason"]) == ("PARTIAL", "network_error")
        assert finish[0]["interrupted"] is True
    else:
        assert (finish[0]["status"], finish[0]["reason"]) == ("STOPPED", "operator_stopped")
        assert "interrupted" not in finish[0]


def test_handoff_stats_add_counters_but_replace_live_gauges(tmp_path, monkeypatch):
    from automation.collector import automatic_worker

    def runner(remote, job, store, client, budget, pulse):
        pulse(budget.stats, {"run_id": "same-run"})
        budget.stats.update(
            api_calls=2,
            llm_input_tokens=5,
            analysis_pending=3,
            analysis_inflight=0,
            analysis_peak_inflight=2,
        )
        pulse(budget.stats, {"run_id": "next-checkpoint"})
        return "PARTIAL", "analysis_pending"

    monkeypatch.setattr(automatic_worker, "run_automatic", runner)
    remote = Mock()
    remote.post.return_value = {"stop": False}
    process(
        remote,
        {
            "kind": "automatic",
            "id": "auto-job",
            "lease_token": "lease",
            "stats": {
                "api_calls": 9,
                "videos": 12,
                "llm_input_tokens": 100,
                "analysis_pending": 10,
                "analysis_inflight": 8,
                "analysis_peak_inflight": 8,
            },
        },
        tmp_path,
        SimpleNamespace(youtube_api_key="synthetic"),
        lambda key: Mock(),
    )
    reported = [call.args[1]["stats"] for call in remote.post.call_args_list]
    assert all(s["api_calls"] >= 9 and s["llm_input_tokens"] >= 100 for s in reported)
    assert reported[-1]["api_calls"] == 11
    assert reported[-1]["videos"] == 12
    assert reported[-1]["llm_input_tokens"] == 105
    assert reported[-1]["analysis_pending"] == 3
    assert reported[-1]["analysis_inflight"] == 0
    assert reported[-1]["analysis_peak_inflight"] == 8


def test_new_supply_diagnostics_keep_existing_server_heartbeat_and_finish_contract(
    tmp_path, monkeypatch
):
    from pathlib import Path

    from automation.collector import automatic_worker, server_worker

    monkeypatch.setattr(
        server_worker,
        "Path",
        lambda value: (
            tmp_path / "progress" if str(value) == "/tmp/collector-progress" else Path(value)
        ),
    )

    def runner(remote, job, store, client, budget, pulse):
        budget.stats.update(
            llm_calls=2,
            supply_funnel=[{"videos": 1}],
            search_eligible=3,
            detail_cache_hits=2,
            recovery_scheduled=1,
            youtube_comment_calls=6,
            youtube_acquisition_calls=2,
        )
        pulse(budget.stats, {"run_id": "existing-checkpoint"})
        return "PARTIAL", "analysis_pending"

    monkeypatch.setattr(automatic_worker, "run_automatic", runner)
    remote = Mock()
    remote.post.return_value = {"stop": False}
    process(
        remote,
        {"kind": "automatic", "id": "auto-job", "lease_token": "lease", "stats": {"llm_calls": 5}},
        tmp_path,
        SimpleNamespace(youtube_api_key="synthetic"),
        lambda key: Mock(),
    )
    for call in remote.post.call_args_list:
        body = call.args[1]
        if call.args[0] in {"heartbeat", "finish"}:
            assert body["stats"]["llm_calls"] in {5, 7}
            assert all(type(v) is int for v in body["stats"].values())
            assert "supply_funnel" not in body["stats"] and "search_eligible" not in body["stats"]
            assert "youtube_comment_calls" not in body["stats"]
            assert "youtube_acquisition_calls" not in body["stats"]
    assert remote.post.call_args.args[1]["stats"]["llm_calls"] == 7


@pytest.mark.parametrize("code", [5, 6, 517])
def test_sqlite_lock_contention_hands_off_same_checkpoint(tmp_path, monkeypatch, capsys, code):
    import sqlite3

    from automation.collector import automatic_worker

    error = sqlite3.OperationalError("synthetic-secret must never be logged")
    error.sqlite_errorcode, error.sqlite_errorname = code, "SQLITE_BUSY"
    monkeypatch.setattr(automatic_worker, "run_automatic", Mock(side_effect=error))
    remote = Mock()
    remote.post.return_value = {"stop": False}
    job = {
        "kind": "automatic",
        "id": "auto-job",
        "lease_token": "synthetic-lease",
        "checkpoint": {"run_id": "retained-run"},
    }
    before = copy.deepcopy(job)
    process(
        remote, job, tmp_path, SimpleNamespace(youtube_api_key="synthetic-key"), lambda _: Mock()
    )
    finish = remote.post.call_args.args[1]
    assert (finish["status"], finish["reason"], finish["interrupted"]) == (
        "PARTIAL",
        "network_error",
        True,
    )
    assert job == before
    output = capsys.readouterr().out
    assert "synthetic-secret" not in output and "synthetic-key" not in output
    assert "synthetic-lease" not in output
    assert __import__("json").loads(output)["sqlite_errorcode"] == code


@pytest.mark.parametrize("code", [8, 11])
def test_permanent_sqlite_failure_is_not_reclassified_as_lock_contention(
    tmp_path, monkeypatch, code
):
    import sqlite3

    from automation.collector import automatic_worker

    error = sqlite3.OperationalError("synthetic-error")
    error.sqlite_errorcode = code
    monkeypatch.setattr(automatic_worker, "run_automatic", Mock(side_effect=error))
    remote = Mock()
    remote.post.return_value = {"stop": False}
    with pytest.raises(sqlite3.OperationalError):
        process(
            remote,
            {"kind": "automatic", "id": "auto-job", "lease_token": "lease"},
            tmp_path,
            SimpleNamespace(youtube_api_key="synthetic-key"),
            lambda _: Mock(),
        )
    assert not any(c.args[0] == "finish" for c in remote.post.call_args_list)
