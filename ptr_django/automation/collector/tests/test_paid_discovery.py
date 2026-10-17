"""직접 수집의 선택 범위·예산·재시작·기존 원장 보존 계약."""

import json
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

import pytest

from automation.collector import (
    automatic_limits,
    automatic_worker,
    research_store,
)
from automation.collector.automatic_discovery import discover, extend_window, retire_broad_discovery
from automation.collector.automatic_limits import AutomaticBudget
from automation.collector.automatic_worker import AutomaticCache
from automation.collector.relationship_sources import creator_comments
from automation.collector.research import APIError
from automation.collector.research_store import Store, utcnow
from automation.collector.server_worker import LimitedClient
from automation.collector.tests.test_automatic import record


def setup(store):
    run = store.new_run(utcnow() - timedelta(days=30), utcnow(), store.directory / "exports")
    cache = AutomaticCache(store)
    budget = AutomaticBudget(lambda *args: None)
    budget.bind_cache(cache)
    return run, cache, budget


def test_two_lanes_bound_pages_and_keep_cursors_without_repeating_details(tmp_path):
    client = Mock()
    responses = [
        {"items": [{"id": {"videoId": "ABCDEFGHIJK"}}], "nextPageToken": str(i)} for i in range(8)
    ]
    client.search().list().execute.side_effect = responses
    published = (utcnow() - timedelta(days=1)).isoformat()
    client.videos().list().execute.return_value = {
        "items": [
            {
                "id": "ABCDEFGHIJK",
                "snippet": {"title": "한국어 광고", "publishedAt": published},
                "statistics": {"viewCount": "3"},
                "paidProductPlacementDetails": {"hasPaidProductPlacement": True},
            }
        ]
    }
    client.reset_mock()
    with Store(tmp_path) as store:
        run, cache, budget = setup(store)
        extend_window(store, run, {}, cache)
        for _ in range(10):
            assert (
                discover(
                    store, run, LimitedClient(client, budget), budget, lambda *a: None, {}, cache
                )
                == ""
            )
        scans = store.jobs(run["id"], "scan:")
        assert {(p["scope"], p["pages"]) for p in scans} == {("recent", 3), ("popular", 5)}
        assert all(p["done"] and p["truncated"] and p["token"] for p in scans)
        assert budget.stats["search_calls"] == 8
        assert budget.stats["detail_cache_hits"] == 7
        assert len(store.jobs(run["id"], "analysis:")) == 1  # 저조회수 최신도 보존한다.
        assert client.videos().list.call_count == 1
        for call in client.search().list.call_args_list:
            params = call.kwargs
            assert params["videoPaidProductPlacement"] == "true"
            assert params["regionCode"] == "KR" and params["relevanceLanguage"] == "ko"
            assert "q" not in params and params["order"] in {"date", "viewCount"}
    client.reset_mock()
    with Store(tmp_path) as store:
        resumed, cache, budget = setup(store)
        extend_window(store, resumed, {}, cache)
        assert all(p["done"] for p in store.jobs(resumed["id"], "scan:"))
        discover(store, resumed, LimitedClient(client, budget), budget, lambda *a: None, {}, cache)
        client.search.assert_not_called()
        client.videos.assert_not_called()


def test_transition_preserves_raw_ledger_outbox_and_transfers_buffered_ids_once(tmp_path):
    with Store(tmp_path) as store:
        old, cache, budget = setup(store)
        saved = record()
        store.save_video(saved)
        store.connection.execute(
            "INSERT INTO llm_calls VALUES ('retained','fingerprint','{}',?)",
            (utcnow().isoformat(),),
        )
        store.connection.commit()
        outbox = {
            "key": "analysis:retained",
            "records": [saved],
            "done": False,
            "index": 0,
            "outbox": {"key": "same-receipt", "result": {}},
        }
        store.save_job(old["id"], outbox)
        original = {
            "key": "scan:legacy",
            "done": False,
            "ids": ["ABCDEFGHIJK"],
            "token": "saved-search",
            "next_token": "saved-next",
        }
        store.save_job(old["id"], original)
        current, _, _ = setup(store)
        before = list(store.connection.execute("SELECT * FROM llm_calls"))
        retire_broad_discovery(store, current)
        retire_broad_discovery(store, current)
        assert store.video(saved["video_id"]) == saved
        assert list(store.connection.execute("SELECT * FROM llm_calls")) == before
        assert store.job(old["id"], outbox["key"]) == outbox
        retired = store.job(old["id"], original["key"])
        assert all(retired[k] == v for k, v in original.items() if k != "done")
        assert retired["done"] and retired["retired_discovery"]
        buffered = store.jobs(current["id"], "refresh:buffered:")
        assert len(buffered) == 1 and buffered[0]["ids"] == original["ids"]


def test_daily_budgets_survive_reopen_and_reset_at_pacific_midnight(tmp_path, monkeypatch):
    now = [datetime(2026, 11, 1, 7, 30, tzinfo=timezone.utc)]  # DST 종료일: 다음 자정은 25시간 뒤.
    for module in (automatic_limits, automatic_worker, research_store):
        monkeypatch.setattr(module, "utcnow", lambda: now[0])
    monkeypatch.setenv("RESEARCH_YOUTUBE_DAILY_SEARCH_CALLS", "1")
    monkeypatch.setenv("RESEARCH_YOUTUBE_DAILY_COMMENT_CALLS", "1")
    with Store(tmp_path) as store:
        _, cache, budget = setup(store)
        budget.before("search", {})
        budget.before("commentThreads", {})
        with pytest.raises(APIError, match="budget_exhausted"):
            budget.before("comments", {})
        budget.before("videos", {})
        with pytest.raises(APIError, match="budget_exhausted"):
            budget.before("search", {})
        assert cache.get("youtube-budget-pause:search")["retry_at"] == "2026-11-02T08:00:00+00:00"
    with Store(tmp_path) as store:
        _, _, budget = setup(store)
        with pytest.raises(APIError, match="budget_exhausted"):
            budget.before("search", {})
        now[0] = datetime(2026, 11, 2, 8, tzinfo=timezone.utc)
        budget.before("search", {})
        assert budget.stats["search_calls"] == 1


def test_detail_budget_does_not_repeat_search_after_restart(tmp_path, monkeypatch):
    monkeypatch.setenv("RESEARCH_YOUTUBE_DAILY_OTHER_CALLS", "0")
    client = Mock()
    client.search().list().execute.return_value = {"items": [{"id": {"videoId": "ABCDEFGHIJK"}}]}
    client.reset_mock()
    with Store(tmp_path) as store:
        run, cache, budget = setup(store)
        extend_window(store, run, {}, cache)
        assert (
            discover(store, run, LimitedClient(client, budget), budget, lambda *a: None, {}, cache)
            == "budget_exhausted"
        )
        pending = next(p for p in store.jobs(run["id"], "scan:") if p.get("ids"))
        assert pending["ids"] == ["ABCDEFGHIJK"] and not pending["done"]
        assert client.search().list.call_count == 1
        client.videos().list().execute.assert_not_called()


def test_bounded_comment_scan_retains_cursor_and_creator_evidence_on_reopen(tmp_path):
    client = Mock()
    client.commentThreads().list().execute.return_value = {
        "items": [
            {
                "snippet": {
                    "topLevelComment": {
                        "id": "creator",
                        "snippet": {
                            "authorChannelId": {"value": record()["channel_id"]},
                            "textOriginal": "브랜드A 유료광고",
                        },
                    }
                }
            }
        ],
        "nextPageToken": "next",
    }
    video = record()
    with Store(tmp_path) as store:
        cache = AutomaticCache(store)
        sources, errors = creator_comments(video, client, cache, 1)
        assert sources[0]["comment_id"] == "creator" and errors == ["source_scan_limited"]
    with Store(tmp_path) as store:
        sources, errors = creator_comments(video, client, AutomaticCache(store), 1)
        assert sources[0]["comment_id"] == "creator" and errors == ["source_scan_limited"]
        assert client.commentThreads().list().execute.call_count == 1
        cursor = AutomaticCache(store).get("creator-comment-scan:v1:" + video["video_id"])
        assert cursor["thread_token"] == "next"
        assert json.dumps(cursor, ensure_ascii=False).count("브랜드A 유료광고") == 1


def test_new_run_inherits_direct_scan_ids_and_cursor_without_resetting_history(tmp_path):
    from automation.collector.automatic_backlog import inherit_analysis
    from automation.collector.automatic_discovery import save_scan
    from automation.collector.automatic_worker import CACHE_VERSION

    with Store(tmp_path) as store:
        source, cache, budget = setup(store)
        source["algorithm_version"] = CACHE_VERSION
        store.save_run(source)
        extend_window(store, source, {}, cache)
        page = store.jobs(source["id"], "scan:")[0]
        page.update(ids=["ABCDEFGHIJK"], token="persisted", next_token="next", pages=1)
        save_scan(store, source, page, cache)
        target, _, _ = setup(store)
        target["algorithm_version"] = CACHE_VERSION
        store.save_run(target)
        assert inherit_analysis(store, target, CACHE_VERSION) == 2
        extend_window(store, target, {}, cache)
        inherited = store.job(target["id"], page["key"])
        assert inherited["ids"] == page["ids"]
        assert inherited["token"] == "persisted" and inherited["pages"] == 1
        assert len(store.jobs(target["id"], "scan:")) == 2
        assert store.job(source["id"], page["key"])["transferred_to"]["run_id"] == target["id"]
        assert inherit_analysis(store, target, CACHE_VERSION) == 0


def test_comment_budget_denial_keeps_video_request_allowance(tmp_path, monkeypatch):
    from automation.collector.automatic_analysis import cached_comments

    monkeypatch.setenv("RESEARCH_YOUTUBE_DAILY_COMMENT_CALLS", "0")
    with Store(tmp_path) as store:
        _, cache, budget = setup(store)
        client = Mock()
        video = record()
        _, errors, next_at = cached_comments(
            video, cache, lambda: creator_comments(video, LimitedClient(client, budget), cache, 4)
        )
        assert errors == ["budget_exhausted"]
        assert next_at == cache.get("youtube-budget-pause:comments")["retry_at"]
        assert cache.get("creator-comment-scan:v1:" + video["video_id"])["requests"] == 0
        client.commentThreads().list().execute.assert_not_called()


def test_foreign_date_results_switch_to_recent_korean_relevance_with_same_page_cap(tmp_path):
    with Store(tmp_path) as store:
        run, cache, budget = setup(store)
        extend_window(store, run, {}, cache)
        for page in store.jobs(run["id"], "scan:"):
            if page["scope"] == "popular":
                page["done"] = True
                store.save_job(run["id"], page)
        client = Mock()
        client.search().list().execute.side_effect = [
            {"items": [{"id": {"videoId": "FOREIGN0001"}}], "nextPageToken": "foreign-next"},
            {"items": [{"id": {"videoId": "KOREAN00001"}}], "nextPageToken": "korean-next"},
            {"items": []},
        ]

        def details(**params):
            korean = params["id"] == "KOREAN00001"
            response = Mock()
            response.execute.return_value = {
                "items": [
                    {
                        "id": params["id"],
                        "snippet": {
                            "title": "한국어 광고" if korean else "advertisement",
                            "defaultAudioLanguage": "ko" if korean else "en",
                            "publishedAt": (utcnow() - timedelta(hours=1)).isoformat(),
                        },
                        "paidProductPlacementDetails": {"hasPaidProductPlacement": True},
                    }
                ]
            }
            return response

        client.videos().list.side_effect = details
        client.reset_mock()
        for _ in range(4):
            discover(store, run, LimitedClient(client, budget), budget, lambda *a: None, {}, cache)
        assert budget.stats["search_calls"] == 3
        assert [c.kwargs["order"] for c in client.search().list.call_args_list] == [
            "date",
            "relevance",
            "relevance",
        ]
        page = next(p for p in store.jobs(run["id"], "scan:") if p["scope"] == "recent")
        assert page["date_cursor"]["token"] == "foreign-next"
        assert page["done"] and page["pages"] == 3
        assert datetime.fromisoformat(page["until"]) - datetime.fromisoformat(
            page["fallback_since"]
        ) == timedelta(hours=48)
        assert [p["key"] for p in store.jobs(run["id"], "analysis:")] == ["analysis:KOREAN00001"]


def test_http_retries_share_the_same_four_request_comment_allowance(tmp_path):
    with Store(tmp_path) as store:
        _, cache, budget = setup(store)
        client = Mock()
        client.commentThreads().list().execute.side_effect = TimeoutError(
            "synthetic network failure"
        )
        sources, errors = creator_comments(record(), LimitedClient(client, budget), cache, 2)
        assert sources == [] and errors == ["source_scan_limited"]
        assert budget.stats["youtube_comment_calls"] == 2
        assert client.commentThreads().list().execute.call_count == 2


def test_original_date_cursor_expires_without_extending_it_by_fallback_fetch(tmp_path):
    with Store(tmp_path) as store:
        run, _, _ = setup(store)
        page = {
            "key": "scan:paid-v1:recent:old",
            "done": True,
            "source_fetched_at": utcnow().isoformat(),
            "token": "fresh-korean-cursor",
            "date_cursor": {
                "token": "expired-original",
                "fetched_at": (utcnow() - timedelta(days=31)).isoformat(),
            },
        }
        store.save_job(run["id"], page)
        store.purge()
        retained = store.job(run["id"], page["key"])
        assert retained["token"] == "fresh-korean-cursor"
        assert "date_cursor" not in retained
