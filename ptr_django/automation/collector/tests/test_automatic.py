import json
from datetime import timedelta
from unittest.mock import Mock

import httpx
import pytest

from automation.collector.automatic_limits import AutomaticBudget
from automation.collector.automatic_llm import LLMError, ResearchLLM
from automation.collector.automatic_worker import (
    CACHE_VERSION,
    RUN_VERSION,
    _next_page,
    _upgrade_queue,
    run_automatic,
)
from automation.collector.relationship_sources import creator_comments
from automation.collector.research_store import Store, stamp, utcnow


def record():
    return {
        "video_id": "ABCDEFGHIJK",
        "url": "https://www.youtube.com/watch?v=ABCDEFGHIJK",
        "available": True,
        "paid_promotion": True,
        "views": 20000,
        "title": "새로운 하루",
        "description": "브랜드A 유료광고를 포함합니다.",
        "channel_id": "creator-channel",
        "channel_name": "제작자",
        "fetched_at": stamp(),
    }


def relation():
    return {
        "brand": "브랜드A",
        "product": "제품",
        "kind": "PAID",
        "source_field": "description",
        "excerpt": record()["description"],
    }


def raw(name="브랜드A", **changes):
    return {
        "name": name,
        "product": "",
        "kind": "PROMOTION",
        "source_id": 0,
        "link_indexes": [],
        "aliases": [],
        "keywords": ["서비스"],
        **changes,
    }


def model(items, *, status="completed", body=None):
    captured = []

    def handler(request):
        captured.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "status": status,
                "usage": {"input_tokens": 50, "output_tokens": 20},
                "output": [
                    {
                        "type": "message",
                        "content": [
                            {
                                "type": "output_text",
                                "text": body
                                if body is not None
                                else json.dumps({"advertisers": items}),
                            }
                        ],
                    }
                ],
            },
        )

    llm = ResearchLLM(
        "synthetic-secret", lambda _: None, httpx.Client(transport=httpx.MockTransport(handler))
    )
    return llm, captured


def queue(store, videos, *, algorithm=CACHE_VERSION):
    now = utcnow()
    run = store.new_run(now - timedelta(days=1), now, store.directory / "exports")
    run.update(algorithm_version=algorithm, automatic_version=RUN_VERSION)
    store.save_run(run)
    for value in videos:
        store.save_job(
            run["id"],
            {"key": "analysis:" + value["video_id"], "records": [value], "index": 0, "done": False},
        )
    return run, {
        "id": "job",
        "lease_token": "lease",
        "options": {"version": 2, "days": 7, "min_views": 0},
        "checkpoint": {"run_id": run["id"]},
    }


def invoke(store, job, llm, monkeypatch, remote=None):
    monkeypatch.setenv("RESEARCH_LLM_APPROVED", "true")
    monkeypatch.setattr("automation.collector.automatic_worker.ResearchLLM", lambda *args: llm)
    monkeypatch.setattr(
        "automation.collector.automatic_worker.creator_comments", lambda *args: ([], [])
    )
    remote = remote or Mock()
    remote.post.return_value = {"completed": 1}
    return run_automatic(
        remote, job, store, Mock(), AutomaticBudget(lambda *args: None), lambda *args: None
    ), remote


def test_one_judgement_recovers_all_promotions_even_when_one_is_paid():
    video = {**record(), "description": "브랜드A 유료광고입니다. 브랜드B 신규 서비스를 추천해요."}
    llm, requests = model([raw(kind="PAID"), raw("브랜드B")])
    result = llm.advertisers(video)
    assert [a["name"] for a in result["advertisers"]] == ["브랜드A", "브랜드B"]
    assert len(requests) == 1
    assert "tools" not in requests[0] and "tool_choice" not in requests[0]
    assert requests[0]["model"] == "gpt-6-luna" and requests[0]["store"] is False
    assert "input_image" not in json.dumps(requests[0])


def test_promotion_without_direct_disclosure_or_link_is_not_lost():
    llm, _ = model([raw()])
    result = llm.advertisers({**record(), "description": "브랜드A 새 제품을 추천합니다."})
    assert result["advertisers"][0]["kind"] == "PROMOTION"
    assert result["advertisers"][0]["links"] == []


def test_invalid_candidate_keeps_other_grounded_advertisers():
    llm, _ = model([raw(), raw("없는브랜드"), raw("브랜드A", source_id=999)])
    result = llm.advertisers(record())
    assert len(result["advertisers"]) == 1
    assert result["diagnostics"]["rejected_count"] == 2


def test_invalid_alias_keeps_representative_but_records_review_need():
    llm, _ = model([raw(aliases=[{"name": "브랜드B", "kind": "SERVICE_ALIAS", "source_id": 0}])])
    result = llm.advertisers({**record(), "description": "브랜드A를 소개합니다."})
    assert result["advertisers"][0]["name"] == "브랜드A"
    assert result["advertisers"][0]["aliases"] == []
    assert result["diagnostics"]["rejected_count"] == 1


def test_only_explicit_brand_product_relationship_is_grouped():
    llm, _ = model([raw(aliases=[{"name": "신제품", "kind": "BRAND_PRODUCT", "source_id": 0}])])
    result = llm.advertisers({**record(), "description": "브랜드A의 제품 신제품을 추천합니다."})
    assert result["advertisers"][0]["promoted_names"] == ["브랜드A", "신제품"]


def test_source_links_use_indexes_and_queries_are_absent_from_model_input():
    llm, requests = model([raw(link_indexes=[0])])
    result = llm.advertisers(
        {**record(), "description": "브랜드A 신청 https://example.com/apply?token=secret#fragment"}
    )
    assert result["advertisers"][0]["links"] == [
        {"url": "https://example.com/apply", "source": "DESCRIPTION"}
    ]
    assert "token=secret" not in json.dumps(requests[0])


def test_comment_authorship_is_verified_and_source_is_not_opened():
    client = Mock()

    def comment(author, text, ident):
        return {
            "snippet": {
                "topLevelComment": {
                    "id": ident,
                    "snippet": {"authorChannelId": {"value": author}, "textDisplay": text},
                }
            }
        }

    client.commentThreads().list().execute.return_value = {
        "items": [
            comment("different-channel", "브랜드B 광고", "a"),
            comment("creator-channel", "브랜드A 추천 https://example.com", "b"),
        ]
    }
    sources, errors = creator_comments(record(), client)
    assert errors == [] and len(sources) == 1
    assert sources[0]["author_channel_id"] == "creator-channel"
    assert sources[0]["comment_id"] == "b"
    client.search.assert_not_called()


def test_explicit_provider_limit_prevents_further_attempts_but_is_not_swallowed():
    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                429,
                headers={"retry-after": "120"},
                json={"error": {"code": "rate_limit_exceeded", "message": "private"}},
            )
        )
    )
    llm = ResearchLLM("synthetic-secret", lambda _: None, client)
    with pytest.raises(LLMError, match="^llm_rate_limited$") as failure:
        llm.advertisers(record())
    assert failure.value.feedback == {"retry_seconds": 120}


def test_response_failure_does_not_leak_key_or_provider_body():
    llm = ResearchLLM(
        "synthetic-secret",
        lambda _: None,
        httpx.Client(
            transport=httpx.MockTransport(
                lambda _: httpx.Response(500, json={"error": "private-key-and-title"})
            )
        ),
    )
    with pytest.raises(LLMError, match="^llm_request_failed$"):
        llm.advertisers(record())


@pytest.mark.parametrize(("status", "body"), [("incomplete", "{}"), ("completed", "not json")])
def test_failed_model_output_usage_is_recorded(status, body):
    llm, _ = model([], status=status, body=body)
    observed = []
    llm.observe = observed.append
    with pytest.raises(LLMError, match="llm_request_failed"):
        llm.advertisers(record())
    assert observed[0]["usage"]["input_tokens"] == 50
    assert observed[0]["status"] == "FAILED"
    assert observed[0]["search"] is False


def test_worker_transient_failure_is_durable_and_other_video_continues(tmp_path, monkeypatch):
    videos = [
        record(),
        {
            **record(),
            "video_id": "BCDEFGHIJKL",
            "url": "https://www.youtube.com/watch?v=BCDEFGHIJKL",
        },
    ]
    llm = Mock()
    llm.advertisers.side_effect = [
        LLMError("llm_request_failed"),
        {"advertisers": [], "diagnostics": {}},
    ]
    with Store(tmp_path) as store:
        run, job = queue(store, videos)
        result, remote = invoke(store, job, llm, monkeypatch)
        assert result == ("PARTIAL", "llm_request_failed")
        pending = store.job(run["id"], "analysis:ABCDEFGHIJK")
        assert pending["retry_at"] and pending["index"] == 0 and not pending["done"]
        assert store.job(run["id"], "analysis:BCDEFGHIJKL")["done"]
        assert remote.post.call_count == 1


def test_partial_invalid_items_are_sent_and_retry_is_scheduled(tmp_path, monkeypatch):
    llm = Mock()
    llm.advertisers.return_value = {
        "advertisers": [{"kind": "PROMOTION"}],
        "diagnostics": {"rejected_count": 1, "rejected_reasons": ["ungrounded_advertiser"]},
    }
    with Store(tmp_path) as store:
        run, job = queue(store, [record()])
        result, remote = invoke(store, job, llm, monkeypatch)
        assert result[0] == "PARTIAL"
        assert remote.post.call_args.args[1]["result"]["advertisers"] == [{"kind": "PROMOTION"}]
        page = store.job(run["id"], "analysis:ABCDEFGHIJK")
        assert page["retry_reason"] == "invalid_advertiser" and page["index"] == 0


def test_algorithm_change_requeues_done_and_supersedes_old_outbox(tmp_path, monkeypatch):
    llm = Mock()
    llm.advertisers.return_value = {"advertisers": [], "diagnostics": {}}
    with Store(tmp_path) as store:
        run, job = queue(store, [record()], algorithm=17)
        run["automatic_version"] = 2
        store.save_run(run)
        page = store.jobs(run["id"])[0]
        page.update(
            index=1,
            done=True,
            outbox={"key": "old-receipt", "result": {"version": 1}},
            outbox_algorithm=17,
        )
        store.save_job(run["id"], page)
        result, remote = invoke(store, job, llm, monkeypatch)
        assert result == ("COMPLETE", "")
        page = store.job(run["id"], page["key"])
        assert page["superseded_receipts"][0]["key"] == "old-receipt"
        assert remote.post.call_args.args[1]["result"]["version"] == 2
        llm.advertisers.assert_called_once()


def test_unknown_delivery_reuses_the_same_current_receipt(tmp_path, monkeypatch):
    llm = Mock()
    remote = Mock()
    remote.post.return_value = {}
    with Store(tmp_path) as store:
        run, job = queue(store, [record()])
        page = store.jobs(run["id"])[0]
        page.update(
            outbox={"key": "current-receipt", "result": {"version": 2}},
            outbox_algorithm=CACHE_VERSION,
        )
        store.save_job(run["id"], page)
        result, _ = invoke(store, job, llm, monkeypatch, remote)
        assert result == ("COMPLETE", "")
        assert remote.post.call_args.args[1]["key"] == "current-receipt"
        llm.advertisers.assert_not_called()


def test_batch_queue_visits_new_and_old_pages_without_starvation(tmp_path, monkeypatch):
    llm = Mock()
    llm.advertisers.return_value = {"advertisers": [], "diagnostics": {}}
    with Store(tmp_path) as store:
        values = [{**record(), "video_id": str(i)} for i in range(3)]
        _, job = queue(store, values)
        result, _ = invoke(store, job, llm, monkeypatch)
        assert result == ("COMPLETE", "")
        assert [call.args[0]["video_id"] for call in llm.advertisers.call_args_list] == [
            "0",
            "2",
            "1",
        ]


def test_source_cache_cannot_extend_original_retention(tmp_path):
    from automation.collector.automatic_worker import relation_retention_days

    assert (
        relation_retention_days(
            {**record(), "fetched_at": (utcnow() - timedelta(days=29)).isoformat()}
        )
        <= 1
    )
    assert (
        relation_retention_days(
            {**record(), "fetched_at": (utcnow() - timedelta(days=31)).isoformat()}
        )
        == 0
    )


def test_hourly_new_video_enters_the_running_queue_before_old_batch_finishes(tmp_path, monkeypatch):
    from automation.collector import automatic_worker

    now = [utcnow()]
    monkeypatch.setattr(automatic_worker, "utcnow", lambda: now[0])
    monkeypatch.setattr(automatic_worker, "extend_window", lambda *args: None)
    llm = Mock()

    def analyze(value):
        now[0] += timedelta(hours=2)
        return {"advertisers": [], "diagnostics": {}}

    llm.advertisers.side_effect = analyze
    with Store(tmp_path) as store:
        run, job = queue(store, [record()])
        store.save_job(
            run["id"],
            {
                "key": "analysis:old-batch",
                "records": [
                    {**record(), "video_id": "OLDVIDEO001"},
                    {**record(), "video_id": "OLDVIDEO002"},
                ],
                "index": 0,
                "done": False,
            },
        )
        discovers = [0]

        def discover(*args):
            discovers[0] += 1
            if discovers[0] == 2:
                store.save_job(
                    run["id"],
                    {
                        "key": "analysis:new",
                        "records": [{**record(), "video_id": "NEWVIDEO001"}],
                        "index": 0,
                        "done": False,
                    },
                )
            return ""

        monkeypatch.setattr(automatic_worker, "discover", discover)
        result, _ = invoke(store, job, llm, monkeypatch)
        assert result == ("COMPLETE", "")
        ids = [call.args[0]["video_id"] for call in llm.advertisers.call_args_list]
        assert ids == ["ABCDEFGHIJK", "NEWVIDEO001", "OLDVIDEO001", "OLDVIDEO002"]


def test_comments_quota_still_analyzes_saved_description_and_retries_source(tmp_path, monkeypatch):
    from automation.collector import automatic_worker

    monkeypatch.setenv("RESEARCH_LLM_APPROVED", "true")
    llm, _ = model([raw()])
    monkeypatch.setattr(automatic_worker, "ResearchLLM", lambda *args: llm)
    monkeypatch.setattr(automatic_worker, "creator_comments", lambda *args: ([], ["quotaExceeded"]))
    with Store(tmp_path) as store:
        run, job = queue(store, [record()])
        remote = Mock()
        remote.post.return_value = {"completed": 1}
        result = run_automatic(
            remote, job, store, Mock(), AutomaticBudget(lambda *args: None), lambda *args: None
        )
        assert result[0] == "PARTIAL"
        sent = remote.post.call_args.args[1]["result"]
        assert sent["advertisers"][0]["name"] == "브랜드A"
        page = store.job(run["id"], "analysis:ABCDEFGHIJK")
        assert page["retry_reason"] == "source_retry_pending"
        assert not page["done"]


def test_hallucinated_link_index_does_not_remove_grounded_name():
    llm, _ = model([raw(link_indexes=[999])])
    result = llm.advertisers(record())
    assert result["advertisers"][0]["name"] == "브랜드A"
    assert result["advertisers"][0]["links"] == []
    assert result["diagnostics"]["rejected_count"] == 1


def test_hallucinated_product_is_removed_without_losing_advertiser():
    llm, _ = model([raw(product="원문에없는제품")])
    result = llm.advertisers(record())
    assert result["advertisers"][0]["name"] == "브랜드A"
    assert result["advertisers"][0]["product"] == ""
    assert result["diagnostics"]["rejected_reasons"] == ["invalid_advertiser_product"]


@pytest.mark.parametrize(
    ("status", "reason"),
    [(401, "llm_auth_failed"), (403, "llm_auth_failed"), (404, "llm_model_unavailable")],
)
def test_provider_configuration_failure_stops_once_and_retains_remaining_queue(
    tmp_path, monkeypatch, status, reason
):
    requests = []

    def fail(request):
        requests.append(request)
        return httpx.Response(status, json={"error": {"message": "private-provider-body"}})

    llm = ResearchLLM(
        "synthetic-secret", lambda _: None, httpx.Client(transport=httpx.MockTransport(fail))
    )
    with Store(tmp_path) as store:
        run, job = queue(store, [record(), {**record(), "video_id": "BCDEFGHIJKL"}])
        outcome, remote = invoke(store, job, llm, monkeypatch)
        assert outcome == ("FAILED", reason)
        assert len(requests) == 1
        assert remote.post.call_count == 0
        assert all(not page["done"] and page["index"] == 0 for page in store.jobs(run["id"]))


def test_url_only_product_keeps_grounded_advertiser_and_shared_grounding_diagnostic():
    llm, _ = model([raw(product="offer", link_indexes=[0])])
    result = llm.advertisers(
        {**record(), "description": "브랜드A 홍보 혜택 https://brand.example/offer"}
    )
    assert result["advertisers"][0]["name"] == "브랜드A"
    assert result["advertisers"][0]["product"] == ""
    assert result["advertisers"][0]["links"] == [
        {"url": "https://brand.example/offer", "source": "DESCRIPTION"}
    ]
    assert result["diagnostics"]["rejected_reasons"] == ["invalid_advertiser_product"]


def test_upgrade_recovers_outbox_only_record_using_latest_store_source(tmp_path):
    with Store(tmp_path) as store:
        run, _ = queue(store, [], algorithm=17)
        old = record()
        latest = {
            **old,
            "fetched_at": (utcnow() + timedelta(seconds=1)).isoformat(),
            "description": "브랜드A 최신 홍보",
        }
        store.save_video(latest)
        store.save_job(
            run["id"],
            {
                "key": "analysis:orphan",
                "records": [],
                "index": 0,
                "done": False,
                "outbox": {"key": "legacy-key", "result": {"version": 1, "record": old}},
            },
        )
        _upgrade_queue(store, run)
        page = store.job(run["id"], "analysis:orphan")
        assert page["records"] == [latest] and not page["done"]
        assert page["superseded_receipts"][0]["key"] == "legacy-key"
        assert len(page["superseded_receipts"][0]["digest"]) == 64
        assert "outbox" not in page


def test_upgrade_refreshes_expired_outbox_even_with_another_live_record(tmp_path):
    with Store(tmp_path) as store:
        run, _ = queue(store, [], algorithm=17)
        expired = {**record(), "fetched_at": (utcnow() - timedelta(days=31)).isoformat()}
        live = {**record(), "video_id": "BCDEFGHIJKL"}
        store.save_job(
            run["id"],
            {
                "key": "analysis:orphan",
                "records": [live],
                "index": 0,
                "done": False,
                "outbox": {"key": "legacy-key", "result": {"version": 1, "record": expired}},
            },
        )
        _upgrade_queue(store, run)
        assert store.job(run["id"], "analysis:orphan")["records"] == [live]
        assert store.job(run["id"], "refresh:upgrade:analysis:orphan")["ids"] == [
            expired["video_id"]
        ]


def test_fair_round_serves_old_batch_and_retry_despite_thousands_of_pages_and_continuous_arrivals():
    old = {"key": "analysis:old", "turn": 1}
    retry = {"key": "analysis:retry", "turn": 1}
    ready = [old, retry, *({"key": "analysis:backlog:" + str(i), "turn": 0} for i in range(3000))]
    run, visits = {}, {old["key"]: [], retry["key"]: []}
    for tick in range(6010):
        ready.append({"key": "analysis:new:" + str(tick), "turn": 0})
        page = _next_page(ready, run)
        if page["key"] in visits:
            visits[page["key"]].append(tick)
        else:
            ready.remove(page)
        if all(len(value) == 2 for value in visits.values()):
            break
    assert all(len(value) == 2 for value in visits.values())
    assert all(value[1] < 6010 for value in visits.values())
    assert ready  # backlog and fresh arrivals still exist when both old pages were revisited.


def test_deleted_refresh_behind_good_record_is_delivered_before_any_model_call(
    tmp_path, monkeypatch
):
    from automation.collector import automatic_worker

    monkeypatch.setattr(automatic_worker, "extend_window", lambda *args: None)
    llm = Mock()

    def stop_after_delete(*args, **kwargs):
        raise AssertionError("normal video was analyzed before deletion acknowledgement")

    llm.advertisers.side_effect = stop_after_delete
    with Store(tmp_path) as store:
        run, job = queue(store, [record()])
        store.save_job(
            run["id"],
            {
                "key": "refresh:mixed",
                "records": [
                    {**record(), "video_id": "GOODVIDEO01"},
                    {**record(), "video_id": "DELETED0001", "available": False},
                ],
                "index": 0,
                "done": False,
            },
        )

        def discover(*args):
            for index in range(3000):
                store.save_job(
                    run["id"],
                    {
                        "key": "analysis:new:" + str(index),
                        "records": [{**record(), "video_id": "NEW%08d" % index}],
                        "index": 0,
                        "done": False,
                    },
                )
            return ""

        monkeypatch.setattr(automatic_worker, "discover", discover)
        remote = Mock()
        delivered = []

        def acknowledge(endpoint, body):
            delivered.append(body["result"])
            raise RuntimeError("test stopped after first delivery")

        remote.post.side_effect = acknowledge
        with pytest.raises(RuntimeError, match="test stopped"):
            invoke(store, job, llm, monkeypatch, remote)
        assert delivered[0]["record"]["video_id"] == "DELETED0001"
        assert delivered[0]["reason"] == "unavailable"
        llm.advertisers.assert_not_called()


def test_urgent_refresh_preserves_existing_outbox_receipt_before_reordering(tmp_path, monkeypatch):
    from automation.collector import automatic_worker

    monkeypatch.setattr(automatic_worker, "extend_window", lambda *args: None)
    monkeypatch.setattr(automatic_worker, "discover", lambda *args: "")
    llm, remote, deliveries = Mock(), Mock(), []
    with Store(tmp_path) as store:
        run, job = queue(store, [])
        good = record()
        deleted = {**record(), "video_id": "DELETED0001", "available": False}
        store.save_job(
            run["id"],
            {
                "key": "refresh:mixed",
                "records": [good, deleted],
                "index": 0,
                "done": False,
                "outbox_algorithm": CACHE_VERSION,
                "outbox": {"key": "existing-receipt", "result": {"version": 2, "record": good}},
            },
        )

        def acknowledge(endpoint, body):
            deliveries.append(body)
            if len(deliveries) == 2:
                raise RuntimeError("test stopped after deletion")
            return {"completed": 1}

        remote.post.side_effect = acknowledge
        with pytest.raises(RuntimeError, match="test stopped"):
            invoke(store, job, llm, monkeypatch, remote)
        assert deliveries[0]["key"] == "existing-receipt"
        assert deliveries[1]["result"]["record"]["video_id"] == deleted["video_id"]
        page = store.job(run["id"], "refresh:mixed")
        assert page["index"] == 1 and page["outbox"]["key"] == deliveries[1]["key"]
        llm.advertisers.assert_not_called()


def test_seven_independent_promotional_list_targets_fit_one_source_only_judgement():
    from automation.collector.advertiser_eval_samples import samples

    case = next(case for case in samples() if case["id"] == "seven_independent_ads")
    llm, requests = model(
        [
            raw(name, kind="PAID" if index == 0 else "PROMOTION", link_indexes=[index])
            for index, name in enumerate(case["expected_public"])
        ]
    )
    result = llm.advertisers(case["record"])
    assert [item["name"] for item in result["advertisers"]] == case["expected_public"]
    assert [item["links"][0]["url"] for item in result["advertisers"]] == [
        pair[1] for pair in case["expected_links"]
    ]
    assert result["diagnostics"]["rejected_count"] == 0
    assert len(requests) == 1 and "tools" not in requests[0]
