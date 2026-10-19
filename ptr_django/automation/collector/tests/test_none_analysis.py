import json
from datetime import timedelta
from unittest.mock import Mock

import pytest

from automation.collector import automatic_worker
from automation.collector.automatic_analysis import evaluate
from automation.collector.automatic_limits import AutomaticBudget
from automation.collector.automatic_llm import REASONING_EFFORT, model_text
from automation.collector.automatic_usage import CallLedger
from automation.collector.automatic_worker import CACHE_VERSION, AutomaticCache
from automation.collector.relationship_sources import creator_comments
from automation.collector.research_store import Store, utcnow
from automation.collector.tests.test_automatic import model, queue, raw, record
from automation.collector.tests.test_automatic_batch import batch
from automation.collector.tests.test_supply import comment


def acquisition_off(monkeypatch):
    for name in (
        "extend_window",
        "schedule_refresh",
        "discover",
        "refresh_step",
    ):
        monkeypatch.setattr(automatic_worker, name, lambda *args: "")


@pytest.mark.parametrize(
    "reason", ["forbidden", "keyInvalid", "authError", "insufficientPermissions"]
)
def test_comment_forbidden_is_retryable_but_credentials_still_fail(tmp_path, monkeypatch, reason):
    from automation.collector import relationship_sources
    from automation.collector.research import APIError

    video = record()
    client = Mock()
    monkeypatch.setattr(relationship_sources, "execute", Mock(side_effect=APIError(reason)))
    with Store(tmp_path) as store:
        cache = AutomaticCache(store)
        if reason == "forbidden":
            assert creator_comments(video, client, cache) == ([], ["forbidden"])
            assert cache.get("creator-comment-scan:v1:" + video["video_id"])
            # The saved cursor remains usable when the video becomes accessible.
            monkeypatch.setattr(relationship_sources, "execute", lambda request: {"items": []})
            assert creator_comments(video, client, cache) == ([], [])
        else:
            with pytest.raises(APIError, match=reason):
                creator_comments(video, client, cache)


def test_initial_and_bounded_repair_use_configured_reasoning_effort(tmp_path):
    llm, calls = model([raw("없는브랜드")])
    with Store(tmp_path) as store:
        ledger, cache = CallLedger(store), AutomaticCache(store)
        llm.before_dispatch, llm.observe = ledger.start, ledger.finish
        for _ in range(10):
            evaluate(record(), {}, llm, cache, store, {}, CACHE_VERSION)
        assert len(calls) == 2
        assert all(call["reasoning"] == {"effort": REASONING_EFFORT} for call in calls)
        assert ledger.totals()["llm_repair_calls"] == 1
        assert all(
            json.loads(row[0])["reasoning_effort"] == REASONING_EFFORT
            for row in store.connection.execute("SELECT payload FROM llm_calls")
        )
    llm.client.close()


def test_entire_description_and_long_creator_comment_are_sent_once_with_grounded_tail():
    video = record()
    video["description"] = "일상 이야기. " * 400 + "브랜드A 유료광고입니다."
    text = "앞부분 설명. " * 500 + "브랜드B 구매 혜택을 추천합니다."
    video["supplemental_sources"] = [comment(video, "creator", text)]
    llm, calls = model([raw(), raw("브랜드B", source_id=1)])
    value = llm.advertisers(video)
    documents = json.loads(calls[0]["input"][1]["content"][0]["text"])["documents"]
    assert [d["text"] for d in documents] == [video["description"], text]
    assert sum(len(d["text"]) for d in documents) == len(video["description"]) + len(text)
    assert {a["name"] for a in value["advertisers"]} == {"브랜드A", "브랜드B"}
    assert all(len(a["excerpt"]) <= 900 for a in value["advertisers"])
    assert text.endswith(value["advertisers"][1]["excerpt"].split("브랜드B")[1])
    llm.client.close()


def test_model_input_redacts_contacts_in_all_source_fields_without_mutating_evidence():
    video = record()
    video["title"] = "브랜드A 전화 1600-1234"
    video["channel_name"] = "제작자 KakaoTalk ID: creator_contact"
    video["description"] = (
        "브랜드A 유료광고입니다. 전화주문 1599 - 4890, 휴대폰 010-1234-5678, "
        "이메일 contact@example.com, 카톡: maker_contact "
        "https://brand.example/buy/1670-2571?secret=query_value"
    )
    video["supplemental_sources"] = [
        comment(video, "creator", "브랜드A 구매 문의 Telegram: @creator_contact")
    ]
    original = json.dumps(video, ensure_ascii=False)
    llm, calls = model([raw()])
    llm.advertisers(video)
    sent = calls[0]["input"][1]["content"][0]["text"]
    data = json.loads(sent)
    for contact in (
        "1600-1234",
        "1599 - 4890",
        "010-1234-5678",
        "contact@example.com",
        "maker_contact",
        "creator_contact",
        "1670-2571",
        "query_value",
    ):
        assert contact not in sent
    assert "브랜드A" in data["documents"][0]["text"]
    assert data["source_links"][0]["host"] == "brand.example"
    assert "[연락처 생략]" in data["source_links"][0]["path"]
    assert json.dumps(video, ensure_ascii=False) == original
    llm.client.close()


@pytest.mark.parametrize(
    "phone",
    [
        "1599-4890",
        "1599 - 4890",
        "전화15994890문의",
        "+82 (10) 1234 5678",
        "02.1234.5678",
    ],
)
def test_phone_formats_are_redacted_without_losing_short_product_counts(phone):
    text = model_text("브랜드A 3kg 28팩 구매 문의 " + phone, [])
    assert "브랜드A 3kg 28팩" in text
    assert "[연락처 생략]" in text
    assert not any(digit in text.split("구매 문의 ")[1] for digit in "0123456789")


def test_creator_comment_scan_does_not_stop_at_four_and_preserves_important_tail():
    video, client = record(), Mock()
    tail = "긴 안내. " * 600 + "브랜드B 유료광고 https://brand.example/buy"
    items = [
        {
            "snippet": {
                "topLevelComment": {
                    "id": str(i),
                    "snippet": {
                        "authorChannelId": {"value": video["channel_id"]},
                        "textDisplay": "감사합니다." if i < 8 else "변형된 표시",
                        **({"textOriginal": tail} if i == 8 else {}),
                    },
                }
            }
        }
        for i in range(9)
    ]
    client.commentThreads.return_value.list.return_value.execute.return_value = {"items": items}
    sources, errors = creator_comments(video, client)
    assert len(sources) == 9 and sources[0]["text"] == tail
    assert errors == []
    assert sources[0]["text_offset"] == 0


def test_source_first_collects_creator_comment_before_single_analysis(tmp_path, monkeypatch):
    acquisition_off(monkeypatch)
    monkeypatch.setenv("RESEARCH_LLM_APPROVED", "true")
    monkeypatch.setenv("RESEARCH_ANALYSIS_CONCURRENCY", "1")
    video = record()
    events = []
    llm, calls = model([raw(), raw("브랜드B", source_id=1)])
    monkeypatch.setattr(automatic_worker, "ResearchLLM", lambda *args: llm)

    def comments(*args):
        events.append(len(calls))
        return [comment(video, "one", "브랜드B 유료광고입니다.")], []

    monkeypatch.setattr(automatic_worker, "creator_comments", comments)
    remote = Mock()
    remote.post.return_value = {"completed": 1}
    with Store(tmp_path) as store:
        _, job = queue(store, [video])
        job["options"]["source_collection_version"] = 1
        status, _ = automatic_worker.run_automatic(
            remote, job, store, Mock(), AutomaticBudget(lambda *args: None), lambda *args: None
        )
        assert status == "COMPLETE" and events == [0] and len(calls) == 1
        result = remote.post.call_args.args[1]["result"]
        assert {a["name"] for a in result["advertisers"]} == {"브랜드A", "브랜드B"}
        assert result["diagnostics"]["comments"]["scope"] == "source_first"
    llm.client.close()


def test_bulk_repair_stays_on_batch_while_another_group_is_submitted(tmp_path, monkeypatch):
    with Store(tmp_path) as store:
        batches, _, _ = batch(store, monkeypatch, lambda request: None)
        request = {
            "record": {**record(), "published_at": (utcnow() - timedelta(days=2)).isoformat()},
            "context": {"purpose": "repair"},
        }
        batches.save({"id": "active", "state": "SUBMITTED"})
        assert batches.eligible(request) and batches.can_enqueue()
        batches.cache.set("batch-disabled", True, days=1)
        assert batches.eligible(request) and not batches.can_enqueue()


def test_legacy_batch_source_ids_are_decoded_without_issuing_another_call():
    video = record()
    video["description"] = "일상 설명. " * 110 + "브랜드B 유료광고입니다."
    llm, calls = model([])
    steps = llm.advertisers_steps({**video, "_legacy_source_segments": True})
    next(steps)
    with pytest.raises(StopIteration) as completed:
        steps.send(({"advertisers": [raw("브랜드B", source_id=1)]}, set()))
    result = completed.value.value
    assert result["advertisers"][0]["name"] == "브랜드B"
    assert not calls
    llm.client.close()


def test_bulk_worker_waits_for_batch_instead_of_sending_realtime(tmp_path, monkeypatch):
    acquisition_off(monkeypatch)
    monkeypatch.setenv("RESEARCH_LLM_APPROVED", "true")
    monkeypatch.setenv("RESEARCH_ANALYSIS_CONCURRENCY", "1")
    monkeypatch.setattr(automatic_worker, "creator_comments", lambda *args: ([], []))
    llm, calls = model([raw()])
    monkeypatch.setattr(automatic_worker, "ResearchLLM", lambda *args: llm)

    class Stop(Exception):
        pass

    checks, queued = [], []

    def heartbeat(*args):
        checks.append(1)
        if len(checks) > 20:
            raise Stop()

    with Store(tmp_path) as store:
        older = {**record(), "published_at": (utcnow() - timedelta(days=2)).isoformat()}
        run, job = queue(store, [older, {**older, "video_id": "SECONDVID12"}])

        class SubmittedBatch:
            enabled = True

            def __init__(self, *args):
                pass

            def tick(self, **kwargs):
                pass

            def group(self):
                return {"state": "SUBMITTED"} if queued else None

            def eligible(self, request):
                return True

            def can_enqueue(self):
                return not queued

            def enqueue(self, page, request, specification):
                queued.append(request["record"]["video_id"])
                current = store.job(run["id"], page["key"])
                current["retry_at"] = (utcnow() + timedelta(hours=1)).isoformat()
                store.save_job(run["id"], current)

        monkeypatch.setattr(automatic_worker, "BatchQueue", SubmittedBatch)
        with pytest.raises(Stop):
            automatic_worker.run_automatic(
                Mock(), job, store, Mock(), AutomaticBudget(heartbeat), lambda *args: None
            )
        assert len(queued) == 1 and not calls
    llm.client.close()


def test_source_first_waits_for_missing_comments_without_paying_for_partial_input(
    tmp_path, monkeypatch
):
    acquisition_off(monkeypatch)
    monkeypatch.setenv("RESEARCH_LLM_APPROVED", "true")
    monkeypatch.setenv("RESEARCH_ANALYSIS_CONCURRENCY", "1")
    llm, calls = model([raw()])
    monkeypatch.setattr(automatic_worker, "ResearchLLM", lambda *args: llm)
    monkeypatch.setattr(automatic_worker, "creator_comments", lambda *args: ([], ["quotaExceeded"]))
    with Store(tmp_path) as store:
        run, job = queue(store, [{**record(), "description": "자세한 광고 안내는 댓글에 있어요."}])
        job["options"]["source_collection_version"] = 1
        status, _ = automatic_worker.run_automatic(
            Mock(), job, store, Mock(), AutomaticBudget(lambda *args: None), lambda *args: None
        )
        assert status == "PARTIAL" and not calls
        page = store.job(run["id"], "analysis:ABCDEFGHIJK")
        assert page["retry_reason"] == "source_retry_pending" and page["index"] == 0
    llm.client.close()


def test_truncated_output_retries_with_more_json_space_and_stops_at_limit(tmp_path):
    import httpx

    from automation.collector.automatic_llm import LLMError, ResearchLLM

    calls = []

    def handler(request):
        calls.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "status": "incomplete",
                "incomplete_details": {"reason": "max_output_tokens"},
                "output": [],
            },
        )

    llm = ResearchLLM(
        "synthetic", lambda _: None, httpx.Client(transport=httpx.MockTransport(handler))
    )
    with Store(tmp_path) as store:
        ledger, cache = CallLedger(store), AutomaticCache(store)
        llm.before_dispatch, llm.observe = ledger.start, ledger.finish
        page = {}
        for _ in range(10):
            try:
                evaluate(record(), page, llm, cache, store, {}, CACHE_VERSION)
            except LLMError as exc:
                assert str(exc) == "llm_output_incomplete"
        assert [call["max_output_tokens"] for call in calls] == [6500, 13000, 24000]
        assert all(call["reasoning"] == {"effort": REASONING_EFFORT} for call in calls)
    llm.client.close()


def test_comment_scan_resumes_past_old_page_and_selection_caps_after_restart(tmp_path):
    from automation.collector.research import APIError

    video, client = record(), Mock()

    def top(i):
        return {
            "snippet": {
                "topLevelComment": {
                    "id": f"top{i}",
                    "snippet": {
                        "authorChannelId": {"value": video["channel_id"]},
                        "textOriginal": f"안내 {i}",
                    },
                },
                "totalReplyCount": 1 if i == 0 else 0,
            }
        }

    threads = [
        {"items": [top(i) for i in range(9)], "nextPageToken": "t1"},
        {"items": [], "nextPageToken": "t2"},
        {"items": [], "nextPageToken": "t3"},
        {"items": [top(9)]},
    ]
    client.commentThreads.return_value.list.return_value.execute.side_effect = threads
    client.comments.return_value.list.return_value.execute.side_effect = [
        {"items": [], "nextPageToken": "r1"},
        APIError("dailyLimitExceeded"),
        {"items": [], "nextPageToken": "r2"},
        {
            "items": [
                {
                    "id": "reply",
                    "snippet": {
                        "authorChannelId": {"value": video["channel_id"]},
                        "textOriginal": "마지막 답글의 브랜드B 유료광고입니다.",
                    },
                }
            ]
        },
    ]
    with Store(tmp_path) as store:
        cache = AutomaticCache(store)
        for _ in range(3):
            _, errors = creator_comments(video, client, cache)
        assert errors == ["dailyLimitExceeded"]
        assert client.commentThreads.return_value.list.return_value.execute.call_count == 1
    with Store(tmp_path) as store:
        cache = AutomaticCache(store)
        for _ in range(5):
            sources, errors = creator_comments(video, client, cache)
            if not errors:
                break
        assert errors == [] and len(sources) == 11
        assert any("마지막 답글" in s["text"] for s in sources)
        assert client.commentThreads.return_value.list.return_value.execute.call_count == 4
        assert client.comments.return_value.list.return_value.execute.call_count == 4
        assert not cache.get("creator-comment-scan:v1:" + video["video_id"])


def test_initial_channel_uploads_allow_analysis_before_search(tmp_path, monkeypatch):
    from automation.collector.server_worker import Stopped

    acquisition_off(monkeypatch)
    monkeypatch.setenv("RESEARCH_LLM_APPROVED", "true")
    monkeypatch.setenv("RESEARCH_ANALYSIS_CONCURRENCY", "1")
    monkeypatch.setenv("RESEARCH_BATCH_ENABLED", "false")
    events = []

    def intake(store, run, remote, job, client, budget, cache):
        events.append("uploads")
        cache.set("channel-backfill-pending", events.count("uploads") < 3)
        if events.count("uploads") < 3:
            budget.stats["discovery_steps"] = budget.stats.get("discovery_steps", 0) + 1
        return ""

    monkeypatch.setattr(automatic_worker, "discover", intake)
    for name in ("schedule_refresh", "refresh_step"):
        monkeypatch.setattr(
            automatic_worker, name, lambda *args, name=name: events.append(name) or ""
        )
    monkeypatch.setattr(automatic_worker, "creator_comments", lambda *args: ([], []))
    llm, calls = model([raw()])
    monkeypatch.setattr(automatic_worker, "ResearchLLM", lambda *args: llm)
    remote = Mock()
    remote.post.return_value = {"completed": 1}

    def pulse(*args):
        if remote.post.called:
            raise Stopped()

    with Store(tmp_path) as store:
        _, job = queue(store, [record()])
        job["options"].update(channel_discovery_version=1, source_collection_version=1)
        with pytest.raises(Stopped):
            automatic_worker.run_automatic(
                remote, job, store, Mock(), AutomaticBudget(pulse), pulse
            )
        assert events == []  # Prepared candidates run before the next intake opportunity.
        assert "search" not in events and "refresh_step" not in events
        assert len(calls) == 1
        assert store.job(job["checkpoint"]["run_id"], "analysis:ABCDEFGHIJK")["done"]
    llm.client.close()
