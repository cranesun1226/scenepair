"""실제 저장소를 사용하는 run 인계·원장 재사용·YouTube 차단 회귀."""

import json
from datetime import timedelta
from unittest.mock import Mock

import pytest

from automation.collector.automatic_analysis import analysis_fingerprint, cached_comments
from automation.collector.automatic_backlog import inherit_analysis
from automation.collector.automatic_limits import AutomaticBudget
from automation.collector.automatic_usage import CallLedger
from automation.collector.automatic_worker import CACHE_VERSION, AutomaticCache, run_automatic
from automation.collector.research_store import Store, utcnow
from automation.collector.tests.test_automatic import model, queue, raw, record


@pytest.fixture
def independent_schedulers(monkeypatch):
    monkeypatch.setenv("RESEARCH_LLM_APPROVED", "true")
    monkeypatch.setenv("RESEARCH_ANALYSIS_CONCURRENCY", "8")
    monkeypatch.setattr(
        "automation.collector.automatic_worker.needs_comment_probe", lambda *args: True
    )
    for name in ("extend_window", "schedule_refresh", "refresh_step"):
        monkeypatch.setattr("automation.collector.automatic_worker." + name, lambda *args: "")
    monkeypatch.setattr(
        "automation.collector.automatic_worker.discover", lambda *args: "circuit_open"
    )


def test_transfer_preserves_progress_receipt_retry_and_batch_once(tmp_path):
    with Store(tmp_path) as store:
        source, _ = queue(store, [record(), {**record(), "video_id": "COMPLETED01"}])
        key = "analysis:ABCDEFGHIJK"
        page = store.job(source["id"], key)
        page.update(
            index=1,
            records=[record(), record()],
            retry_reason="llm_batch_pending",
            retry_at=(utcnow() + timedelta(minutes=5)).isoformat(),
            outbox={"key": "same-receipt", "result": {"record": record()}},
            outbox_algorithm=CACHE_VERSION,
            validation_feedback={"instruction": "existing"},
        )
        store.save_job(source["id"], page)
        done = store.job(source["id"], "analysis:COMPLETED01")
        done.update(done=True, index=1)
        store.save_job(source["id"], done)
        store.connection.execute(
            "CREATE TABLE llm_batch_items(id TEXT PRIMARY KEY,batch_id TEXT,payload TEXT)"
        )
        store.connection.execute(
            "INSERT INTO llm_batch_items VALUES (?,?,?)",
            ("call", "group", json.dumps({"run_id": source["id"], "page": key})),
        )
        store.connection.commit()
        target, _ = queue(store, [])
        assert inherit_analysis(store, target, CACHE_VERSION) == 1
        assert store.job(target["id"], key) == page
        assert store.job(target["id"], done["key"]) is None
        assert store.job(source["id"], key)["done"]
        batch = json.loads(
            store.connection.execute("SELECT payload FROM llm_batch_items").fetchone()[0]
        )
        assert batch == {"run_id": target["id"], "page": key}
        assert inherit_analysis(store, target, CACHE_VERSION) == 0


def test_recovery_reuses_completed_result_and_only_calls_unfinished_video(
    tmp_path, monkeypatch, independent_schedulers
):
    with Store(tmp_path) as store:
        finished = record()
        unfinished = {**record(), "video_id": "UNFINISHED1"}
        source, _ = queue(store, [finished, unfinished])
        cache = AutomaticCache(store)
        key = analysis_fingerprint(finished, CACHE_VERSION)
        cache.set(
            "analysis-state:" + key,
            {"initial_completed": True, "initial_result": {"advertisers": [], "diagnostics": {}}},
        )
        CallLedger(store).save_state(key, {"initial_completed": True})
        # 다른 run의 체크포인트여도 backlog를 이어받는다. 두 provider 대기는 해제하지 않는다.
        target, job = queue(store, [])
        cache.set(
            "youtube-pause:other",
            {"reason": "quotaExceeded", "retry_at": (utcnow() + timedelta(hours=2)).isoformat()},
        )
        cache.set(
            "youtube-circuit:search", {"retry_at": (utcnow() + timedelta(minutes=30)).isoformat()}
        )
        comments = Mock(side_effect=AssertionError("blocked YouTube must not be called"))
        monkeypatch.setattr("automation.collector.automatic_worker.creator_comments", comments)
        llm, calls = model([raw()])
        monkeypatch.setattr("automation.collector.automatic_worker.ResearchLLM", lambda *args: llm)
        remote = Mock()
        remote.post.return_value = {"completed": 1}
        result = run_automatic(
            remote, job, store, Mock(), AutomaticBudget(lambda *args: None), lambda *args: None
        )
        assert result == ("PARTIAL", "quotaExceeded")
        assert len(calls) == 1
        assert CallLedger(store).dispatches(key) == 0
        assert store.job(source["id"], "analysis:UNFINISHED1")["done"]
        assert (
            store.job(target["id"], "analysis:UNFINISHED1")["retry_reason"]
            == "source_retry_pending"
        )
        assert cache.get("youtube-pause:other")["reason"] == "quotaExceeded"
        llm.client.close()


def test_blocked_comments_preserve_original_evidence_timestamp(tmp_path):
    with Store(tmp_path) as store:
        video = record()
        cache = AutomaticCache(store)
        fetch = Mock(side_effect=AssertionError("must not fetch"))
        original = video.get("supplemental_sources", [])
        sources, errors, _ = cached_comments(video, cache, fetch, "quotaExceeded")
        assert sources == original
        assert errors == ["quotaExceeded"]
        assert cache.get("comments:" + video["video_id"]) is None


def test_collision_preserves_new_page_and_failure_rolls_back_both_sides(tmp_path, monkeypatch):
    with Store(tmp_path) as store:
        source, _ = queue(store, [record()])
        target, _ = queue(store, [{**record(), "description": "새 원문"}])
        original = store._index_job

        def fail(run_id, page):
            if run_id == source["id"]:
                raise RuntimeError("simulated crash")
            original(run_id, page)

        monkeypatch.setattr(store, "_index_job", fail)
        with pytest.raises(RuntimeError, match="simulated crash"):
            inherit_analysis(store, target, CACHE_VERSION)
        assert not store.job(source["id"], "analysis:ABCDEFGHIJK")["done"]
        assert len(store.jobs(target["id"])) == 1
        monkeypatch.setattr(store, "_index_job", original)
        assert inherit_analysis(store, target, CACHE_VERSION) == 1
        assert (
            store.job(target["id"], "analysis:ABCDEFGHIJK")["records"][0]["description"]
            == "새 원문"
        )
        assert len(store.jobs(target["id"])) == 2


def test_eight_realtime_calls_continue_with_both_youtube_buckets_blocked(
    tmp_path, monkeypatch, independent_schedulers
):
    import threading

    from automation.collector.tests.test_analysis_concurrency import invoke, reply

    barrier = threading.Barrier(8, timeout=5)
    calls = 0
    lock = threading.Lock()

    def handler(request):
        nonlocal calls
        with lock:
            calls += 1
            first = calls == 1
        if not first:
            barrier.wait()
        return reply()

    with Store(tmp_path) as store:
        source, _ = queue(store, [{**record(), "video_id": f"VIDEO{i:06d}"} for i in range(9)])
        target, job = queue(store, [])
        cache = AutomaticCache(store)
        cache.set(
            "youtube-pause:other",
            {"reason": "quotaExceeded", "retry_at": (utcnow() + timedelta(hours=2)).isoformat()},
        )
        # invoke owns only fake HTTP. Blocked comments must never erase stored evidence.
        result, remote, budget = invoke(store, job, handler, monkeypatch)
        assert calls == 9 and budget.stats["analysis_peak_inflight"] == 8
        assert result == ("PARTIAL", "quotaExceeded")
        assert remote.post.call_count == 9
        assert all(p["done"] for p in store.jobs(source["id"]))
        assert store.queue_totals(target["id"])[2] == 9


def test_expired_backlog_inherits_ids_without_retaining_expired_source(tmp_path):
    from automation.collector.automatic_refresh import refresh_step

    with Store(tmp_path) as store:
        expired = {**record(), "fetched_at": (utcnow() - timedelta(days=31)).isoformat()}
        source, _ = queue(store, [expired])
        store.save_video(expired)
        store.purge()
        target, _ = queue(store, [])
        assert inherit_analysis(store, target, CACHE_VERSION) == 1
        page = store.jobs(target["id"])[0]
        assert page["key"].startswith("refresh:retention:") and page["ids"] == [expired["video_id"]]
        assert "records" not in page and store.video(expired["video_id"]) is None
        client = Mock()
        client.videos.return_value.list.return_value.execute.return_value = {
            "items": [
                {
                    "id": expired["video_id"],
                    "snippet": {
                        "title": "한국어 영상",
                        "description": "브랜드A 광고",
                        "channelId": "creator-channel",
                        "channelTitle": "제작자",
                        "publishedAt": utcnow().isoformat(),
                    },
                    "statistics": {"viewCount": "20000"},
                    "paidProductPlacementDetails": {"hasPaidProductPlacement": True},
                }
            ]
        }
        assert (
            refresh_step(
                store, target, client, AutomaticBudget(lambda *args: None), AutomaticCache(store)
            )
            == ""
        )
        retained = store.job(target["id"], page["key"])
        assert retained["ids"] == [expired["video_id"]]
        assert retained["deferred_by_refresh_policy"]
        client.videos.assert_not_called()
        assert store.job(source["id"], page["key"])["done"]


def test_batch_result_uses_inherited_page_and_duplicate_output_does_not_add_usage(
    tmp_path, monkeypatch
):
    from automation.collector.tests.test_analysis_concurrency import reply
    from automation.collector.tests.test_automatic_batch import batch, enqueue

    with Store(tmp_path) as store:
        batches, ledger, stage = batch(store, monkeypatch, lambda _: reply())
        source = store.get_run(batches.run_id)
        source.update(algorithm_version=CACHE_VERSION)
        store.save_run(source)
        enqueue(batches, 1)
        group = batches.group()
        call_id = store.connection.execute("SELECT id FROM llm_batch_items").fetchone()[0]
        target, _ = queue(store, [])
        assert inherit_analysis(store, target, CACHE_VERSION) == 1
        value = {"response": {"status_code": 200, "body": reply().json()}}
        batches.apply(group, call_id, value)
        batches.apply(group, call_id, value)
        assert "retry_at" not in store.job(target["id"], "page0")
        assert store.job(source["id"], "page0")["done"]
        assert stage.call_count == 1
        assert ledger.totals()["llm_calls"] == 1
        assert store.connection.execute("SELECT count(*) FROM llm_batch_items").fetchone()[0] == 0
        batches.llm.client.close()


def test_real_schedulers_keep_eight_llm_requests_while_youtube_is_blocked(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "automation.collector.automatic_worker.needs_comment_probe", lambda *args: True
    )
    import threading

    import httpx
    from googleapiclient.errors import HttpError

    from automation.collector.automatic_llm import ResearchLLM
    from automation.collector.server_worker import LimitedClient
    from automation.collector.tests.test_analysis_concurrency import reply

    monkeypatch.setenv("RESEARCH_LLM_APPROVED", "true")
    monkeypatch.setenv("RESEARCH_ANALYSIS_CONCURRENCY", "8")
    barrier = threading.Barrier(8, timeout=5)
    lock = threading.Lock()
    calls = 0

    def handler(request):
        nonlocal calls
        with lock:
            calls += 1
            first = calls == 1
        if not first:
            barrier.wait()
        return reply()

    with Store(tmp_path) as store:
        videos = [{**record(), "video_id": f"VIDEO{i:06d}"} for i in range(9)]
        _, _ = queue(store, videos)
        for video in videos:
            store.save_video(video)
        target, job = queue(store, [])
        job["options"]["refresh_feed_version"] = 1
        cache = AutomaticCache(store)
        cache.set("youtube-circuit:search", {"failures": 2})
        client = Mock()
        client.channels.return_value.list.return_value.execute.side_effect = HttpError(
            Mock(status=403, reason="Forbidden"),
            json.dumps({"error": {"errors": [{"reason": "quotaExceeded"}]}}).encode(),
        )
        client.commentThreads.return_value.list.return_value.execute.return_value = {"items": []}
        client.search.return_value.list.return_value.execute.side_effect = HttpError(
            Mock(status=429, reason="Too Many Requests", get=lambda *args: "0"), b"{}"
        )
        llm = ResearchLLM(
            "synthetic", lambda _: None, httpx.Client(transport=httpx.MockTransport(handler))
        )
        monkeypatch.setattr("automation.collector.automatic_worker.ResearchLLM", lambda *args: llm)
        remote = Mock()
        remote.post.side_effect = lambda path, body: (
            {"video_ids": [], "next_cursor": ""} if path == "refresh-videos" else {"completed": 1}
        )
        budget = AutomaticBudget(lambda *args: None)
        result = run_automatic(
            remote, job, store, LimitedClient(client, budget), budget, lambda *args: None
        )
        assert result[0] == "PARTIAL" and calls == 9
        assert budget.stats["analysis_peak_inflight"] == 8
        assert cache.get("youtube-pause:other") is None
        assert cache.get("youtube-circuit:search")["diagnostics"]["http_status"] == 429
        assert client.commentThreads.return_value.list.return_value.execute.call_count == 9
        assert store.queue_totals(target["id"])[1] == 0
        llm.client.close()
