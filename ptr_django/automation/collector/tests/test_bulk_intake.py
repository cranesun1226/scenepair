"""전체 채널 확보, 분석 독립성, 90일 경계와 중단 재개를 검증한다."""

from datetime import timedelta
from decimal import Decimal
from unittest.mock import Mock

import pytest

from automation.collector.automatic_discovery import extend_window
from automation.collector.automatic_intake import collect_known_uploads
from automation.collector.automatic_limits import AutomaticBudget
from automation.collector.automatic_llm import LLMError, ResearchLLM
from automation.collector.automatic_uploads import schedule_uploads, uploads_step
from automation.collector.automatic_usage import PRICE_BOOK, estimated_cost
from automation.collector.automatic_worker import AutomaticCache, run_automatic
from automation.collector.research import APIError
from automation.collector.research_store import Store, utcnow
from automation.collector.server_worker import LimitedClient
from automation.collector.tests.test_automatic import record


def seed(store, count):
    cache = AutomaticCache(store)
    now = utcnow()
    run = store.new_run(now - timedelta(days=90), now, store.directory / "exports")
    for i in range(count):
        channel = f"UC{i:022d}"
        store.save_video({**record(), "video_id": f"S{i:010d}", "channel_id": channel})
        cache.set(
            "channel:" + channel,
            {
                "id": channel,
                "playlist_id": "UU" + channel[2:],
                "fetched_at": now.isoformat(),
                "next_at": now.isoformat(),
            },
        )
    return run, cache


def client():
    api = Mock()
    api.playlistItems.return_value.list.return_value.execute.return_value = {"items": []}
    api.search.return_value.list.return_value.execute.return_value = {"items": []}
    return api


def collect(store, run, cache, api, budget=None):
    return collect_known_uploads(
        store, run, api, budget or AutomaticBudget(lambda *args: None), cache, 90, uploads_step
    )


def test_known_channels_complete_without_search_or_llm(tmp_path):
    api = client()
    count = 4
    with Store(tmp_path) as store:
        run, cache = seed(store, count)
        assert collect(store, run, cache, api) == ""
        assert run["uploads_intake"]["completed_channels"] == count
        assert run["uploads_intake"]["pending_channels"] == 0
        assert api.playlistItems.return_value.list.call_count == count
        api.search.assert_not_called()
        api.videos.assert_not_called()
        assert store.connection.execute("SELECT count(*) FROM llm_calls").fetchone()[0] == 0
        assert collect(store, run, cache, api) == ""
        assert api.playlistItems.return_value.list.call_count == count


def test_model_failure_does_not_wait_for_every_channel_to_be_collected(tmp_path, monkeypatch):
    monkeypatch.setenv("RESEARCH_LLM_APPROVED", "true")
    monkeypatch.setattr(
        "automation.collector.automatic_worker.creator_comments", lambda *args: ([], [])
    )
    api, remote = client(), Mock()
    remote.post.return_value = {"video_ids": [], "next_cursor": ""}
    with Store(tmp_path) as store:
        run, cache = seed(store, 3)
        store.save_job(
            run["id"], {"key": "analysis:seed", "records": [record()], "index": 0, "done": False}
        )

        def unavailable(self, *args):
            assert store.get_run(run["id"])["uploads_intake"]["completed_channels"] == 1
            raise LLMError("llm_auth_failed")

        monkeypatch.setattr(ResearchLLM, "advertisers", unavailable)
        job = {
            "id": "job",
            "lease_token": "lease",
            "options": {"days": 90, "min_views": 0, "refresh_feed_version": 1},
            "checkpoint": {"run_id": run["id"]},
        }
        assert run_automatic(
            remote, job, store, api, AutomaticBudget(lambda *args: None), lambda *args: None
        ) == ("FAILED", "llm_auth_failed")
        assert not store.job(run["id"], "analysis:seed")["done"]
        assert api.playlistItems.return_value.list.call_count == 1


def test_two_pages_cutoff_and_unpaid_filter_with_restart(tmp_path):
    api = client()
    with Store(tmp_path) as store:
        run, cache = seed(store, 1)
        now = utcnow()
        ids = ["PAIDVIDEO01", "UNPAIDVID01", "SECONDVID01", "OUTSIDE0091"]
        api.playlistItems.return_value.list.return_value.execute.side_effect = [
            {
                "items": [
                    {
                        "contentDetails": {
                            "videoId": v,
                            "videoPublishedAt": (now - timedelta(days=1)).isoformat(),
                        }
                    }
                    for v in ids[:2]
                ],
                "nextPageToken": "second",
            },
            {
                "items": [
                    {
                        "contentDetails": {
                            "videoId": ids[2],
                            "videoPublishedAt": (now - timedelta(days=89)).isoformat(),
                        }
                    },
                    {
                        "contentDetails": {
                            "videoId": ids[3],
                            "videoPublishedAt": (now - timedelta(days=91)).isoformat(),
                        }
                    },
                ],
                "nextPageToken": "outside",
            },
        ]
        api.videos.return_value.list.return_value.execute.side_effect = [
            APIError("network_error"),
            {
                "items": [
                    {
                        "id": v,
                        "snippet": {
                            "channelId": "UC0000000000000000000000",
                            "title": "한국어 영상",
                            "publishedAt": now.isoformat(),
                        },
                        "paidProductPlacementDetails": {"hasPaidProductPlacement": v != ids[1]},
                    }
                    for v in ids[:2]
                ]
            },
            {
                "items": [
                    {
                        "id": ids[2],
                        "snippet": {
                            "title": "한국어 영상",
                            "publishedAt": (now - timedelta(days=89)).isoformat(),
                        },
                        "paidProductPlacementDetails": {"hasPaidProductPlacement": True},
                    }
                ]
            },
        ]
        assert collect(store, run, cache, api) == "network_error"
        page = next(p for p in store.jobs(run["id"], "uploads:") if not p["done"])
        assert page["ids"] == ids[:2]
        page.pop("retry_at")
        store.save_job(run["id"], page)
        assert collect(store, run, cache, api) == ""
        assert api.playlistItems.return_value.list.call_count == 2
        assert {p["key"] for p in store.jobs(run["id"], "analysis:")} == {
            "analysis:" + ids[0],
            "analysis:" + ids[2],
        }
        assert store.video(ids[1])["paid_promotion"] is False
        assert store.video(ids[3]) is None
        assert run["uploads_intake"]["completed_channels"] == 1
        api.search.assert_not_called()


def test_search_generation_cannot_complete_recent_uploads_and_period_expansion(tmp_path):
    with Store(tmp_path) as store:
        run, cache = seed(store, 1)
        channel = "UC0000000000000000000000"
        cache.set(
            "discovery:uploads:" + channel + ":backfill:initial:7",
            {
                "key": "uploads:" + channel + ":backfill:initial:7",
                "scope": "backfill",
                "done": True,
            },
        )
        schedule_uploads(store, run, cache, 90)
        assert not store.job(run["id"], "uploads:" + channel + ":backfill:initial:90")["done"]
        store.save_job(run["id"], {"key": "uploads:recent", "scope": "recent", "done": False})
        extend_window(store, run, {"days": 90}, cache)
        assert not store.job(run["id"], "uploads:recent")["done"]


def test_initial_bulk_cache_reuses_detail_without_extending_source_age(tmp_path):
    api = client()
    with Store(tmp_path) as store:
        run, cache = seed(store, 1)
        original = store.video("S0000000000")["fetched_at"]
        api.playlistItems.return_value.list.return_value.execute.return_value = {
            "items": [
                {
                    "contentDetails": {
                        "videoId": "S0000000000",
                        "videoPublishedAt": utcnow().isoformat(),
                    }
                }
            ]
        }
        budget = AutomaticBudget(lambda *args: None)
        collect(store, run, cache, api, budget)
        assert store.video("S0000000000")["fetched_at"] == original
        assert budget.stats["uploads_detail_cache_hits"] == 1
        api.videos.assert_not_called()


@pytest.mark.parametrize("age_days", [2, 31])
def test_initial_bulk_reuses_retained_detail_but_fetches_new_ids_in_one_batch(tmp_path, age_days):
    api = client()
    with Store(tmp_path) as store:
        run, cache = seed(store, 1)
        previous = store.video("S0000000000")
        previous["fetched_at"] = (utcnow() - timedelta(days=age_days)).isoformat()
        store.save_video(previous)
        original = previous["fetched_at"]
        ids = ["S0000000000"] + [f"N{i:010d}" for i in range(49)]
        api.playlistItems.return_value.list.return_value.execute.return_value = {
            "items": [
                {"contentDetails": {"videoId": v, "videoPublishedAt": utcnow().isoformat()}}
                for v in ids
            ],
        }
        api.videos.return_value.list.return_value.execute.return_value = {"items": []}
        schedule_uploads(store, run, cache, 90)
        for page in store.jobs(run["id"], "uploads:"):
            if page["scope"] == "recent":
                page["done"] = True
                store.save_job(run["id"], page)
        budget = AutomaticBudget(lambda *args: None)
        uploads_step(store, run, api, budget, cache, 90, scheduled=True)
        assert api.playlistItems.return_value.list.call_args.kwargs["maxResults"] == 50
        retained = age_days < 30
        assert api.videos.return_value.list.call_args.kwargs["id"].split(",") == (
            ids[1:] if retained else ids
        )
        assert api.videos.return_value.list.call_count == 1
        assert budget.stats["uploads_detail_cache_hits"] == int(retained)
        if retained:
            assert store.video(ids[0])["fetched_at"] == original
        else:
            assert store.video(ids[0])["fetched_at"] != original
        assert all(store.video(v) is not None for v in ids)


def test_legacy_90_day_cursor_is_transferred_without_restarting_playlist(tmp_path):
    api = client()
    with Store(tmp_path) as store:
        run, cache = seed(store, 1)
        key = "uploads:UC0000000000000000000000:backfill:initial"
        store.save_job(
            run["id"],
            {
                "key": key,
                "channel_id": "UC0000000000000000000000",
                "scope": "backfill",
                "since": (utcnow() - timedelta(days=90, minutes=10)).isoformat(),
                "scheduled_at": utcnow().isoformat(),
                "persistent": True,
                "token": "saved-next",
                "done": False,
            },
        )
        collect(store, run, cache, api)
        assert store.job(run["id"], key)["superseded"]
        assert api.playlistItems.return_value.list.call_args.kwargs["pageToken"] == "saved-next"
        assert run["uploads_intake"]["completed_channels"] == 1


def test_fast_price_is_twice_standard_and_reasoning_not_counted_twice():
    measurement = {
        "returned_model": "gpt-6-luna",
        "service_tier": "fast",
        "pricing_context": "short",
        "input_tokens": 1000000,
        "output_tokens": 1000000,
        "cached_tokens": 0,
        "cache_write_tokens": 0,
        "reasoning_tokens": 800000,
    }
    assert Decimal(estimated_cost(measurement, PRICE_BOOK)["usd"]) == Decimal("1.20")
    assert Decimal(
        estimated_cost({**measurement, "service_tier": "standard"}, PRICE_BOOK)["usd"]
    ) == Decimal("0.60")
    assert estimated_cost({**measurement, "service_tier": "unknown"}, PRICE_BOOK) is None


def test_metadata_circuit_does_not_block_known_official_playlists(tmp_path):
    api = client()
    with Store(tmp_path) as store:
        run, cache = seed(store, 1)
        store.save_video(
            {**record(), "video_id": "OTHERSEED01", "channel_id": "UC1111111111111111111111"}
        )
        cache.set(
            "youtube-circuit:channels",
            {"retry_at": (utcnow() + timedelta(minutes=30)).isoformat()},
            days=1,
        )
        budget = AutomaticBudget(lambda *args: None)
        budget.bind_cache(cache)
        assert collect(store, run, cache, LimitedClient(api, budget), budget) == "circuit_open"
        assert api.playlistItems.return_value.list.call_count == 1
        api.channels.assert_not_called()
        assert run["uploads_intake"]["completed_channels"] == 1
        assert run["uploads_intake"]["pending_channels"] == 1


def test_expired_old_channel_completion_cannot_cover_current_missing_channel(tmp_path):
    api = client()
    api.channels.return_value.list.return_value.execute.return_value = {"items": []}
    with Store(tmp_path) as store:
        run, cache = seed(store, 1)
        store.save_job(
            run["id"],
            {
                "key": "uploads:UC0000000000000000000000:backfill:initial:90",
                "scope": "backfill",
                "done": True,
            },
        )
        store.forget_video("S0000000000")
        store.save_video(
            {**record(), "video_id": "OTHERSEED01", "channel_id": "UC1111111111111111111111"}
        )
        collect(store, run, cache, api)
        assert run["uploads_intake"]["phase"] == "waiting"
        assert run["uploads_intake"]["completed_channels"] == 0
        assert run["uploads_intake"]["pending_channels"] == 1


def test_detail_circuit_still_drains_channel_with_cached_official_details(tmp_path):
    api = client()
    with Store(tmp_path) as store:
        run, cache = seed(store, 2)
        cache.set(
            "youtube-circuit:videos",
            {"retry_at": (utcnow() + timedelta(minutes=30)).isoformat()},
            days=1,
        )
        api.playlistItems.return_value.list.return_value.execute.side_effect = [
            {
                "items": [
                    {
                        "contentDetails": {
                            "videoId": "MISSINGID01",
                            "videoPublishedAt": utcnow().isoformat(),
                        }
                    }
                ]
            },
            {
                "items": [
                    {
                        "contentDetails": {
                            "videoId": "S0000000001",
                            "videoPublishedAt": utcnow().isoformat(),
                        }
                    }
                ]
            },
        ]
        budget = AutomaticBudget(lambda *args: None)
        budget.bind_cache(cache)
        assert collect(store, run, cache, LimitedClient(api, budget), budget) == "circuit_open"
        assert api.playlistItems.return_value.list.call_count == 2
        assert api.videos.return_value.list.return_value.execute.call_count == 0
        assert run["uploads_intake"]["completed_channels"] == 1
        assert run["uploads_intake"]["pending_channels"] == 1


def test_old_seven_day_completed_marker_cannot_prove_ninety_day_coverage(tmp_path):
    api = client()
    with Store(tmp_path) as store:
        run, cache = seed(store, 1)
        key = "uploads:UC0000000000000000000000:backfill:initial"
        store.save_job(
            run["id"],
            {
                "key": key,
                "channel_id": "UC0000000000000000000000",
                "scope": "backfill",
                "since": (utcnow() - timedelta(days=97)).isoformat(),
                "scheduled_at": (utcnow() - timedelta(days=90)).isoformat(),
                "persistent": True,
                "done": True,
            },
        )
        collect(store, run, cache, api)
        assert api.playlistItems.return_value.list.call_count == 1
        assert "pageToken" not in api.playlistItems.return_value.list.call_args.kwargs
        assert run["uploads_intake"]["completed_channels"] == 1


def test_metadata_circuit_never_uses_expired_playlist_or_loops(tmp_path):
    api = client()
    with Store(tmp_path) as store:
        run, cache = seed(store, 1)
        channel = "UC0000000000000000000000"
        cache.set(
            "channel:" + channel,
            {
                "id": channel,
                "playlist_id": "expired-playlist",
                "fetched_at": (utcnow() - timedelta(days=31)).isoformat(),
                "next_at": utcnow().isoformat(),
            },
            days=30,
        )
        cache.set(
            "youtube-circuit:channels",
            {"retry_at": (utcnow() + timedelta(minutes=30)).isoformat()},
            days=1,
        )
        store.save_job(
            run["id"],
            {
                "key": "uploads:" + channel + ":backfill:initial:90",
                "channel_id": channel,
                "scope": "backfill",
                "since": run["since"],
                "done": False,
            },
        )
        budget = AutomaticBudget(lambda *args: None)
        budget.bind_cache(cache)
        assert collect(store, run, cache, LimitedClient(api, budget), budget) == "circuit_open"
        api.playlistItems.assert_not_called()
        api.channels.assert_not_called()
        assert run["uploads_intake"]["completed_channels"] == 0
        assert run["uploads_intake"]["pending_channels"] == 1


def test_compact_completed_checkpoint_rehydrates_without_recollecting(tmp_path):
    with Store(tmp_path) as store:
        run, cache = seed(store, 1)
        channel = "UC" + "0" * 22
        key = f"uploads:{channel}:backfill:initial:90"
        compact = {
            "key": key,
            "scope": "backfill",
            "since": run["since"],
            "done": True,
            "completed_at": utcnow().isoformat(),
            "persistent": True,
        }
        cache.set("discovery:" + key, compact, days=3650)
        cache.set(
            "channel:" + channel,
            {**cache.get("channel:" + channel), "last_success": utcnow().isoformat()},
        )
        api, budget = client(), AutomaticBudget(lambda *args: None)
        uploads_step(store, run, api, budget, cache, 90, channels={channel}, restrict_pages=True)
        page = store.job(run["id"], key)
        assert page["done"] and page["channel_id"] == channel
        api.playlistItems.return_value.list.assert_not_called()
        page.pop("channel_id")
        page.pop("playlist_id")
        store.save_job(run["id"], page)
        uploads_step(store, run, api, budget, cache, 90, channels={channel}, restrict_pages=True)
        assert store.job(run["id"], key)["done"]
        api.playlistItems.return_value.list.assert_not_called()
