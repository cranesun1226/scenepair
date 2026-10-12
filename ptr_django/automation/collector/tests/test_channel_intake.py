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


def test_daily_limit_survives_restart_and_other_calls_continue(tmp_path):
    with Store(tmp_path) as store:
        _, budget, _ = setup(store)
        for _ in range(100):
            budget.before("search", {})
    with Store(tmp_path) as store:
        _, budget, _ = setup(store)
        with pytest.raises(APIError, match="dailyLimitExceeded"):
            budget.before("search", {})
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
