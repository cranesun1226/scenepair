"""보존된 큐에서도 신규 광고 예산·갱신 중복 방지·실제 전송 이력을 검증한다."""

from datetime import timedelta
from unittest.mock import Mock

import httplib2
import pytest
from googleapiclient.errors import HttpError

from automation.collector.automatic_limits import AutomaticBudget
from automation.collector.automatic_refresh import FEED, refresh_step, schedule_refresh
from automation.collector.automatic_worker import AutomaticCache
from automation.collector.research import APIError, execute
from automation.collector.research_store import Store, utcnow
from automation.collector.server_worker import LimitedClient
from automation.collector.tests.test_automatic import record
from automation.collector.youtube_requests import purpose


def setup(store):
    run = store.new_run(utcnow() - timedelta(days=30), utcnow(), store.directory / "exports")
    cache = AutomaticCache(store)
    budget = AutomaticBudget(lambda *args: None)
    budget.bind_cache(cache)
    return run, cache, budget


def test_refresh_limit_preserves_search_details_and_total_on_reopen(tmp_path, monkeypatch):
    # Refresh cap is other // 4 = 1, and the 3 x search reserve (6) still fits under 7.
    monkeypatch.setenv("RESEARCH_YOUTUBE_DAILY_OTHER_CALLS", "7")
    monkeypatch.setenv("RESEARCH_YOUTUBE_DAILY_SEARCH_CALLS", "2")
    with Store(tmp_path) as store:
        run, cache, budget = setup(store)
        raw = Mock()
        raw.videos().list().execute.return_value = {}
        client = LimitedClient(raw, budget)
        with purpose(budget, "refresh", run["id"]):
            client.videos().list(id="ABCDEFGHIJK").execute()
            with pytest.raises(APIError, match="budget_exhausted"):
                client.videos().list(id="ABCDEFGHIJK").execute()
        with purpose(budget, "paid_recent", run["id"]):
            client.search().list(order="date").execute()
            client.videos().list(id="ABCDEFGHIJK").execute()
        before = list(store.connection.execute("SELECT * FROM youtube_daily_usage ORDER BY bucket"))
        history = list(store.connection.execute("SELECT id FROM youtube_requests"))
        assert len(history) == 3
        assert dict((b, n) for _, b, n in before)["other"] == 2
    with Store(tmp_path) as store:
        _, _, budget = setup(store)
        assert (
            list(store.connection.execute("SELECT * FROM youtube_daily_usage ORDER BY bucket"))
            == before
        )
        assert list(store.connection.execute("SELECT id FROM youtube_requests")) == history
        assert not budget.allowance("videos", "refresh")
        assert budget.allowance("videos", "paid_recent")


def test_comments_cannot_consume_future_discovery_reserve(tmp_path, monkeypatch):
    monkeypatch.setenv("RESEARCH_YOUTUBE_DAILY_OTHER_CALLS", "6")
    monkeypatch.setenv("RESEARCH_YOUTUBE_DAILY_SEARCH_CALLS", "2")
    with Store(tmp_path) as store:
        _, _, budget = setup(store)
        with pytest.raises(APIError, match="budget_exhausted"):
            budget.before("commentThreads", {})
        with purpose(budget, "paid_popular"):
            budget.before("videos", {"id": "ABCDEFGHIJK"})
        assert list(store.connection.execute("SELECT resource FROM youtube_requests")) == [
            ("videos",)
        ]


def test_retry_history_is_per_transmission_private_and_survives_old_store(tmp_path, monkeypatch):
    monkeypatch.setattr("automation.collector.research.time.sleep", lambda _: None)
    raw = Mock()
    failure = HttpError(
        httplib2.Response({"status": "503"}), b'{"error":{"errors":[{"reason":"backendError"}]}}'
    )
    raw.videos().list().execute.side_effect = [failure, {"items": []}]
    with Store(tmp_path) as store:
        run, cache, budget = setup(store)
        client = LimitedClient(raw, budget)
        with purpose(budget, "paid_popular", run["id"]):
            execute(
                client.videos().list(id="PRIVATEID01", pageToken="private-token", key="private-key")
            )
        rows = list(
            store.connection.execute(
                "SELECT outcome,http_status,reason,purpose,id_count,finished_at,fingerprint FROM youtube_requests ORDER BY rowid"
            )
        )
        assert [r[0] for r in rows] == ["ERROR", "SUCCESS"]
        assert rows[0][1:3] == (503, "backendError")
        assert all(r[3] == "paid_popular" and r[4] == 1 and r[5] for r in rows)
        assert rows[0][-1] == rows[1][-1]
        assert not any(s in str(rows) for s in ("PRIVATEID01", "private-token", "private-key"))
        assert budget.stats["api_calls"] == 2
        # Existing store cleanup leaves the additive, content-free history intact.
        store.purge()
        assert store.connection.execute("SELECT count(*) FROM youtube_requests").fetchone()[0] == 2


def test_search_fingerprints_distinguish_query_without_storing_search_text(tmp_path):
    with Store(tmp_path) as store:
        _, _, budget = setup(store)
        for query in (None, "private-query-a", "private-query-b", "private-query-a"):
            budget.before("search", {"order": "viewCount", **({"q": query} if query else {})})
        rows = list(store.connection.execute("SELECT * FROM youtube_requests ORDER BY rowid"))
        fingerprints = [r[7] for r in rows]
        assert len(set(fingerprints)) == 3
        assert fingerprints[1] == fingerprints[3]
        assert "private-query" not in str(rows)


@pytest.mark.parametrize("fresh", [False, True])
def test_duplicate_refresh_reuses_latest_record_without_changing_original_ids(tmp_path, fresh):
    with Store(tmp_path) as store:
        run, cache, budget = setup(store)
        video = {
            **record(),
            "published_at": utcnow().isoformat(),
            "fetched_at": (utcnow() - timedelta(days=0 if fresh else 2)).isoformat(),
        }
        store.save_video(video)
        for n in (1, 2):
            store.save_job(
                run["id"], {"key": f"refresh:sample:{n}", "ids": [video["video_id"]], "done": False}
            )
        raw = Mock()
        raw.videos().list().execute.return_value = {
            "items": [
                {
                    "id": video["video_id"],
                    "snippet": {"title": "한국어 광고", "publishedAt": video["published_at"]},
                    "paidProductPlacementDetails": {"hasPaidProductPlacement": True},
                }
            ]
        }
        raw.reset_mock()
        client = LimitedClient(raw, budget)
        for _ in range(2):
            refresh_step(store, run, client, budget, cache)
        assert raw.videos().list.call_count == (0 if fresh else 1)
        assert all(p["ids"] == [video["video_id"]] for p in store.jobs(run["id"], "refresh:"))
        assert store.connection.execute("SELECT count(*) FROM youtube_requests").fetchone()[0] == (
            0 if fresh else 1
        )


def test_nonpaid_old_unknown_refresh_is_retired_without_losing_ids_or_ledger(tmp_path):
    with Store(tmp_path) as store:
        run, cache, budget = setup(store)
        video = {
            **record(),
            "paid_promotion": False,
            "published_at": (utcnow() - timedelta(days=90)).isoformat(),
        }
        store.save_video(video)
        original = {
            "key": "refresh:retained",
            "ids": [video["video_id"], "MISSING0001"],
            "done": False,
        }
        store.save_job(run["id"], original)
        raw = Mock()
        refresh_step(store, run, LimitedClient(raw, budget), budget, cache)
        raw.videos.assert_not_called()
        assert store.video(video["video_id"]) == video
        page = store.job(run["id"], original["key"])
        assert page["ids"] == original["ids"] and page["deferred_by_refresh_policy"]
        assert (
            store.connection.execute("SELECT count(*) FROM youtube_daily_usage").fetchone()[0] == 0
        )


def test_selective_feed_deduplicates_across_pages_and_preserves_broad_cursor(tmp_path):
    with Store(tmp_path) as store:
        run, cache, budget = setup(store)
        cache.set("refresh-feed", {"cursor": "retained-broad"})
        remote = Mock()
        remote.post.side_effect = [
            {"selection_version": 2, "video_ids": ["ABCDEFGHIJK"], "next_cursor": "ABCDEFGHIJK"},
            {
                "selection_version": 2,
                "video_ids": ["ABCDEFGHIJK", "LMNOPQRSTUV"],
                "next_cursor": "",
            },
        ]
        job = {"id": "job", "lease_token": "lease", "options": {"refresh_feed_version": 1}}
        schedule_refresh(store, run, remote, job, cache)
        schedule_refresh(store, run, remote, job, cache)
        jobs = store.jobs(run["id"], "refresh:selective:")
        assert [p["ids"] for p in jobs] == [["ABCDEFGHIJK"], ["LMNOPQRSTUV"]]
        assert cache.get("refresh-feed") == {"cursor": "retained-broad"}
        assert cache.get(FEED) is None


def test_previous_server_cannot_reintroduce_broad_feed(tmp_path):
    with Store(tmp_path) as store:
        run, cache, _ = setup(store)
        remote = Mock()
        remote.post.return_value = {"video_ids": ["ABCDEFGHIJK"], "next_cursor": ""}
        schedule_refresh(
            store,
            run,
            remote,
            {"id": "job", "lease_token": "lease", "options": {"refresh_feed_version": 1}},
            cache,
        )
        assert store.jobs(run["id"], "refresh:") == []


def test_direct_lanes_finish_before_refresh_even_with_old_backlog(tmp_path, monkeypatch):
    from automation.collector.automatic_discovery import extend_window
    from automation.collector.automatic_worker import priority_intake

    monkeypatch.setattr("automation.collector.automatic_worker.schedule_refresh", lambda *a: None)
    with Store(tmp_path) as store:
        run, cache, budget = setup(store)
        old = {
            **record(),
            "video_id": "OLDVIDEO123",
            "published_at": utcnow().isoformat(),
            "fetched_at": (utcnow() - timedelta(days=2)).isoformat(),
        }
        store.save_video(old)
        store.save_job(run["id"], {"key": "refresh:old", "ids": [old["video_id"]], "done": False})
        extend_window(store, run, {}, cache)
        raw = Mock()
        turn = [0]
        events = []

        def search(**params):
            events.append("search")
            turn[0] += 1
            return Mock(
                execute=Mock(
                    return_value={
                        "items": [{"id": {"videoId": "ABCDEFGHIJK"}}],
                        "nextPageToken": str(turn[0]),
                    }
                )
            )

        def videos(**params):
            events.append(params["id"])
            return Mock(
                execute=Mock(
                    return_value={
                        "items": [
                            {
                                "id": params["id"],
                                "snippet": {
                                    "title": "한국어 광고",
                                    "publishedAt": utcnow().isoformat(),
                                },
                                "paidProductPlacementDetails": {"hasPaidProductPlacement": True},
                            }
                        ]
                    }
                )
            )

        raw.search().list.side_effect = search
        raw.videos().list.side_effect = videos
        for i in range(8):
            priority_intake(
                store,
                run,
                LimitedClient(raw, budget),
                budget,
                lambda *a: None,
                {},
                cache,
                Mock(),
                {},
            )
            if i < 7:
                assert "OLDVIDEO123" not in events
        assert events.count("search") == 8 and events[-1] == "OLDVIDEO123"
        assert events.count("ABCDEFGHIJK") == 1
        assert set(store.connection.execute("SELECT purpose FROM youtube_requests")) == {
            ("paid_recent:near",),
            ("paid_recent:week",),
            ("paid_recent:global",),
            ("paid_popular:topics",),
            ("paid_popular:global",),
            ("refresh",),
        }


def test_pending_detail_stays_reserved_after_last_search_is_spent(tmp_path, monkeypatch):
    monkeypatch.setenv("RESEARCH_YOUTUBE_DAILY_SEARCH_CALLS", "1")
    monkeypatch.setenv("RESEARCH_YOUTUBE_DAILY_OTHER_CALLS", "3")
    with Store(tmp_path) as store:
        run, cache, budget = setup(store)
        with purpose(budget, "paid_recent", run["id"]):
            budget.before("search", {})
            store.save_job(
                run["id"],
                {"key": "scan:paid-v1:recent:last", "ids": ["ABCDEFGHIJK"], "done": False},
            )
            with pytest.raises(APIError, match="budget_exhausted"):
                budget.before("commentThreads", {})
            budget.before("videos", {"id": "ABCDEFGHIJK"})
        assert budget.stats["api_calls"] == 2


def test_search_provider_wait_allows_bounded_necessary_refresh(tmp_path, monkeypatch):
    from automation.collector.automatic_worker import priority_intake

    monkeypatch.setattr("automation.collector.automatic_worker.schedule_refresh", lambda *a: None)
    with Store(tmp_path) as store:
        run, cache, budget = setup(store)
        store.save_job(
            run["id"],
            {
                "key": "scan:paid-v1:recent:waiting",
                "done": False,
                "retry_at": (utcnow() + timedelta(hours=1)).isoformat(),
            },
        )
        video = {
            **record(),
            "published_at": utcnow().isoformat(),
            "fetched_at": (utcnow() - timedelta(days=2)).isoformat(),
        }
        store.save_video(video)
        store.save_job(
            run["id"],
            {
                "key": "refresh:expiring",
                "public_validation": True,
                "ids": [video["video_id"]],
                "done": False,
            },
        )
        raw = Mock()
        raw.videos().list().execute.return_value = {"items": []}
        raw.reset_mock()
        priority_intake(
            store, run, LimitedClient(raw, budget), budget, lambda *a: None, {}, cache, Mock(), {}
        )
        raw.search.assert_not_called()
        assert raw.videos().list.call_count == 1
        assert list(store.connection.execute("SELECT purpose FROM youtube_requests")) == [
            ("refresh",)
        ]


def test_legacy_refresh_outbox_is_not_retired_or_rewritten(tmp_path):
    with Store(tmp_path) as store:
        run, cache, budget = setup(store)
        pending = {
            "key": "refresh:receipt",
            "ids": ["UNKNOWN0001"],
            "done": False,
            "outbox": {"key": "same-receipt", "result": {"preserve": "as-is"}},
        }
        store.save_job(run["id"], pending)
        raw = Mock()
        refresh_step(store, run, LimitedClient(raw, budget), budget, cache)
        assert store.job(run["id"], pending["key"]) == pending
        raw.videos.assert_not_called()
