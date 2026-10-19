from datetime import timedelta

import pytest

from automation.collector.research_store import Store, utcnow


def queue(store, count):
    now = utcnow()
    run = store.new_run(now - timedelta(days=90), now, store.directory / "exports")
    for i in range(count):
        store.save_job(run["id"], {"key": f"analysis:{i}", "records": [{}], "done": False})
    return run


def test_queue_visits_existing_work_despite_continuous_new_arrivals(tmp_path):
    with Store(tmp_path) as store:
        run = queue(store, 10)
        visited = set()
        for i in range(30):
            page = store.next_analysis(run)
            visited.add(page["key"])
            page["done"] = True
            store.save_job(run["id"], page)
            store.save_run(run)
            store.save_job(run["id"], {"key": f"analysis:new{i}", "records": [{}], "done": False})
        assert {f"analysis:{i}" for i in range(10)} <= visited
        assert "queue_round" not in store.get_run(run["id"])


def test_urgent_outbox_inflight_and_future_retry(tmp_path):
    with Store(tmp_path) as store:
        run = queue(store, 3)
        future = (utcnow() + timedelta(hours=1)).isoformat()
        store.save_job(
            run["id"], {"key": "analysis:0", "records": [{}], "done": False, "retry_at": future}
        )
        store.save_job(
            run["id"], {"key": "refresh:removed", "records": [{"available": False}], "done": False}
        )
        assert store.next_analysis(run)["key"] == "refresh:removed"
        selected = store.next_analysis(run, excluded=("refresh:removed", "analysis:2"))
        assert selected["key"] == "analysis:1"
        store.save_job(
            run["id"],
            {
                "key": "analysis:0",
                "records": [{}],
                "done": False,
                "retry_at": future,
                "outbox": {"key": "receipt"},
            },
        )
        assert store.ready_jobs(run["id"], "analysis")[0]["key"] == "analysis:0"


def test_old_writer_reindex_and_run_updates_preserve_queue(tmp_path):
    import json

    with Store(tmp_path) as store:
        run = queue(store, 1)
        store.connection.execute(
            "UPDATE jobs SET payload=? WHERE run_id=?",
            (json.dumps({"key": "analysis:0", "records": [], "done": True}), run["id"]),
        )
        store.connection.commit()
        store.index_jobs(run["id"])
        store.save_run(run)
        assert store.next_analysis(run) is None
        assert store.queue_totals(run["id"]) == (0, 0, 0)


def test_unchanged_restart_index_does_not_rewrite_the_preserved_queue(tmp_path):
    from automation.collector.automatic_worker import AutomaticCache

    with Store(tmp_path) as store:
        run = queue(store, 25)
        AutomaticCache(store)
        retry = (utcnow() + timedelta(hours=1)).isoformat()
        add_candidate(
            store,
            run,
            candidate("ready", description="브랜드A 제품을 구매하세요."),
            retry_at=retry,
            retry_reason="source_retry_pending",
        )
        for index in range(25):
            store.save_job(
                run["id"], {"key": f"refresh:{index}", "ids": [f"SYN{index:08d}"], "done": False}
            )
        previous = list(store.connection.execute("SELECT * FROM job_queue ORDER BY sequence"))
        writes = store.connection.total_changes
        store.index_jobs(run["id"])
        assert store.connection.total_changes == writes
        assert (
            list(store.connection.execute("SELECT * FROM job_queue ORDER BY sequence")) == previous
        )
        assert store.job(run["id"], "analysis:ready")["retry_at"] == retry
        # An older writer's changed payload must still be repaired on restart.
        store.connection.execute(
            "UPDATE jobs SET payload=json_set(payload,'$.done',1) WHERE key='analysis:0'"
        )
        store.connection.commit()
        store.index_jobs(run["id"])
        assert (
            store.connection.execute(
                "SELECT done FROM job_queue WHERE run_id=? AND key='analysis:0'", (run["id"],)
            ).fetchone()[0]
            == 1
        )


def test_ready_lookup_decodes_only_selected_payloads(tmp_path, monkeypatch):
    import automation.collector.research_store as module

    with Store(tmp_path) as store:
        run = queue(store, 2000)
        original = module.json.loads
        count = 0

        def loads(value):
            nonlocal count
            count += 1
            return original(value)

        monkeypatch.setattr(module.json, "loads", loads)
        assert len(store.ready_jobs(run["id"], "analysis")) == 64
        assert count == 64


def test_ready_results_and_receipts_precede_new_work_after_cursor_passed(tmp_path):
    with Store(tmp_path) as store:
        run = queue(store, 3)
        run.update(queue_cursor=3, queue_highwater=3, queue_visits=1)
        page = store.job(run["id"], "analysis:0")
        page["analysis_result_ready"] = True
        store.save_job(run["id"], page)
        receipt = store.job(run["id"], "analysis:1")
        receipt["outbox"] = {"key": "existing-receipt"}
        store.save_job(run["id"], receipt)
        for index in range(10):
            store.save_job(
                run["id"], {"key": f"analysis:new{index}", "records": [{}], "done": False}
            )
        assert store.next_analysis(run)["key"] == "analysis:0"
        assert store.next_analysis(run, excluded=("analysis:0",))["key"] == "analysis:1"
        assert store.job(run["id"], "analysis:1")["outbox"] == {"key": "existing-receipt"}


def test_restart_prioritizes_previously_staged_result_without_recreating_calls(tmp_path):
    from automation.collector.automatic_worker import AutomaticCache

    with Store(tmp_path) as store:
        run = queue(store, 2)
        run.update(queue_cursor=2, queue_highwater=2, queue_visits=1)
        old = store.job(run["id"], "analysis:0")
        old["analysis_fingerprint"] = "completed-source"
        store.save_job(run["id"], old)
        cache = AutomaticCache(store)
        cache.set("llm-outcome:completed-source", {"call_id": "existing-call", "value": "result"})
        store.save_run(run)
    with Store(tmp_path) as store:
        run = store.get_run(run["id"])
        store.index_jobs(run["id"])
        assert store.next_analysis(run)["key"] == "analysis:0"
        assert store.connection.execute("SELECT count(*) FROM llm_calls").fetchone()[0] == 0
        assert (
            AutomaticCache(store).get("llm-outcome:completed-source")["call_id"] == "existing-call"
        )


def candidate(video_id, age=0, **changes):
    from automation.collector.tests.test_automatic import record

    return {
        **record(),
        "video_id": video_id,
        "published_at": (utcnow() - timedelta(days=age)).isoformat(),
        "description": "제품 소개를 확인해 주세요.",
        **changes,
    }


def add_candidate(store, run, video, **changes):
    store.save_job(
        run["id"],
        {"key": "analysis:" + video["video_id"], "records": [video], "done": False, **changes},
    )


@pytest.mark.parametrize("source_version", [2, 3])
def test_prepared_sources_then_partial_scan_then_recent_paid_candidate(tmp_path, source_version):
    from automation.collector.automatic_worker import AutomaticCache

    with Store(tmp_path) as store:
        run = queue(store, 0)
        cache = AutomaticCache(store)
        complete, partial, fresh = (
            candidate("complete", 5),
            candidate("partial", 3),
            candidate("fresh"),
        )
        cache.set(
            "comments:complete",
            {
                "expanded": True,
                "source_version": source_version,
                "errors": [],
                "next_at": (utcnow() + timedelta(hours=1)).isoformat(),
            },
        )
        cache.set("creator-comment-scan:v1:partial", {"thread_token": "next-page"})
        for video in (
            fresh,
            candidate("outside", default_language="en", title="English", description="Ad"),
            partial,
            complete,
        ):
            add_candidate(store, run, video)
        assert store.next_analysis(run)["key"] == "analysis:complete"
        assert (
            store.next_analysis(run, excluded=("analysis:complete",))["key"] == "analysis:partial"
        )
        assert (
            store.next_analysis(run, excluded=("analysis:complete", "analysis:partial"))["key"]
            == "analysis:fresh"
        )


def test_priority_does_not_starve_old_work_with_continuous_arrivals(tmp_path):
    with Store(tmp_path) as store:
        run = queue(store, 5)
        visited = set()
        for i in range(24):
            add_candidate(store, run, candidate(f"new-{i}"))
            page = store.next_analysis(run)
            visited.add(page["key"])
            page["done"] = True
            store.save_job(run["id"], page)
        assert {f"analysis:{i}" for i in range(5)} <= visited


@pytest.mark.parametrize("source_version", [2, 3])
def test_quota_wait_skips_unfinished_sources_but_drains_results_without_changing_retries(
    tmp_path, source_version
):
    from automation.collector.automatic_worker import AutomaticCache

    with Store(tmp_path) as store:
        run = queue(store, 0)
        cache = AutomaticCache(store)
        for video in (candidate("waiting"), candidate("prepared")):
            add_candidate(store, run, video)
        cache.set(
            "comments:prepared",
            {
                "expanded": True,
                "source_version": source_version,
                "errors": ["commentsDisabled"],
                "next_at": (utcnow() + timedelta(hours=1)).isoformat(),
            },
        )
        retry = (utcnow() + timedelta(minutes=15)).isoformat()
        add_candidate(
            store, run, candidate("receipt"), outbox={"key": "original-receipt"}, retry_at=retry
        )
        store.index_jobs(run["id"])
        assert store.next_analysis(run, sources_blocked=True)["key"] == "analysis:receipt"
        assert (
            store.next_analysis(run, excluded=("analysis:receipt",), sources_blocked=True)["key"]
            == "analysis:prepared"
        )
        assert (
            store.next_analysis(
                run, excluded=("analysis:receipt", "analysis:prepared"), sources_blocked=True
            )
            is None
        )
        assert store.job(run["id"], "analysis:receipt")["retry_at"] == retry
        assert (
            store.next_analysis(run, excluded=("analysis:receipt", "analysis:prepared"))["key"]
            == "analysis:waiting"
        )


def test_priority_reindex_preserves_jobs_calls_limits_and_scan_cursor_after_restart(tmp_path):
    import json

    from automation.collector.automatic_worker import AutomaticCache

    with Store(tmp_path) as store:
        run = queue(store, 0)
        add_candidate(
            store,
            run,
            candidate("partway"),
            retry_reason="source_retry_pending",
            retry_at=utcnow().isoformat(),
        )
        AutomaticCache(store).set(
            "creator-comment-scan:v1:partway", {"thread_token": "cursor", "seen_ids": ["retained"]}
        )
        store.connection.execute(
            "INSERT INTO llm_calls VALUES ('retained','fingerprint','{}',?)",
            (utcnow().isoformat(),),
        )
        store.connection.execute("INSERT INTO analysis_limits VALUES ('fingerprint',2,'{}')")
        store.connection.commit()
        before = {
            table: list(store.connection.execute("SELECT * FROM " + table))
            for table in ("jobs", "llm_calls", "analysis_limits", "automatic_cache")
        }
    with Store(tmp_path) as store:
        store.index_jobs(run["id"])
        for table, rows in before.items():
            assert list(store.connection.execute("SELECT * FROM " + table)) == rows
        assert store.connection.execute("SELECT priority FROM analysis_priority").fetchone()[0] == 2
        # A previous collector can still write the original nine-column queue.
        store.connection.execute(
            "INSERT OR REPLACE INTO job_queue VALUES (?,?,?,?,?,?,?,?,?)",
            (run["id"], "analysis:partway", 999, "analysis", 0, "", 0, 1, 0),
        )
        store.connection.commit()
        assert json.loads(before["automatic_cache"][0][1])["thread_token"] == "cursor"


def test_long_comment_scan_cannot_monopolize_fresh_candidates(tmp_path):
    from automation.collector.automatic_worker import AutomaticCache

    with Store(tmp_path) as store:
        run = queue(store, 0)
        cache = AutomaticCache(store)
        cache.set("creator-comment-scan:v1:long", {"thread_token": "many-pages"})
        add_candidate(store, run, candidate("long"))
        add_candidate(store, run, candidate("fresh"))
        assert store.next_analysis(run)["key"] == "analysis:long"
        assert store.next_analysis(run)["key"] == "analysis:long"
        assert store.next_analysis(run)["key"] == "analysis:fresh"
