import json
from datetime import timedelta
from unittest.mock import Mock

import httpx
import pytest

from automation.collector.automatic_batch import BatchQueue
from automation.collector.automatic_llm import ResearchLLM
from automation.collector.automatic_usage import PRICE_BOOK, CallLedger, estimated_cost
from automation.collector.automatic_worker import AutomaticCache
from automation.collector.research_store import Store, utcnow
from automation.collector.tests.test_automatic import record


def batch(store, monkeypatch, handler):
    monkeypatch.setenv("RESEARCH_BATCH_ENABLED", "true")
    llm = ResearchLLM(
        "synthetic", lambda _: None, httpx.Client(transport=httpx.MockTransport(handler))
    )
    ledger = CallLedger(store)
    llm.before_dispatch = ledger.start
    llm.observe = ledger.finish
    stage = Mock()
    run = store.new_run(utcnow() - timedelta(days=3), utcnow(), store.directory / "exports")
    queue = BatchQueue(store, llm, ledger, AutomaticCache(store), {}, stage, run["id"])
    return queue, ledger, stage


def enqueue(queue, count=2):
    for i in range(count):
        request = {
            "record": {**record(), "published_at": (utcnow() - timedelta(days=2)).isoformat()},
            "context": {
                "fingerprint": f"fingerprint{i}",
                "purpose": "initial",
                "attempt": 1,
                "job_id": "job",
            },
        }
        assert queue.eligible(request)
        queue.store.save_job(
            queue.run_id, {"key": f"page{i}", "records": [request["record"]], "done": False}
        )
        queue.enqueue({"key": f"page{i}"}, request, ("test", {}, {"type": "object"}))
    group = queue.building_group()
    group["created"] = (utcnow() - timedelta(minutes=1)).isoformat()
    queue.save(group)


def test_unknown_batch_create_is_queried_and_unordered_results_are_applied_once(
    tmp_path, monkeypatch
):
    creates = 0
    deleted = []
    with Store(tmp_path) as store:
        queue = None

        def handler(request):
            nonlocal creates
            path = request.url.path
            if path == "/v1/files" and request.method == "POST":
                assert b"172800" in request.content and b"purpose" in request.content
                return httpx.Response(200, json={"id": "file-input"})
            if path == "/v1/batches" and request.method == "POST":
                creates += 1
                raise httpx.ReadTimeout("synthetic", request=request)
            if path == "/v1/batches":
                return httpx.Response(
                    200,
                    json={
                        "data": [
                            {
                                "id": "batch-known",
                                "input_file_id": "file-input",
                                "metadata": {"porturun_batch_key": queue.group()["id"]},
                            }
                        ]
                    },
                )
            if path == "/v1/batches/batch-known":
                return httpx.Response(
                    200,
                    json={
                        "status": "completed",
                        "output_file_id": "file-output",
                        "request_counts": {"completed": 2, "failed": 0},
                    },
                )
            if path == "/v1/files/file-output/content":
                ids = [r[0] for r in store.connection.execute("SELECT id FROM llm_batch_items")]
                body = {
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
                            "content": [{"type": "output_text", "text": '{"advertisers":[]}'}],
                        }
                    ],
                }
                return httpx.Response(
                    200,
                    text="\n".join(
                        json.dumps(
                            {"custom_id": key, "response": {"status_code": 200, "body": body}}
                        )
                        for key in ids[::-1] + ids[:1]
                    ),
                )
            if request.method == "DELETE":
                deleted.append(path)
                return httpx.Response(200, json={"deleted": True})
            raise AssertionError(path)

        queue, ledger, stage = batch(store, monkeypatch, handler)
        enqueue(queue)
        queue.tick()
        assert queue.group()["state"] == "CREATING" and stage.call_count == 0
        assert ledger.recover_started() == 0
        queue.next_poll = 0
        queue.tick()
        assert creates == 1 and stage.call_count == 2 and queue.group() is None
        assert len(deleted) == 2
        measurements = [
            json.loads(row[0]) for row in store.connection.execute("SELECT payload FROM llm_calls")
        ]
        assert all(
            v["status"] == "COMPLETE" and v["processing_mode"] == "batch" for v in measurements
        )
        assert all(v["estimated_cost"]["multiplier"] == "0.5" for v in measurements)
        assert all(ledger.dispatches(f"fingerprint{i}") == 1 for i in range(2))
        assert all(store.job(queue.run_id, f"page{i}")["analysis_result_ready"] for i in range(2))


def test_partial_expired_batch_does_not_recharge_missing_response(tmp_path, monkeypatch):
    with Store(tmp_path) as store:
        queue, ledger, stage = batch(
            store, monkeypatch, lambda request: httpx.Response(200, json={"deleted": True})
        )
        enqueue(queue)
        group = queue.group()
        group.update(
            state="RESULTS",
            result={"status": "expired", "request_counts": {"completed": 0, "failed": 0}},
        )
        queue.save(group)
        queue.tick()
        assert stage.call_count == 2
        assert all(
            str(call.args[0].error) == "llm_outcome_unknown" for call in stage.call_args_list
        )
        assert ledger.state("fingerprint0")["terminal_reason"] == "llm_outcome_unknown"
        assert ledger.dispatches("fingerprint0") == 1


def test_recent_or_near_expiry_source_uses_immediate_path(tmp_path, monkeypatch):
    with Store(tmp_path) as store:
        queue, _, _ = batch(store, monkeypatch, lambda request: None)
        request = {
            "record": {**record(), "published_at": utcnow().isoformat()},
            "context": {"purpose": "initial"},
        }
        assert not queue.eligible(request)
        request["record"].update(
            published_at=(utcnow() - timedelta(days=2)).isoformat(),
            fetched_at=(utcnow() - timedelta(days=27)).isoformat(),
        )
        assert not queue.eligible(request)


def test_batch_discount_does_not_guess_unknown_usage_or_model():
    value = {
        "returned_model": "gpt-6-luna",
        "service_tier": "default",
        "pricing_context": "short",
        "input_tokens": 100,
        "output_tokens": 20,
        "cached_tokens": 0,
        "cache_write_tokens": 0,
    }
    standard = estimated_cost(value, PRICE_BOOK)
    discounted = estimated_cost({**value, "processing_mode": "batch"}, PRICE_BOOK)
    from decimal import Decimal

    assert Decimal(discounted["usd"]) * 2 == Decimal(standard["usd"])
    assert (
        estimated_cost(
            {**value, "returned_model": "unknown", "processing_mode": "batch"}, PRICE_BOOK
        )
        is None
    )


def test_idle_purge_removes_batch_raw_and_preserves_unknown_call_guard(tmp_path, monkeypatch):
    with Store(tmp_path) as store:
        queue, ledger, _ = batch(store, monkeypatch, lambda request: None)
        enqueue(queue, count=1)
        call_id, payload = store.connection.execute(
            "SELECT id,payload FROM llm_batch_items"
        ).fetchone()
        item = json.loads(payload)
        item["expires"] = (utcnow() - timedelta(seconds=1)).isoformat()
        store.connection.execute(
            "UPDATE llm_batch_items SET payload=? WHERE id=?", (json.dumps(item), call_id)
        )
        store.connection.commit()
        store.purge()
        assert store.connection.execute("SELECT count(*) FROM llm_batch_items").fetchone()[0] == 0
        assert ledger.state("fingerprint0")["terminal_reason"] == "llm_outcome_unknown"
        assert ledger.dispatches("fingerprint0") == 1
        assert queue.group()["state"] == "CLEANUP"


def test_expired_provider_output_and_deleted_files_do_not_block_cleanup(tmp_path, monkeypatch):
    with Store(tmp_path) as store:
        queue, ledger, stage = batch(store, monkeypatch, lambda request: httpx.Response(404))
        enqueue(queue, count=1)
        group = queue.group()
        group.update(
            file="expired-input",
            state="RESULTS",
            result={
                "status": "completed",
                "output_file_id": "expired-output",
                "request_counts": {"completed": 1, "failed": 0},
            },
        )
        queue.save(group)
        queue.tick()
        assert queue.group() is None
        assert str(stage.call_args.args[0].error) == "llm_outcome_unknown"
        assert ledger.state("fingerprint0")["terminal_reason"] == "llm_outcome_unknown"


def test_unknown_create_lookup_429_never_releases_dedup_guard(tmp_path, monkeypatch):
    with Store(tmp_path) as store:

        def handler(request):
            if request.url.path == "/v1/files":
                return httpx.Response(200, json={"id": "file-input"})
            if request.method == "POST":
                raise httpx.ReadTimeout("synthetic", request=request)
            return httpx.Response(429)

        queue, ledger, stage = batch(store, monkeypatch, handler)
        enqueue(queue, count=1)
        queue.tick()
        queue.next_poll = 0
        queue.tick()
        assert queue.group()["state"] == "CREATING"
        assert store.connection.execute("SELECT count(*) FROM llm_batch_items").fetchone()[0] == 1
        assert ledger.state("fingerprint0")["batch_pending"]
        stage.assert_not_called()


def test_unexecuted_provider_failure_holds_bulk_without_realtime_cost(tmp_path, monkeypatch):
    with Store(tmp_path) as store:
        queue, ledger, stage = batch(store, monkeypatch, lambda request: None)
        enqueue(queue, count=1)
        group = queue.group()
        group.update(
            state="RESULTS",
            result={"status": "failed", "request_counts": {"completed": 0, "failed": 0}},
        )
        queue.save(group)
        queue.tick()
        assert queue.cache.get("batch-disabled") is True
        assert str(stage.call_args.args[0].error) == "llm_batch_rejected"
        assert not ledger.state("fingerprint0").get("batch_pending")
        assert queue.eligible(
            {
                "context": {"purpose": "initial"},
                "record": {**record(), "published_at": (utcnow() - timedelta(days=2)).isoformat()},
            }
        )
        assert not queue.can_enqueue()


def test_multiple_batches_submit_while_previous_is_processing(tmp_path, monkeypatch):
    submitted = []

    def handler(request):
        if request.method == "POST" and request.url.path == "/v1/files":
            return httpx.Response(200, json={"id": f"file{len(submitted)}"})
        if request.method == "POST":
            submitted.append(json.loads(request.content)["metadata"]["porturun_batch_key"])
            return httpx.Response(200, json={"id": f"batch{len(submitted)}"})
        return httpx.Response(200, json={"status": "in_progress"})

    monkeypatch.setenv("RESEARCH_BATCH_SIZE", "2000")
    with Store(tmp_path) as store:
        queue, ledger, stage = batch(store, monkeypatch, handler)
        enqueue(queue, count=1)
        queue.tick()
        assert queue.can_enqueue()
        req = {
            "record": {**record(), "published_at": (utcnow() - timedelta(days=2)).isoformat()},
            "context": {"fingerprint": "second", "purpose": "initial", "attempt": 1},
        }
        store.save_job(queue.run_id, {"key": "second", "records": [req["record"]], "done": False})
        queue.enqueue({"key": "second"}, req, ("test", {}, {"type": "object"}))
        group = queue.building_group()
        group["created"] = (utcnow() - timedelta(minutes=1)).isoformat()
        queue.save(group)
        queue.next_poll = 0
        queue.tick()
        assert len(submitted) == 2 and len(set(submitted)) == 2
        assert store.connection.execute("SELECT count(*) FROM llm_batch_groups").fetchone()[0] == 2
        assert ledger.dispatches("second") == 1
        stage.assert_not_called()


def test_provider_rejection_does_not_exhaust_paid_attempts(tmp_path, monkeypatch):
    def handler(request):
        if request.url.path == "/v1/files":
            return httpx.Response(200, json={"id": "input"})
        return httpx.Response(429)

    with Store(tmp_path) as store:
        queue, ledger, stage = batch(store, monkeypatch, handler)
        for _ in range(5):
            queue.cache.set("batch-disabled", {}, days=0)
            enqueue(queue, count=1)
            queue.next_poll = 0
            queue.tick()
            assert ledger.dispatches("fingerprint0") == 0
            assert str(stage.call_args.args[0].error) == "llm_rate_limited"
        assert store.connection.execute("SELECT count(*) FROM llm_calls").fetchone()[0] == 5


def test_missing_legacy_upload_recovers_all_requests_without_new_paid_attempts(
    tmp_path, monkeypatch
):
    uploads = creates = 0
    with Store(tmp_path) as store:

        def handler(request):
            nonlocal uploads, creates
            if request.method == "GET" and request.url.path == "/v1/files":
                return httpx.Response(200, json={"data": [], "has_more": False})
            if request.method == "POST" and request.url.path == "/v1/files":
                uploads += 1
                for call_id, raw in original:
                    assert queue.line(call_id, json.loads(raw)["body"]).encode() in request.content
                return httpx.Response(200, json={"id": "recovered-file"})
            if request.method == "POST" and request.url.path == "/v1/batches":
                creates += 1
                assert json.loads(request.content)["metadata"]["porturun_batch_key"] == group["id"]
                return httpx.Response(200, json={"id": "recovered-batch"})
            assert request.url.path == "/v1/batches/recovered-batch"
            return httpx.Response(200, json={"status": "in_progress"})

        queue, ledger, stage = batch(store, monkeypatch, handler)
        enqueue(queue, count=122)
        original = store.connection.execute("SELECT id,payload FROM llm_batch_items").fetchall()
        group = queue.group()
        group.update(state="UPLOADING", created=(utcnow() - timedelta(days=19)).isoformat())
        queue.save(group)
        queue.tick()
        restarted = BatchQueue(store, queue.llm, ledger, queue.cache, {}, stage, queue.run_id)
        restarted.tick()
        assert uploads == creates == 1
        assert restarted.group()["state"] == "SUBMITTED"
        assert (
            original
            == store.connection.execute("SELECT id,payload FROM llm_batch_items").fetchall()
        )
        assert store.connection.execute("SELECT count(*) FROM llm_calls").fetchone()[0] == 122
        assert all(ledger.dispatches(f"fingerprint{i}") == 1 for i in range(122))
        assert all(ledger.state(f"fingerprint{i}")["batch_pending"] for i in range(122))
        stage.assert_not_called()


def test_unknown_upload_finds_existing_file_on_later_page_without_reupload(tmp_path, monkeypatch):
    uploads = 0
    with Store(tmp_path) as store:

        def handler(request):
            nonlocal uploads
            if request.method == "POST" and request.url.path == "/v1/files":
                uploads += 1
                raise httpx.ReadTimeout("synthetic", request=request)
            if request.method == "GET" and request.url.path == "/v1/files":
                if "after" not in request.url.params:
                    return httpx.Response(200, json={"data": [{"id": "other"}], "has_more": True})
                return httpx.Response(
                    200,
                    json={
                        "data": [
                            {
                                "id": "existing-file",
                                "filename": "porturun-" + queue.group()["id"] + ".jsonl",
                            }
                        ],
                        "has_more": False,
                    },
                )
            if request.method == "POST":
                assert json.loads(request.content)["input_file_id"] == "existing-file"
                return httpx.Response(200, json={"id": "batch"})
            return httpx.Response(200, json={"status": "in_progress"})

        queue, ledger, stage = batch(store, monkeypatch, handler)
        enqueue(queue, count=1)
        queue.tick()
        queue.next_poll = 0
        queue.tick()
        assert uploads == 1 and queue.group()["state"] == "SUBMITTED"
        assert ledger.dispatches("fingerprint0") == 1
        stage.assert_not_called()


def test_upload_retry_waits_then_preserves_unknown_inference_creation_guard(tmp_path, monkeypatch):
    uploads = creates = 0
    with Store(tmp_path) as store:

        def handler(request):
            nonlocal uploads, creates
            if request.method == "GET":
                return httpx.Response(200, json={"data": [], "has_more": False})
            if request.url.path == "/v1/files":
                uploads += 1
                if uploads == 1:
                    raise httpx.ReadTimeout("synthetic", request=request)
                return httpx.Response(200, json={"id": "file"})
            creates += 1
            raise httpx.ReadTimeout("synthetic", request=request)

        queue, ledger, stage = batch(store, monkeypatch, handler)
        enqueue(queue, count=1)
        queue.tick()
        queue.next_poll = 0
        queue.tick()
        assert uploads == 1 and creates == 0
        group = queue.group()
        group["upload_started_at"] = (utcnow() - timedelta(minutes=6)).isoformat()
        queue.save(group)
        queue.next_poll = 0
        queue.tick()
        assert uploads == 2 and creates == 1 and queue.group()["state"] == "CREATING"
        queue.next_poll = 0
        queue.tick()
        assert uploads == 2 and creates == 1
        assert ledger.dispatches("fingerprint0") == 1
        assert ledger.state("fingerprint0")["batch_pending"]
        stage.assert_not_called()


@pytest.mark.parametrize(
    "listing",
    [
        httpx.Response(429),
        httpx.Response(200, json={}),
        httpx.Response(200, json={"data": [], "has_more": True}),
        httpx.Response(200, json={"data": [{"id": "same"}], "has_more": True}),
        httpx.Response(200, json={"data": [], "has_more": "false"}),
    ],
)
def test_upload_recovery_requires_complete_successful_listing(tmp_path, monkeypatch, listing):
    with Store(tmp_path) as store:

        def handler(request):
            assert request.method == "GET"
            return listing

        queue, ledger, stage = batch(store, monkeypatch, handler)
        enqueue(queue, count=1)
        group = queue.group()
        group.update(state="UPLOADING", created=(utcnow() - timedelta(days=2)).isoformat())
        queue.save(group)
        queue.tick()
        assert queue.group()["state"] == "UPLOADING"
        assert ledger.state("fingerprint0")["batch_pending"]
        assert ledger.dispatches("fingerprint0") == 1
        stage.assert_not_called()


def test_upload_recovery_respects_pause_and_excludes_expired_requests(tmp_path, monkeypatch):
    uploads = []
    with Store(tmp_path) as store:

        def handler(request):
            if request.method == "GET" and request.url.path == "/v1/files":
                return httpx.Response(200, json={"data": []})
            if request.url.path == "/v1/files":
                uploads.append(request.content)
                return httpx.Response(200, json={"id": "file"})
            if request.method == "POST":
                return httpx.Response(200, json={"id": "batch"})
            return httpx.Response(200, json={"status": "in_progress"})

        queue, ledger, stage = batch(store, monkeypatch, handler)
        enqueue(queue)
        group = queue.group()
        group.update(state="UPLOADING", created=(utcnow() - timedelta(days=2)).isoformat())
        queue.save(group)
        queue.tick(allow_submit=False)
        assert not uploads
        call_id, raw = store.connection.execute(
            "SELECT id,payload FROM llm_batch_items LIMIT 1"
        ).fetchone()
        item = json.loads(raw)
        item["expires"] = (utcnow() - timedelta(seconds=1)).isoformat()
        store.connection.execute(
            "UPDATE llm_batch_items SET payload=? WHERE id=?", (json.dumps(item), call_id)
        )
        store.connection.commit()
        queue.next_poll = 0
        queue.tick()
        assert len(uploads) == 1 and call_id.encode() not in uploads[0]
        assert queue.group()["count"] == 1
        assert stage.call_count == 1
        assert ledger.state("fingerprint0")["terminal_reason"] == "llm_outcome_unknown"


@pytest.mark.parametrize("field", ["file", "batch"])
def test_inconsistent_upload_intent_never_submits_another_inference(tmp_path, monkeypatch, field):
    with Store(tmp_path) as store:
        request = Mock(side_effect=AssertionError("Provider must not be called"))
        queue, ledger, stage = batch(store, monkeypatch, request)
        enqueue(queue, count=1)
        group = queue.group()
        group.update(state="UPLOADING", created=(utcnow() - timedelta(days=2)).isoformat())
        group[field] = "already-known"
        queue.save(group)
        queue.tick()
        request.assert_not_called()
        stage.assert_not_called()
        assert ledger.state("fingerprint0")["batch_pending"]
