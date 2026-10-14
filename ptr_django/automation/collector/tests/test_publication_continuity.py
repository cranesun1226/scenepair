import json
from datetime import timedelta
from unittest.mock import Mock

import pytest

from automation.collector import automatic_worker
from automation.collector.automatic_analysis import (
    analysis_fingerprint,
    description_basis,
    evaluate,
)
from automation.collector.automatic_limits import AutomaticBudget
from automation.collector.automatic_usage import CallLedger
from automation.collector.automatic_worker import CACHE_VERSION, AutomaticCache
from automation.collector.research_store import Store, utcnow
from automation.collector.tests.test_automatic import model, queue, raw, record
from automation.collector.tests.test_none_analysis import acquisition_off
from automation.collector.tests.test_supply import comment


def setup(monkeypatch, llm):
    acquisition_off(monkeypatch)
    monkeypatch.setenv("RESEARCH_LLM_APPROVED", "true")
    monkeypatch.setenv("RESEARCH_ANALYSIS_CONCURRENCY", "1")
    monkeypatch.setenv("RESEARCH_BATCH_ENABLED", "false")
    monkeypatch.setattr(automatic_worker, "ResearchLLM", lambda *args: llm)


def invoke(store, job, remote):
    return automatic_worker.run_automatic(
        remote, job, store, Mock(), AutomaticBudget(lambda *args: None), lambda *args: None
    )


def paused(cache):
    deadline = (utcnow() + timedelta(minutes=15)).isoformat()
    cache.set("youtube-pause:other", {"reason": "quotaExceeded", "retry_at": deadline})
    return deadline


def test_completed_result_publishes_during_both_provider_waits_without_new_call(
    tmp_path, monkeypatch
):
    llm, calls = model([raw()])
    setup(monkeypatch, llm)
    remote = Mock()
    remote.post.return_value = {"completed": 1, "newly_public_videos": 1}
    with Store(tmp_path) as store:
        run, job = queue(store, [record()])
        job["options"]["source_collection_version"] = 1
        cache, ledger = AutomaticCache(store), CallLedger(store)
        llm.before_dispatch, llm.observe = ledger.start, ledger.finish
        evaluate(record(), {}, llm, cache, store, {}, CACHE_VERSION)
        key = analysis_fingerprint(record(), CACHE_VERSION)
        deadline = paused(cache)
        cache.set("llm-pause", {"reason": "llm_rate_limited", "retry_at": deadline})
        page = store.job(run["id"], "analysis:ABCDEFGHIJK")
        page.update(
            analysis_fingerprint=key, retry_reason="source_retry_pending", retry_at=deadline
        )
        store.save_job(run["id"], page)
        before = list(store.connection.execute("SELECT * FROM llm_calls"))
        invoke(store, job, remote)
        assert len(calls) == 1 and remote.post.call_count == 1
        result = remote.post.call_args.args[1]["result"]
        assert result["advertisers"][0]["name"] == "브랜드A"
        assert store.get_run(run["id"])["publication_usage"]["newly_public_videos"] == 1
        assert list(store.connection.execute("SELECT * FROM llm_calls")) == before
        pending = store.job(run["id"], "analysis:ABCDEFGHIJK")
        assert pending["retry_at"] == deadline and not pending["done"]
        invoke(store, job, remote)
        assert len(calls) == 1 and remote.post.call_count == 1
    llm.client.close()


def test_description_first_result_then_comment_enrichment_preserves_verified_relation(
    tmp_path, monkeypatch
):
    llm, calls = model([raw()])
    setup(monkeypatch, llm)
    remote = Mock()
    remote.post.return_value = {"completed": 1}
    with Store(tmp_path) as store:
        run, job = queue(store, [record()])
        job["options"]["source_collection_version"] = 1
        cache = AutomaticCache(store)
        deadline = paused(cache)
        invoke(store, job, remote)
        assert len(calls) == 1 and remote.post.call_count == 1
        page = store.job(run["id"], "analysis:ABCDEFGHIJK")
        assert page["source_deferred_basis"] == description_basis(record())
        assert page["retry_at"] == deadline and page["index"] == 0
        invoke(store, job, remote)
        assert len(calls) == 1 and remote.post.call_count == 1
        cache.set("youtube-pause:other", {}, days=0)
        page["retry_at"] = utcnow().isoformat()
        store.save_job(run["id"], page)
        llm2, calls2 = model([raw("브랜드B", source_id=1)])
        setup(monkeypatch, llm2)
        monkeypatch.setattr(
            automatic_worker,
            "creator_comments",
            lambda *args: ([comment(record(), "more", "브랜드B 유료광고입니다.")], []),
        )
        invoke(store, job, remote)
        assert len(calls2) == 1
        result = remote.post.call_args.args[1]["result"]
        assert {a["name"] for a in result["advertisers"]} == {"브랜드A", "브랜드B"}
        assert store.job(run["id"], "analysis:ABCDEFGHIJK")["done"]
        llm2.client.close()
    llm.client.close()


def test_outbox_restart_keeps_original_receipt_and_comment_retry(tmp_path, monkeypatch):
    llm, calls = model([raw()])
    setup(monkeypatch, llm)
    remote = Mock()
    remote.post.side_effect = RuntimeError("synthetic transport interruption")
    with Store(tmp_path) as store:
        run, job = queue(store, [record()])
        job["options"]["source_collection_version"] = 1
        deadline = paused(AutomaticCache(store))
        with pytest.raises(RuntimeError):
            invoke(store, job, remote)
        original = store.job(run["id"], "analysis:ABCDEFGHIJK")["outbox"]["key"]
    with Store(tmp_path) as store:
        remote.post.side_effect = None
        remote.post.return_value = {"completed": 1}
        invoke(store, job, remote)
        assert remote.post.call_args.args[1]["key"] == original
        page = store.job(run["id"], "analysis:ABCDEFGHIJK")
        assert page["retry_at"] == deadline and page["index"] == 0 and not page["done"]
        assert len(calls) == 1
    llm.client.close()


def test_invalid_description_output_cannot_create_advertiser(tmp_path, monkeypatch):
    llm, calls = model([raw("원문에없는기업")])
    setup(monkeypatch, llm)
    remote = Mock()
    remote.post.return_value = {"held": 1}
    with Store(tmp_path) as store:
        _, job = queue(store, [record()])
        job["options"]["source_collection_version"] = 1
        paused(AutomaticCache(store))
        invoke(store, job, remote)
        assert not remote.post.call_args.args[1]["result"]["advertisers"]
        assert len(calls) <= 3
    llm.client.close()


def test_batch_result_reopens_comment_followup_after_generator_closed(tmp_path, monkeypatch):
    from automation.collector.automatic_batch import BatchQueue

    llm, calls = model([raw()])
    setup(monkeypatch, llm)
    monkeypatch.setenv("RESEARCH_BATCH_ENABLED", "true")

    class CompletedBatch(BatchQueue):
        def tick(self, **kwargs):
            group = self.group()
            if not group:
                return
            for call_id, payload in self.db.execute(
                "SELECT id,payload FROM llm_batch_items WHERE batch_id=?", (group["id"],)
            ).fetchall():
                response = self.llm.client.post(
                    "https://api.openai.com/v1/responses", json=json.loads(payload)["body"]
                )
                self.apply(
                    group, call_id, {"response": {"status_code": 200, "body": response.json()}}
                )
            self.db.execute("DELETE FROM llm_batch_groups WHERE id=?", (group["id"],))
            self.db.commit()

    monkeypatch.setattr(automatic_worker, "BatchQueue", CompletedBatch)
    remote = Mock()
    remote.post.return_value = {"completed": 1}
    with Store(tmp_path) as store:
        video = {**record(), "published_at": (utcnow() - timedelta(days=2)).isoformat()}
        run, job = queue(store, [video])
        job["options"]["source_collection_version"] = 1
        deadline = paused(AutomaticCache(store))
        invoke(store, job, remote)
        assert len(calls) == 1 and remote.post.call_count == 1
        page = store.job(run["id"], "analysis:ABCDEFGHIJK")
        assert page["retry_reason"] == "source_retry_pending"
        assert page["retry_at"] == deadline and page["index"] == 0 and not page["done"]
        invoke(store, job, remote)
        assert len(calls) == 1 and remote.post.call_count == 1
    llm.client.close()


def test_one_source_wait_does_not_block_remaining_videos_in_the_same_page(tmp_path, monkeypatch):
    llm, calls = model([raw()])
    setup(monkeypatch, llm)
    remote = Mock()
    remote.post.return_value = {"completed": 1}
    with Store(tmp_path) as store:
        run, job = queue(store, [record()])
        job["options"]["source_collection_version"] = 1
        page = store.job(run["id"], "analysis:ABCDEFGHIJK")
        page["records"].append({**record(), "video_id": "SECONDVID12"})
        store.save_job(run["id"], page)
        deadline = paused(AutomaticCache(store))
        invoke(store, job, remote)
        assert len(calls) == 2 and remote.post.call_count == 2
        assert store.job(run["id"], "analysis:ABCDEFGHIJK")["done"]
        for video_id in ("ABCDEFGHIJK", "SECONDVID12"):
            followup = store.job(run["id"], "analysis:source-followup:" + video_id)
            assert followup["retry_at"] == deadline and not followup["done"]
        invoke(store, job, remote)
        assert len(calls) == 2 and remote.post.call_count == 2
    llm.client.close()
