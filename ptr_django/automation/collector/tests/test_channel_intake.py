import json
from datetime import datetime, timedelta
from unittest.mock import Mock

import httplib2
import pytest
from googleapiclient.errors import HttpError

from automation.collector.automatic_limits import AutomaticBudget
from automation.collector.automatic_worker import AutomaticCache
from automation.collector.channel_discovery import search_channels
from automation.collector.channel_intake import collect_candidates
from automation.collector.research import APIError, execute
from automation.collector.research_store import Store, utcnow
from automation.collector.server_worker import LimitedClient

CHANNEL = "UC" + "1" * 22
VIDEO = "ABCDEFGHIJK"
JOB = {"id": "job", "lease_token": "lease"}


@pytest.mark.parametrize("limited", [False, True])
def test_acquisition_turn_collects_multiple_channels_and_stops_on_provider_limit(
    tmp_path, monkeypatch, limited
):
    # 실제 페이지·채널 완료 계약으로 묶음 처리와 중간 실패의 복구성을 확인한다.
    monkeypatch.setattr("automation.collector.channel_intake.time.monotonic", lambda: 0)
    channels = ["UC" + str(i) * 22 for i in range(1, 9)]
    with Store(tmp_path) as store:
        run, budget, cache = setup(store)
        budget.bind_cache(cache)
        api, remote = Mock(), Mock()
        remote.post.side_effect = lambda op, body: (
            {"channels": [{"channel_id": c, "token": c} for c in channels]}
            if op == "channel-candidates"
            else {"updated": 1}
        )
        api.channels.return_value.list.return_value.execute.return_value = {
            "items": [
                {"id": c, "contentDetails": {"relatedPlaylists": {"uploads": "pl-" + c}}}
                for c in channels
            ]
        }
        pages = api.playlistItems.return_value.list.return_value.execute
        if limited:
            pages.side_effect = [
                {"items": []},
                {"items": []},
                HttpError(
                    httplib2.Response({"status": "403"}),
                    b'{"error":{"errors":[{"reason":"quotaExceeded"}]}}',
                ),
            ]
        else:
            pages.return_value = {"items": []}
        collect_candidates(store, run, remote, JOB, LimitedClient(api, budget), budget, cache, 8)
        assert api.channels.return_value.list.call_count == 1
        assert pages.call_count == (3 if limited else 8)
        assert budget.stats["channel_seed_completed"] == (2 if limited else 8)
        assert len(cache.get("channel-intake:v1")) == (6 if limited else 0)
        if limited:
            assert cache.get("youtube-pause:other")["reason"] == "quotaExceeded"
        api.videos.assert_not_called()


def setup(store):
    run = store.new_run(utcnow() - timedelta(days=90), utcnow(), store.directory / "exports")
    run["collection_options"] = {"days": 90, "target_language": "ko", "min_views": 0}
    budget, cache = AutomaticBudget(lambda *args: None), AutomaticCache(store)
    budget.bind_cache(cache)
    return run, budget, cache


def test_search_retains_page_until_server_ack(tmp_path):
    with Store(tmp_path) as store:
        run, budget, cache = setup(store)
        raw, remote = Mock(), Mock()
        raw.search.return_value.list.return_value.execute.return_value = {
            "items": [{"id": {"channelId": CHANNEL}, "snippet": {"title": "한국 요리"}}],
            "nextPageToken": "next",
        }
        remote.post.side_effect = RuntimeError("synthetic server wait")
        client = LimitedClient(raw, budget)
        with pytest.raises(RuntimeError):
            search_channels(store, run, client, budget, remote, JOB, cache)
        remote.post.side_effect = None
        search_channels(store, run, client, budget, remote, JOB, cache)
        assert raw.search.return_value.list.call_count == 1
        assert raw.search.return_value.list.call_args.kwargs["type"] == "channel"
        assert remote.post.call_args.args[1]["channels"] == [
            {"channel_id": CHANNEL, "language_hint": "ko"}
        ]
        assert cache.get("channel-search-state:v1")["pages"]["0"]["token"] == "next"


def test_search_budget_survives_restart_and_keeps_non_search_available(tmp_path, monkeypatch):
    monkeypatch.setenv("RESEARCH_YOUTUBE_DAILY_SEARCH_CALLS", "2")
    with Store(tmp_path) as store:
        _, budget, _ = setup(store)
        budget.before("search", {"type": "channel"})
        budget.before("search", {"type": "video"})
    with Store(tmp_path) as store:
        _, budget, _ = setup(store)
        with pytest.raises(APIError, match="budget_exhausted"):
            budget.before("search", {"type": "video"})
        budget.before("videos", {"part": "snippet", "id": VIDEO})
        assert budget.stats["api_calls"] == 1


def test_daily_429_is_not_retried(tmp_path):
    with Store(tmp_path) as store:
        _, budget, cache = setup(store)
        raw = Mock()
        raw.search.return_value.list.return_value.execute.side_effect = HttpError(
            httplib2.Response({"status": "429", "reason": "Too Many Requests"}),
            json.dumps(
                {
                    "error": {
                        "message": "Quota exceeded for limit 'Search Queries per day'",
                        "status": "RESOURCE_EXHAUSTED",
                    }
                }
            ).encode(),
        )
        with pytest.raises(APIError, match="dailyLimitExceeded"):
            execute(LimitedClient(raw, budget).search().list(type="channel"))
        assert raw.search.return_value.list.return_value.execute.call_count == 1
        assert cache.get("youtube-pause:search")["reason"] == "dailyLimitExceeded"


def test_seed_without_paid_video_collects_90_days_and_reports_progress(tmp_path):
    with Store(tmp_path) as store:
        run, budget, cache = setup(store)
        raw, remote = Mock(), Mock()
        remote.post.side_effect = lambda op, body: (
            {"channels": [{"channel_id": CHANNEL, "token": "token"}]}
            if op == "channel-candidates"
            else {}
        )
        raw.channels.return_value.list.return_value.execute.return_value = {
            "items": [
                {"id": CHANNEL, "contentDetails": {"relatedPlaylists": {"uploads": "playlist"}}}
            ]
        }
        raw.playlistItems.return_value.list.return_value.execute.return_value = {
            "items": [
                {"contentDetails": {"videoId": VIDEO, "videoPublishedAt": utcnow().isoformat()}}
            ]
        }
        raw.videos.return_value.list.return_value.execute.return_value = {
            "items": [
                {
                    "id": VIDEO,
                    "snippet": {
                        "channelId": CHANNEL,
                        "title": "광고 영상",
                        "defaultLanguage": "ko",
                        "publishedAt": utcnow().isoformat(),
                    },
                    "statistics": {"viewCount": "1"},
                    "paidProductPlacementDetails": {"hasPaidProductPlacement": True},
                }
            ]
        }
        client = LimitedClient(raw, budget)
        collect_candidates(store, run, remote, JOB, client, budget, cache)
        assert store.job(run["id"], "analysis:" + VIDEO)
        assert not cache.get("channel-intake:v1")
        assert (
            utcnow()
            - datetime.fromisoformat(
                store.job(run["id"], f"uploads:{CHANNEL}:backfill:initial:90")["since"]
            )
        ).days == 90
        assert remote.post.call_args.args[0] == "channel-progress"
        assert remote.post.call_args.args[1]["backfill"] is True
        raw.search.assert_not_called()


def test_existing_recent_scan_does_not_skip_required_90_day_backfill(tmp_path):
    with Store(tmp_path) as store:
        run, budget, cache = setup(store)
        now = utcnow().isoformat()
        cache.set(
            "channel:" + CHANNEL,
            {
                "id": CHANNEL,
                "fetched_at": now,
                "playlist_id": "playlist",
                "last_success": now,
                "next_at": now,
            },
        )
        raw, remote = Mock(), Mock()
        remote.post.side_effect = lambda op, body: (
            {"channels": [{"channel_id": CHANNEL, "token": "token", "backfill": True}]}
            if op == "channel-candidates"
            else {}
        )
        raw.playlistItems.return_value.list.return_value.execute.return_value = {
            "items": [],
            "nextPageToken": "more",
        }
        collect_candidates(store, run, remote, JOB, LimitedClient(raw, budget), budget, cache)
        assert raw.playlistItems.return_value.list.call_count == 1
        assert cache.get("channel-intake:v1")[0]["scope"] == "backfill"
        assert remote.post.call_args.args[0] == "channel-candidates"
        assert not store.job(run["id"], f"uploads:{CHANNEL}:backfill:initial:90")["done"]


def test_missing_uploads_playlist_skips_one_channel_and_continues_without_erasing_history(tmp_path):
    healthy = "UC" + "2" * 22
    with Store(tmp_path) as store:
        run, budget, cache = setup(store)
        now = utcnow().isoformat()
        for channel in (CHANNEL, healthy):
            cache.set(
                "channel:" + channel,
                {
                    "id": channel,
                    "fetched_at": now,
                    "playlist_id": "playlist-" + channel,
                    "next_at": now,
                },
            )
        retained = {"video_id": VIDEO, "fetched_at": now, "title": "existing synthetic result"}
        store.save_video(retained)
        store.connection.execute(
            "INSERT INTO llm_calls VALUES ('prior','fingerprint','{}',?)", (now,)
        )
        store.connection.commit()
        raw, remote = Mock(), Mock()
        incoming = [
            {"channel_id": CHANNEL, "token": "one"},
            {"channel_id": healthy, "token": "two"},
        ]

        def response(op, body):
            if op == "channel-candidates":
                rows = incoming[:]
                incoming.clear()
                return {"channels": rows}
            return {}

        remote.post.side_effect = response
        raw.playlistItems.return_value.list.return_value.execute.side_effect = [
            HttpError(
                httplib2.Response({"status": "404"}),
                json.dumps({"error": {"errors": [{"reason": "playlistNotFound"}]}}).encode(),
            ),
            {"items": []},
        ]
        client = LimitedClient(raw, budget)
        assert collect_candidates(store, run, remote, JOB, client, budget, cache) == ""
        assert remote.post.call_args.args[1]["state"] == "unavailable"
        page = store.job(run["id"], f"uploads:{CHANNEL}:backfill:initial:90")
        assert page["done"] and page["api_error"]["reason"] == "playlistNotFound"
        assert cache.get("channel:" + CHANNEL)["playlist_id"] is None
        assert collect_candidates(store, run, remote, JOB, client, budget, cache) == ""
        assert remote.post.call_args.args[1]["state"] == "complete"
        assert cache.get("channel-intake:v1") == []
        assert store.video(VIDEO) == retained
        assert store.connection.execute("SELECT count(*) FROM llm_calls").fetchone()[0] == 1
        raw.videos.assert_not_called()
