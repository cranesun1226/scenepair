import json
import threading
from unittest.mock import Mock

import httpx
import pytest

from automation.collector.automatic_limits import AutomaticBudget
from automation.collector.automatic_llm import ResearchLLM
from automation.collector.automatic_worker import run_automatic
from automation.collector.research_store import Store
from automation.collector.tests.test_automatic import queue, raw, record


@pytest.fixture(autouse=True)
def isolated_analysis(monkeypatch):
    monkeypatch.setenv("RESEARCH_LLM_APPROVED", "true")
    monkeypatch.setenv("RESEARCH_ANALYSIS_CONCURRENCY", "8")
    for name in (
        "extend_window",
        "schedule_refresh",
        "collect_known_uploads",
        "discover",
        "refresh_step",
    ):
        monkeypatch.setattr("automation.collector.automatic_worker." + name, lambda *args: "")
    monkeypatch.setattr(
        "automation.collector.automatic_worker.creator_comments", lambda *args: ([], [])
    )


def reply():
    return httpx.Response(
        200,
        headers={"x-ratelimit-limit-requests": "1000", "x-ratelimit-limit-tokens": "1000000"},
        json={
            "status": "completed",
            "model": "gpt-6-luna",
            "service_tier": "default",
            "usage": {
                "input_tokens": 100,
                "output_tokens": 20,
                "input_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 0},
            },
            "output": [
                {
                    "type": "message",
                    "content": [
                        {"type": "output_text", "text": json.dumps({"advertisers": [raw()]})}
                    ],
                }
            ],
        },
    )


def invoke(store, job, handler, monkeypatch, budget=None):
    llm = ResearchLLM(
        "synthetic", lambda _: None, httpx.Client(transport=httpx.MockTransport(handler))
    )
    monkeypatch.setattr("automation.collector.automatic_worker.ResearchLLM", lambda *args: llm)
    remote = Mock()
    remote.post.return_value = {"completed": 1}
    budget = budget or AutomaticBudget(lambda *args: None)
    result = run_automatic(remote, job, store, Mock(), budget, lambda *args: None)
    return result, remote, budget


def test_eight_http_calls_share_one_store_owner_and_publish_once(tmp_path, monkeypatch):
    lock = threading.Lock()
    barrier = threading.Barrier(8, timeout=5)
    calls = 0
    owner = threading.get_ident()

    def handler(request):
        nonlocal calls
        assert threading.get_ident() != owner
        with lock:
            calls += 1
            warmup = calls == 1
        if not warmup:
            barrier.wait()
        return reply()

    with Store(tmp_path) as store:
        original_save = store.save_job

        def save(*args):
            assert threading.get_ident() == owner
            return original_save(*args)

        monkeypatch.setattr(store, "save_job", save)
        _, job = queue(store, [{**record(), "video_id": f"VIDEO{i:06d}"} for i in range(9)])
        result, remote, budget = invoke(store, job, handler, monkeypatch)
        assert result == ("COMPLETE", "")
        assert calls == 9 and budget.stats["analysis_peak_inflight"] == 8
        assert remote.post.call_count == 9
        receipts = [call.args[1]["key"] for call in remote.post.call_args_list]
        assert len(set(receipts)) == 9
        assert store.connection.execute("SELECT count(*) FROM llm_calls").fetchone()[0] == 9


def test_transport_unknown_is_never_reissued_after_resume(tmp_path, monkeypatch):
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        raise httpx.ReadTimeout("synthetic", request=request)

    with Store(tmp_path) as store:
        run, job = queue(store, [record()])
        invoke(store, job, handler, monkeypatch)
        page = store.job(run["id"], "analysis:ABCDEFGHIJK")
        page.update(index=0, done=False)
        store.save_job(run["id"], page)
        invoke(store, job, handler, monkeypatch)
        assert calls == 1
        value = json.loads(store.connection.execute("SELECT payload FROM llm_calls").fetchone()[0])
        assert value["status"] == "UNKNOWN" and value["estimated_cost"] is None


@pytest.mark.parametrize("exception", ["Stopped", "Interrupted"])
def test_stop_drains_response_without_publishing_then_replays(tmp_path, monkeypatch, exception):
    import threading

    from automation.collector import server_worker

    interrupted = getattr(server_worker, exception)

    received = threading.Event()
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        received.set()
        return reply()

    def pulse(*args):
        if received.is_set():
            raise interrupted()

    with Store(tmp_path) as store:
        _, job = queue(store, [record()])
        llm = ResearchLLM(
            "synthetic", lambda _: None, httpx.Client(transport=httpx.MockTransport(handler))
        )
        monkeypatch.setattr("automation.collector.automatic_worker.ResearchLLM", lambda *args: llm)
        remote = Mock()
        remote.post.return_value = {"completed": 1}
        with pytest.raises(interrupted):
            run_automatic(remote, job, store, Mock(), AutomaticBudget(pulse), lambda *args: None)
        remote.post.assert_not_called()
        _, replay_remote, _ = invoke(store, job, handler, monkeypatch)
        assert calls == 1 and replay_remote.post.call_count == 1


def test_latest_source_preserves_other_refresh_records(tmp_path, monkeypatch):
    from datetime import timedelta

    from automation.collector.research_store import utcnow

    first = record()
    second = {**record(), "video_id": "SECOND00001"}
    calls = 0
    with Store(tmp_path) as store:
        run, job = queue(store, [])
        store.save_job(
            run["id"], {"key": "refresh:two", "records": [first, second], "index": 0, "done": False}
        )
        received = threading.Event()
        updated = False

        def handler(request):
            nonlocal calls
            calls += 1
            received.set()
            return reply()

        def pulse(*args):
            nonlocal updated
            if received.is_set() and not updated:
                store.save_video(
                    {
                        **first,
                        "description": first["description"] + " 새로운 안내",
                        "fetched_at": (utcnow() + timedelta(seconds=1)).isoformat(),
                    }
                )
                updated = True

        result, remote, _ = invoke(store, job, handler, monkeypatch, AutomaticBudget(pulse))
        assert result == ("COMPLETE", "")
        assert calls == 3 and remote.post.call_count == 2
        assert len(store.job(run["id"], "refresh:two")["records"]) == 2


def test_token_estimate_does_not_reject_large_request_before_provider(tmp_path, monkeypatch):
    from automation.collector.analysis_rate import RateGate

    ticks = iter(range(0, 10000, 61))
    monkeypatch.setattr(
        "automation.collector.automatic_worker.RateGate",
        lambda n: RateGate(n, clock=lambda: next(ticks)),
    )
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        response = reply()
        response.headers["x-ratelimit-limit-tokens"] = "40000"
        return response

    with Store(tmp_path) as store:
        large = {
            **record(),
            "video_id": "LARGEV00001",
            "description": record()["description"] + " 큰 원문" * 8000,
        }
        _, job = queue(store, [record(), large, {**record(), "video_id": "SMALLV00001"}])
        result, remote, _ = invoke(store, job, handler, monkeypatch)
        assert result == ("COMPLETE", "")
        assert calls == 3 and remote.post.call_count == 3
        assert store.connection.execute("SELECT count(*) FROM llm_calls").fetchone()[0] == 3


def test_provider_limits_are_used_fully_and_concurrency_is_configurable(monkeypatch):
    from automation.collector.analysis_rate import RateGate
    from automation.collector.config import analysis_concurrency

    monkeypatch.setenv("RESEARCH_ANALYSIS_CONCURRENCY", "16")
    assert analysis_concurrency() == 16
    gate = RateGate(16, clock=lambda: 0)
    assert gate.allowed(8, 9000)
    gate.observe({"rate_limits": {"limit-requests": 10, "limit-tokens": 10000}})
    assert gate.allowed(8, 9000)
    gate.dispatched(9000)
    assert gate.allowed(0, 1000)
    assert not gate.allowed(0, 1001)


@pytest.mark.parametrize("concurrency", [1, 8])
def test_initial_backfill_keeps_acquiring_while_ready_results_are_published(
    tmp_path, monkeypatch, concurrency
):
    from automation.collector.automatic_worker import AutomaticCache
    from automation.collector.server_worker import Interrupted

    monkeypatch.setenv("RESEARCH_ANALYSIS_CONCURRENCY", str(concurrency))
    monkeypatch.setenv("RESEARCH_BATCH_ENABLED", "false")
    acquired, published, requests = [], [], []
    with Store(tmp_path) as store:
        videos = [{**record(), "video_id": f"VIDEO{i:06d}"} for i in range(2)]
        run, job = queue(store, videos)
        job["options"]["channel_discovery_version"] = 1
        cache = AutomaticCache(store)
        cache.set("channel-backfill-pending", True)
        retained = {**record(), "video_id": "RETAINED001", "paid_promotion": False}
        store.save_video(retained)
        store.connection.execute(
            "INSERT INTO llm_calls VALUES ('prior','prior-fingerprint','{}','prior-time')"
        )
        store.connection.commit()

        def acquire(*args):
            acquired.append(len(published))
            args[5].stats["discovery_steps"] = len(acquired)
            assert len(acquired) < 500, "initial acquisition starved ready analysis"
            return ""

        def progress(*args):
            if len(published) == 2:
                raise Interrupted()

        def accept(operation, body):
            assert operation == "automatic-results"
            assert cache.get("channel-backfill-pending") is True
            published.append(body["result"]["record"]["video_id"])
            return {"completed": 1}

        def handler(request):
            requests.append(request)
            return reply()

        llm = ResearchLLM(
            "synthetic", lambda _: None, httpx.Client(transport=httpx.MockTransport(handler))
        )
        monkeypatch.setattr("automation.collector.automatic_worker.ResearchLLM", lambda *args: llm)
        monkeypatch.setattr("automation.collector.automatic_worker.collect_candidates", acquire)
        remote = Mock()
        remote.post.side_effect = accept
        with pytest.raises(Interrupted):
            run_automatic(remote, job, store, Mock(), AutomaticBudget(progress), progress)
        assert set(published) == {video["video_id"] for video in videos}
        assert len(requests) == 2
        assert acquired[0] == 0 and 1 in acquired
        assert cache.get("channel-backfill-pending") is True
        assert store.video(retained["video_id"]) == retained
        assert store.connection.execute(
            "SELECT fingerprint,payload FROM llm_calls WHERE id='prior'"
        ).fetchone() == ("prior-fingerprint", "{}")
        for video in videos:
            page = store.job(run["id"], "analysis:" + video["video_id"])
            assert page["done"] and not page.get("outbox")
