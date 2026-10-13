from datetime import timedelta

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
