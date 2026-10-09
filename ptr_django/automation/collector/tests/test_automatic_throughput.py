import json
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

import httpx
import pytest
from googleapiclient.errors import HttpError

from automation.collector.automatic_discovery import discover, extend_window
from automation.collector.automatic_limits import AutomaticBudget, next_quota_reset
from automation.collector.automatic_llm import LLMError, ResearchLLM
from automation.collector.automatic_worker import AutomaticCache, run_automatic
from automation.collector.research import APIError
from automation.collector.research_store import Store, utcnow
from automation.collector.server_worker import LimitedClient
from automation.collector.tests.test_automatic import record


def quota_error():
    return HttpError(
        httpx.Response(403, headers={}),
        json.dumps({"error": {"errors": [{"reason": "quotaExceeded"}]}}).encode(),
    )


def seed(store):
    now = utcnow()
    run = store.new_run(now - timedelta(days=1), now, store.directory / "exports")
    store.save_job(
        run["id"],
        {"key": "paid:first", "since": run["since"], "until": run["until"], "done": False},
    )
    return run


def api():
    client = Mock()
    client.videos.return_value.list.return_value.execute.return_value = {
        "items": [
            {
                "id": "ABCDEFGHIJK",
                "snippet": {
                    "title": "새 하루",
                    "description": "한국어 영상",
                    "publishedAt": utcnow().isoformat(),
                },
                "statistics": {"viewCount": "20000"},
                "paidProductPlacementDetails": {"hasPaidProductPlacement": True},
            }
        ]
    }
    return client


def test_all_pages_are_durable_before_first_llm_and_quota_does_not_discard_analysis(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("RESEARCH_LLM_APPROVED", "true")
    monkeypatch.setenv("RESEARCH_LLM_DAILY_CALLS", "1")
    monkeypatch.setenv("RESEARCH_LLM_DAILY_SEARCH_CALLS", "1")
    client, remote = api(), Mock()
    remote.post.return_value = {}
    client.search.return_value.list.return_value.execute.side_effect = [
        {"items": [{"id": {"videoId": "ABCDEFGHIJK"}}], "nextPageToken": "second"},
        APIError("quotaExceeded"),
    ]
    observed = []

    def relations(self, value):
        assert client.search.return_value.list.call_count == 2
        # 이전 설정의 총량 1을 넘어도 계속 호출한다.
        for _ in range(150):
            self.reserve(True)
        observed.append(value["video_id"])
        return []

    monkeypatch.setattr(ResearchLLM, "relations", relations)
    monkeypatch.setattr("automation.collector.automatic_worker.supplement", lambda *args: ([], []))
    with Store(tmp_path) as store:
        run = seed(store)
        job = {
            "id": "job",
            "lease_token": "lease",
            "options": {"days": 7, "min_views": 10000},
            "checkpoint": {"run_id": run["id"]},
        }
        budget = AutomaticBudget(lambda *args: None)
        result = run_automatic(remote, job, store, client, budget, lambda *args: None)
        assert result == ("PARTIAL", "quotaExceeded")
        assert observed == ["ABCDEFGHIJK"]
        assert budget.stats["llm_calls"] == 150
        assert store.video("ABCDEFGHIJK") is not None
        assert next(p for p in store.jobs(run["id"]) if p["key"].startswith("analysis:"))["done"]


def test_details_quota_retains_discovered_ids_and_resumes_without_searching_again(tmp_path):
    client = api()
    client.search.return_value.list.return_value.execute.return_value = {
        "items": [{"id": {"videoId": "ABCDEFGHIJK"}}]
    }
    client.videos.return_value.list.return_value.execute.side_effect = APIError("quotaExceeded")
    budget = AutomaticBudget(lambda *args: None)
    with Store(tmp_path) as store:
        run = seed(store)
        assert discover(store, run, client, budget, lambda *args: None) == "quotaExceeded"
        scan = next(p for p in store.jobs(run["id"]) if p["key"].startswith("scan:"))
        assert scan["ids"] == ["ABCDEFGHIJK"]
        client.videos.return_value.list.return_value.execute.side_effect = None
        client.videos.return_value.list.return_value.execute.return_value = (
            api().videos().list().execute()
        )
        assert discover(store, run, client, budget, lambda *args: None) == ""
        assert client.search.return_value.list.call_count == 1
        assert store.video("ABCDEFGHIJK") is not None


def test_actual_quota_blocks_only_affected_bucket_until_pacific_reset(tmp_path, monkeypatch):
    from automation.collector import automatic_limits

    now = datetime(2026, 10, 9, 5, tzinfo=timezone.utc)
    monkeypatch.setattr(automatic_limits, "utcnow", lambda: now)
    client = api()
    response = Mock(status=403, reason="Forbidden")
    client.search.return_value.list.return_value.execute.side_effect = HttpError(
        response, json.dumps({"error": {"errors": [{"reason": "quotaExceeded"}]}}).encode()
    )
    with Store(tmp_path) as store:
        cache = AutomaticCache(store)
        budget = AutomaticBudget(lambda *args: None)
        budget.bind_cache(cache)
        limited = LimitedClient(client, budget)
        with pytest.raises(HttpError):
            limited.search().list().execute()
        with pytest.raises(APIError, match="quotaExceeded"):
            limited.search().list().execute()
        assert client.search.return_value.list.return_value.execute.call_count == 1
        assert limited.videos().list(part="snippet", id="ABCDEFGHIJK").execute()["items"]
        assert cache.get("youtube-pause:search")["retry_at"] == "2026-10-09T07:00:00+00:00"
        store.connection.execute(
            "UPDATE automatic_cache SET expires=?", ((utcnow() - timedelta(seconds=1)).isoformat(),)
        )
        client.search.return_value.list.return_value.execute.side_effect = None
        limited.search().list().execute()
        assert client.search.return_value.list.return_value.execute.call_count == 2


def test_no_internal_api_video_or_elapsed_limit():
    budget = AutomaticBudget(lambda *args: None)
    for i in range(1200):
        budget.before("search", {})
        budget.before("videos", {"part": "snippet", "id": str(i)})
    assert budget.stats == {"api_calls": 2400, "search_calls": 1200, "videos": 1200}


def test_resuming_old_run_prioritizes_new_window_and_skips_expired_search(tmp_path):
    client = api()
    client.search.return_value.list.return_value.execute.return_value = {"items": []}
    with Store(tmp_path) as store:
        now = utcnow()
        run = store.new_run(
            now - timedelta(days=20), now - timedelta(days=13), tmp_path / "exports"
        )
        store.save_job(
            run["id"],
            {"key": "paid:old", "since": run["since"], "until": run["until"], "done": False},
        )
        extend_window(store, run, {"days": 7})
        discover(store, run, client, AutomaticBudget(lambda *args: None), lambda *args: None)
        ranges = [c.kwargs for c in client.search.return_value.list.call_args_list]
        assert len(ranges) == 7
        assert ranges[0]["publishedBefore"] == run["until"]
        assert all(
            datetime.fromisoformat(p["publishedAfter"]) >= now - timedelta(days=7) for p in ranges
        )
        assert next(p for p in store.jobs(run["id"]) if p["key"] == "scan:paid:old")[
            "expired_window"
        ]


@pytest.mark.parametrize(
    ("code", "reason"),
    [("rate_limit_exceeded", "llm_rate_limited"), ("insufficient_quota", "llm_quota_exceeded")],
)
def test_llm_provider_limits_are_distinct_and_safe(code, reason):
    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                429,
                headers={"retry-after": "120"},
                json={"error": {"code": code, "message": "private"}},
            )
        )
    )
    llm = ResearchLLM("synthetic", lambda _: None, client)
    with pytest.raises(LLMError, match="^" + reason + "$") as failure:
        llm.relations(record())
    assert failure.value.feedback == {"retry_seconds": 120}


def test_quota_reset_observes_daylight_saving():
    now = datetime(2026, 11, 1, 7, 30, tzinfo=timezone.utc)
    assert next_quota_reset(now) == datetime(2026, 11, 2, 8, tzinfo=timezone.utc)


def test_crash_between_scan_creation_and_legacy_page_transition_is_recoverable(tmp_path):
    client = api()
    client.search.return_value.list.return_value.execute.return_value = {"items": []}
    with Store(tmp_path) as store:
        run = seed(store)
        store.save_job(
            run["id"],
            {"key": "scan:paid:first", "since": run["since"], "until": run["until"], "done": False},
        )
        discover(store, run, client, AutomaticBudget(lambda *args: None), lambda *args: None)
        page = next(p for p in store.jobs(run["id"]) if p["key"] == "paid:first")
        assert page["done"]
        assert all(p["done"] for p in store.jobs(run["id"]))


def test_latest_details_requeue_completed_video_without_replacing_unknown_receipt(tmp_path):
    client = api()
    client.search.return_value.list.return_value.execute.return_value = {
        "items": [{"id": {"videoId": "ABCDEFGHIJK"}}]
    }
    with Store(tmp_path) as store:
        run = seed(store)
        store.save_job(
            run["id"],
            {"key": "analysis:ABCDEFGHIJK", "records": [record()], "index": 1, "done": True},
        )
        discover(store, run, client, AutomaticBudget(lambda *args: None), lambda *args: None)
        page = next(p for p in store.jobs(run["id"]) if p["key"].startswith("analysis:"))
        assert not page["done"] and page["index"] == 0
        store.save_job(run["id"], {**page, "outbox": {"key": "unknown-receipt", "result": {}}})
        store.save_job(
            run["id"],
            {"key": "scan:again", "since": run["since"], "until": run["until"], "done": False},
        )
        discover(store, run, client, AutomaticBudget(lambda *args: None), lambda *args: None)
        page = next(p for p in store.jobs(run["id"]) if p["key"].startswith("analysis:"))
        assert page["outbox"]["key"] == "unknown-receipt"
        assert page["pending_record"]["title"] == "새 하루"


def test_llm_rate_limit_keeps_video_pending_and_successful_resume_reuses_queue(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("RESEARCH_LLM_APPROVED", "true")
    monkeypatch.setattr("automation.collector.automatic_worker.supplement", lambda *args: ([], []))
    llm, remote = Mock(), Mock()
    llm.relations.side_effect = LLMError("llm_rate_limited", {"retry_seconds": 120})
    remote.post.return_value = {}
    monkeypatch.setattr("automation.collector.automatic_worker.ResearchLLM", lambda *args: llm)
    with Store(tmp_path) as store:
        now = utcnow()
        run = store.new_run(now - timedelta(days=1), now, tmp_path / "exports")
        store.save_job(
            run["id"],
            {"key": "analysis:ABCDEFGHIJK", "records": [record()], "index": 0, "done": False},
        )
        job = {
            "id": "job",
            "lease_token": "lease",
            "options": {"days": 7, "min_views": 1},
            "checkpoint": {"run_id": run["id"]},
        }
        assert run_automatic(
            remote, job, store, Mock(), AutomaticBudget(lambda *args: None), lambda *args: None
        ) == ("PARTIAL", "llm_rate_limited")
        assert store.jobs(run["id"])[0]["index"] == 0
        remote.post.assert_not_called()
        llm.relations.side_effect = None
        llm.relations.return_value = []
        assert run_automatic(
            remote, job, store, Mock(), AutomaticBudget(lambda *args: None), lambda *args: None
        ) == ("COMPLETE", "")
        assert remote.post.call_count == 1


@pytest.mark.parametrize("resource", ["search", "refresh"])
def test_temporary_provider_error_is_a_server_accepted_resumable_reason(tmp_path, resource):
    client = api()
    with Store(tmp_path) as store:
        run = seed(store)
        if resource == "search":
            client.search.return_value.list.return_value.execute.side_effect = APIError(
                "temporary_api_error"
            )
        else:
            client.search.return_value.list.return_value.execute.return_value = {"items": []}
            client.videos.return_value.list.return_value.execute.side_effect = APIError(
                "temporary_api_error"
            )
            store.save_job(run["id"], {"key": "refresh:0", "ids": ["ABCDEFGHIJK"], "done": False})
        assert (
            discover(store, run, client, AutomaticBudget(lambda *args: None), lambda *args: None)
            == "network_error"
        )


def test_invalid_key_during_refresh_is_failed_instead_of_retrying_every_five_minutes(tmp_path):
    client = api()
    client.search.return_value.list.return_value.execute.return_value = {"items": []}
    client.videos.return_value.list.return_value.execute.side_effect = APIError("keyInvalid")
    with Store(tmp_path) as store:
        run = seed(store)
        store.save_job(run["id"], {"key": "refresh:0", "ids": ["ABCDEFGHIJK"], "done": False})
        with pytest.raises(APIError, match="keyInvalid"):
            discover(store, run, client, AutomaticBudget(lambda *args: None), lambda *args: None)


@pytest.mark.parametrize("page_kind", ["analysis", "refresh", "paid"])
def test_long_analysis_collects_new_window_without_waiting_for_entire_backlog(
    tmp_path, monkeypatch, page_kind
):
    from automation.collector import automatic_discovery, automatic_worker

    monkeypatch.setenv("RESEARCH_LLM_APPROVED", "true")
    now = [utcnow()]
    monkeypatch.setattr(automatic_worker, "utcnow", lambda: now[0])
    monkeypatch.setattr(automatic_discovery, "utcnow", lambda: now[0])
    monkeypatch.setattr(automatic_worker, "supplement", lambda *args: ([], []))
    calls = []

    def relations(self, value):
        calls.append(value["video_id"])
        now[0] += timedelta(hours=2)
        return []

    monkeypatch.setattr(ResearchLLM, "relations", relations)
    client, remote = api(), Mock()
    remote.post.return_value = {}
    client.search.return_value.list.return_value.execute.return_value = {"items": []}
    with Store(tmp_path) as store:
        run = store.new_run(now[0] - timedelta(days=1), now[0], tmp_path / "exports")
        records = [{**record(), "video_id": str(i)} for i in range(2)]
        pages = (
            [
                {"key": "analysis:" + str(i), "records": [r], "index": 0, "done": False}
                for i, r in enumerate(records)
            ]
            if page_kind == "analysis"
            else [
                {
                    "key": page_kind + ":batch",
                    "records": records,
                    "index": 0,
                    "done": False,
                    "since": run["since"],
                    "until": run["until"],
                }
            ]
        )
        for page in pages:
            store.save_job(run["id"], page)
        job = {
            "id": "job",
            "lease_token": "lease",
            "options": {"days": 7, "min_views": 1},
            "checkpoint": {"run_id": run["id"]},
        }
        assert run_automatic(
            remote, job, store, client, AutomaticBudget(lambda *args: None), lambda *args: None
        ) == ("COMPLETE", "")
        assert client.search.return_value.list.call_count == 1
        assert calls == ["0", "1"]


def test_search_quota_cannot_hide_authentication_failure_in_refresh(tmp_path):
    client = api()
    client.search.return_value.list.return_value.execute.side_effect = APIError("quotaExceeded")
    client.videos.return_value.list.return_value.execute.side_effect = APIError("authError")
    with Store(tmp_path) as store:
        run = seed(store)
        store.save_job(run["id"], {"key": "refresh:0", "ids": ["ABCDEFGHIJK"], "done": False})
        with pytest.raises(APIError, match="authError"):
            discover(store, run, client, AutomaticBudget(lambda *args: None), lambda *args: None)


@pytest.mark.parametrize(
    ("reason", "delay"), [("llm_rate_limited", 7200), ("llm_quota_exceeded", 3600)]
)
def test_reclaim_preserves_provider_wait_and_resumes_after_deadline(
    tmp_path, monkeypatch, reason, delay
):
    from automation.collector import automatic_discovery, automatic_worker

    monkeypatch.setenv("RESEARCH_LLM_APPROVED", "true")
    monkeypatch.setattr(automatic_worker, "supplement", lambda *args: ([], []))
    now = [utcnow()]
    monkeypatch.setattr(automatic_worker, "utcnow", lambda: now[0])
    monkeypatch.setattr(automatic_discovery, "utcnow", lambda: now[0])
    external = []

    def relations(self, value):
        self.reserve(False)
        external.append(now[0])
        if len(external) == 1:
            raise LLMError(reason, {"retry_seconds": delay})
        return []

    monkeypatch.setattr(ResearchLLM, "relations", relations)
    remote, client = Mock(), api()
    remote.post.return_value = {}
    client.search.return_value.list.return_value.execute.return_value = {"items": []}
    with Store(tmp_path) as store:
        run = store.new_run(now[0] - timedelta(days=1), now[0], tmp_path / "exports")
        store.save_job(
            run["id"], {"key": "analysis:one", "records": [record()], "index": 0, "done": False}
        )
        job = {
            "id": "job",
            "lease_token": "lease",
            "options": {"days": 7, "min_views": 1},
            "checkpoint": {"run_id": run["id"]},
        }

        def invoke():
            return run_automatic(
                remote, job, store, client, AutomaticBudget(lambda *args: None), lambda *args: None
            )

        assert invoke() == ("PARTIAL", reason)
        deadline = AutomaticCache(store).get("llm-pause")["retry_at"]
        now[0] += timedelta(minutes=5)
        assert invoke() == ("PARTIAL", reason)
        assert AutomaticCache(store).get("llm-pause")["retry_at"] == deadline
        assert len(external) == 1
        now[0] = datetime.fromisoformat(deadline) + timedelta(seconds=1)
        assert invoke() == ("COMPLETE", "")
        assert len(external) == 2


def test_new_checkpoint_version_is_durable_before_discovery_failure(tmp_path, monkeypatch):
    from automation.collector import automatic_worker

    monkeypatch.setenv("RESEARCH_LLM_APPROVED", "true")
    monkeypatch.setattr(automatic_worker, "extend_window", lambda *args: None)
    monkeypatch.setattr(automatic_worker, "discover", Mock(side_effect=APIError("invalid_api_key")))
    with Store(tmp_path) as store:
        run = seed(store)
        run["automatic_version"] = 1
        store.save_run(run)
        job = {
            "id": "job",
            "lease_token": "lease",
            "options": {"days": 7, "min_views": 1},
            "checkpoint": {"run_id": run["id"]},
        }
        with pytest.raises(APIError):
            run_automatic(
                Mock(), job, store, api(), AutomaticBudget(lambda *args: None), lambda *args: None
            )
        assert store.get_run(run["id"])["automatic_version"] == 2
        run["automatic_version"] = 3
        store.save_run(run)
        with pytest.raises(LLMError, match="policy_changed"):
            run_automatic(
                Mock(), job, store, api(), AutomaticBudget(lambda *args: None), lambda *args: None
            )


def test_existing_refresh_gets_details_before_new_discovery_quota(tmp_path):
    client = api()
    sequence = []

    def fetch_details(**parameters):
        sequence.append(parameters["id"])
        response = Mock()
        if parameters["id"] == "OLDVIDEO123":
            response.execute.return_value = {"items": []}
        else:
            response.execute.side_effect = APIError("quotaExceeded")
        return response

    client.videos.return_value.list.side_effect = fetch_details
    client.search.return_value.list.return_value.execute.return_value = {
        "items": [{"id": {"videoId": "NEWVIDEO123"}}]
    }
    with Store(tmp_path) as store:
        run = seed(store)
        store.save_job(run["id"], {"key": "refresh:0", "ids": ["OLDVIDEO123"], "done": False})
        assert (
            discover(store, run, client, AutomaticBudget(lambda *args: None), lambda *args: None)
            == "quotaExceeded"
        )
        assert sequence == ["OLDVIDEO123", "OLDVIDEO123", "NEWVIDEO123"]
        refresh = store.job(run["id"], "refresh:0")
        assert refresh["records"][0]["available"] is False
        scan = next(p for p in store.jobs(run["id"]) if p["key"].startswith("scan:"))
        assert scan["ids"] == ["NEWVIDEO123"]


def test_expired_window_drains_buffered_ids_without_searching_old_pages(tmp_path):
    client = api()
    with Store(tmp_path) as store:
        now = utcnow()
        run = store.new_run(now - timedelta(days=9), now - timedelta(days=8), tmp_path / "exports")
        store.save_job(
            run["id"],
            {
                "key": "scan:paid:old",
                "since": run["since"],
                "until": run["until"],
                "ids": ["ABCDEFGHIJK"],
                "next_token": "next",
                "done": False,
            },
        )
        assert (
            discover(store, run, client, AutomaticBudget(lambda *args: None), lambda *args: None)
            == ""
        )
        client.search.assert_not_called()
        assert store.job(run["id"], "analysis:ABCDEFGHIJK")["done"] is False
        scan = store.job(run["id"], "scan:paid:old")
        assert scan["done"] and scan["expired_window"]
        assert "ids" not in scan


@pytest.mark.parametrize(("status", "text"), [("incomplete", "{}"), ("completed", "invalid json")])
def test_failed_model_output_still_records_returned_usage_and_tools(status, text):
    usage = {"input_tokens": 321, "output_tokens": 2000}
    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200,
                json={
                    "status": status,
                    "usage": usage,
                    "output": [
                        {"type": "web_search_call", "action": {}},
                        {"type": "message", "content": [{"type": "output_text", "text": text}]},
                    ],
                },
            )
        )
    )
    observed = []
    llm = ResearchLLM("synthetic", lambda _: None, client)
    llm.observe = observed.append
    with pytest.raises(LLMError, match="llm_request_failed"):
        llm.ask("instructions", {}, {}, search=True)
    assert observed[0]["status"] == "FAILED"
    assert observed[0]["usage"] == usage
    assert observed[0]["web_search_calls"] == 1
    client.close()


def test_first_company_provider_limit_stops_other_brands_and_preserves_deadline(
    tmp_path, monkeypatch
):
    from automation.collector import automatic_worker

    monkeypatch.setenv("RESEARCH_LLM_APPROVED", "true")
    text = "브랜드A의 유료광고를 포함합니다. 브랜드B의 유료광고를 포함합니다."
    video = {**record(), "description": text}
    relations = [
        {
            "brand": brand,
            "product": "제품",
            "kind": "PAID",
            "source_field": "description",
            "excerpt": brand + "의 유료광고를 포함합니다.",
        }
        for brand in ["브랜드A", "브랜드B"]
    ]
    llm, researcher = Mock(), Mock()
    llm.relations.return_value = relations
    researcher.investigate.side_effect = [
        LLMError("llm_rate_limited", {"retry_seconds": 7200}),
        LLMError("llm_rate_limited", {"retry_seconds": 60}),
    ]
    monkeypatch.setattr(automatic_worker, "ResearchLLM", lambda *args: llm)
    monkeypatch.setattr(
        automatic_worker, "AutomaticCompanyResearch", lambda *args, **kwargs: researcher
    )
    remote = Mock()
    with Store(tmp_path) as store:
        now = utcnow()
        run = store.new_run(now - timedelta(days=1), now, tmp_path / "exports")
        store.save_job(
            run["id"], {"key": "analysis:one", "records": [video], "index": 0, "done": False}
        )
        job = {
            "id": "job",
            "lease_token": "lease",
            "options": {"days": 7, "min_views": 1},
            "checkpoint": {"run_id": run["id"]},
        }
        assert run_automatic(
            remote, job, store, Mock(), AutomaticBudget(lambda *args: None), lambda *args: None
        ) == ("PARTIAL", "llm_rate_limited")
        researcher.investigate.assert_called_once()
        remote.post.assert_not_called()
        pause = AutomaticCache(store).get("llm-pause")
        assert datetime.fromisoformat(pause["retry_at"]) >= now + timedelta(seconds=7200)
        assert store.job(run["id"], "analysis:one")["index"] == 0
