from automation.collector.source_scheduler import SourceScheduler


def test_comment_requests_get_three_times_the_acquisition_share():
    stats = {}
    scheduler = SourceScheduler(stats)
    assert not scheduler.acquisition_due(stats, sources_waiting=True)
    stats["youtube_comment_calls"] = 3
    assert scheduler.acquisition_due(stats, sources_waiting=True)
    stats["youtube_acquisition_calls"] = 2
    stats["youtube_comment_calls"] = 8
    assert not scheduler.acquisition_due(stats, sources_waiting=True)
    stats["youtube_comment_calls"] = 9
    assert scheduler.acquisition_due(stats, sources_waiting=True)


def test_no_sources_or_elapsed_wait_allows_acquisition_without_daily_limit(monkeypatch):
    clock = [0]
    monkeypatch.setattr("automation.collector.source_scheduler.time.monotonic", lambda: clock[0])
    stats = {"youtube_acquisition_calls": 20000}
    scheduler = SourceScheduler(stats)
    assert scheduler.acquisition_due(stats, sources_waiting=False)
    stats["youtube_acquisition_calls"] += 2
    assert not scheduler.acquisition_due(stats, sources_waiting=True)
    clock[0] = 31
    assert scheduler.acquisition_due(stats, sources_waiting=True)


def test_provider_pause_cannot_be_bypassed_by_share_or_wait(monkeypatch):
    clock = [0]
    monkeypatch.setattr("automation.collector.source_scheduler.time.monotonic", lambda: clock[0])
    scheduler = SourceScheduler({})
    clock[0] = 60
    assert not scheduler.acquisition_due(
        {"youtube_comment_calls": 100}, sources_waiting=False, blocked=True
    )
    assert scheduler.acquisition_due({"youtube_comment_calls": 100}, sources_waiting=True)


def test_api_metrics_count_actual_attempts_and_exclude_blocked_calls(tmp_path):
    import pytest

    from automation.collector.automatic_limits import AutomaticBudget
    from automation.collector.automatic_worker import AutomaticCache
    from automation.collector.research import APIError
    from automation.collector.research_store import Store

    with Store(tmp_path) as store:
        budget = AutomaticBudget(lambda *args: None)
        budget.bind_cache(AutomaticCache(store))
        for resource in (
            "playlistItems",
            "channels",
            "videos",
            "commentThreads",
            "comments",
            "search",
        ):
            budget.before(resource, {})
        assert budget.stats["youtube_acquisition_calls"] == 3
        assert budget.stats["youtube_comment_calls"] == 2
        assert budget.stats["api_calls"] == 6
        budget.failed("commentThreads", "quotaExceeded")
        with pytest.raises(APIError):
            budget.before("videos", {})
        assert budget.stats["youtube_acquisition_calls"] == 3


def test_prepared_analysis_dispatches_before_slow_intake_with_bounded_fairness(monkeypatch):
    clock = [0]
    monkeypatch.setattr("automation.collector.source_scheduler.time.monotonic", lambda: clock[0])
    scheduler = SourceScheduler({})
    assert not scheduler.acquisition_due({}, sources_waiting=False, analysis_ready=True)
    clock[0] = 31
    assert scheduler.acquisition_due({}, sources_waiting=False, analysis_ready=True)


def test_worker_allocates_comments_before_intake_and_keeps_receipts_and_calls(
    tmp_path, monkeypatch
):
    from unittest.mock import Mock

    import pytest

    from automation.collector.automatic_limits import AutomaticBudget
    from automation.collector.automatic_worker import AutomaticCache, run_automatic
    from automation.collector.research_store import Store, utcnow
    from automation.collector.server_worker import Interrupted, LimitedClient
    from automation.collector.tests.test_automatic import model, queue, raw, record

    monkeypatch.setenv("RESEARCH_LLM_APPROVED", "true")
    monkeypatch.setenv("RESEARCH_ANALYSIS_CONCURRENCY", "1")
    monkeypatch.setenv("RESEARCH_BATCH_ENABLED", "false")
    events, accepted = [], []
    for name in (
        "extend_window",
        "schedule_refresh",
        "discover",
        "refresh_step",
    ):
        monkeypatch.setattr("automation.collector.automatic_worker." + name, lambda *args: "")
    with Store(tmp_path) as store:
        videos = [
            {**record(), "video_id": f"VIDEO{i:06d}", "published_at": utcnow().isoformat()}
            for i in range(6)
        ]
        run, job = queue(store, videos)
        run["source_api_usage"] = {"youtube_comment_calls": 40, "youtube_acquisition_calls": 12}
        store.save_run(run)
        job["options"].update(channel_discovery_version=1, source_collection_version=1)
        AutomaticCache(store).set("channel-backfill-pending", True)
        prior = {**record(), "video_id": "RETAINED001"}
        store.save_video(prior)
        store.connection.execute(
            "INSERT INTO llm_calls VALUES ('retained','retained','{}',?)", (utcnow().isoformat(),)
        )
        store.connection.commit()

        def pulse(*args):
            if len(accepted) == 6:
                raise Interrupted()

        budget = AutomaticBudget(pulse)
        api = Mock()

        def comments():
            events.append("comment")
            return {"items": []}

        api.commentThreads.return_value.list.return_value.execute.side_effect = comments

        def acquire(*args):
            for resource in ("playlistItems", "videos"):
                budget.before(resource, {})
                events.append("intake")
            return ""

        monkeypatch.setattr("automation.collector.automatic_worker.discover", acquire)
        llm, requests = model([raw()])
        monkeypatch.setattr("automation.collector.automatic_worker.ResearchLLM", lambda *args: llm)
        remote = Mock()

        def accept(operation, body):
            assert operation == "automatic-results"
            accepted.append(body["key"])
            return {"completed": 1}

        remote.post.side_effect = accept
        with pytest.raises(Interrupted):
            run_automatic(remote, job, store, LimitedClient(api, budget), budget, pulse)
        assert events[:5] == ["comment", "comment", "comment", "intake", "intake"]
        assert budget.stats["youtube_comment_calls"] == 6
        assert budget.stats["youtube_acquisition_calls"] == 2
        assert len(requests) == 6
        assert store.get_run(run["id"])["source_api_usage"] == {
            "youtube_comment_calls": 46,
            "youtube_acquisition_calls": 14,
        }
        assert len(set(accepted)) == 6
        assert store.video("RETAINED001") == prior
        assert store.connection.execute("SELECT count(*) FROM llm_calls").fetchone()[0] == 7
        assert all(
            store.job(run["id"], "analysis:" + video["video_id"])["done"] for video in videos
        )


def test_description_first_worker_publishes_ready_analysis_before_optional_intake(
    tmp_path, monkeypatch
):
    from unittest.mock import Mock

    import pytest

    from automation.collector import automatic_worker
    from automation.collector.automatic_limits import AutomaticBudget
    from automation.collector.research_store import Store
    from automation.collector.server_worker import Interrupted
    from automation.collector.tests.test_automatic import model, queue, raw, record
    from automation.collector.tests.test_none_analysis import acquisition_off

    monkeypatch.setenv("RESEARCH_LLM_APPROVED", "true")
    monkeypatch.setenv("RESEARCH_BATCH_ENABLED", "false")
    acquisition_off(monkeypatch)
    events = []
    monkeypatch.setattr(
        automatic_worker, "priority_intake", lambda *args: events.append("intake") or ""
    )
    llm, calls = model([raw()])
    monkeypatch.setattr(automatic_worker, "ResearchLLM", lambda *args: llm)

    def post(operation, body):
        assert operation == "automatic-results"
        events.append("published")
        return {"completed": 1, "newly_public_videos": 1}

    def pulse(*args):
        if "published" in events:
            raise Interrupted()

    remote = Mock()
    remote.post.side_effect = post
    with Store(tmp_path) as store:
        run, job = queue(store, [record()])
        job["options"]["source_collection_version"] = 2
        with pytest.raises(Interrupted):
            automatic_worker.run_automatic(
                remote, job, store, Mock(), AutomaticBudget(pulse), pulse
            )
        assert events == ["published"]
        assert len(calls) == 1
        assert store.get_run(run["id"])["publication_usage"]["newly_public_videos"] == 1
    llm.client.close()
