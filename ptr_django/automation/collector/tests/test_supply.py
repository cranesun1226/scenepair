"""공급 확대의 재시작·실패·범위 경계를 실제 저장소와 합성 제공자로 검증한다."""

from datetime import datetime, timedelta
from unittest.mock import Mock

import httpx
import pytest

from automation.collector import automatic_limits
from automation.collector.automatic_analysis import analysis_fingerprint, cached_comments, evaluate
from automation.collector.automatic_discovery import discover, extend_window, save_scan
from automation.collector.automatic_limits import AutomaticBudget
from automation.collector.automatic_llm import LLMError
from automation.collector.automatic_refresh import schedule_refresh
from automation.collector.automatic_uploads import schedule_uploads, uploads_step
from automation.collector.automatic_usage import CallLedger, clean_measurement
from automation.collector.automatic_worker import CACHE_VERSION, AutomaticCache, run_automatic
from automation.collector.research import APIError, execute
from automation.collector.research_store import Store, utcnow
from automation.collector.server_worker import LimitedClient
from automation.collector.tests.test_automatic import model, raw, record


def bind(llm, store):
    ledger = CallLedger(store)
    llm.before_dispatch, llm.observe = ledger.start, ledger.finish
    return ledger


@pytest.mark.parametrize("bad", [None, "name", "product", "alias", "links"])
def test_one_hundred_resumes_do_not_repeat_normal_or_minor_or_repaired_input(tmp_path, bad):
    items = [raw()]
    if bad == "name":
        items += [raw("존재하지않음")]
    elif bad == "product":
        items[0]["product"] = "없는제품"
    elif bad == "alias":
        items[0]["aliases"] = [{"name": "없는별칭", "kind": "BRAND", "source_id": 0}]
    elif bad == "links":
        items[0]["link_indexes"] = [999]
    llm, requests = model(items)
    with Store(tmp_path) as store:
        ledger = bind(llm, store)
        cache, page = AutomaticCache(store), {}
        video = record()
        for i in range(100):
            video["fetched_at"] = utcnow().isoformat()
            value, _ = evaluate(video, page, llm, cache, store, {}, CACHE_VERSION)
            assert value["advertisers"][0]["name"] == "브랜드A"
        expected = 2 if bad == "name" else 1
        assert len(requests) == ledger.totals()["llm_calls"] == expected
        assert ledger.totals()["llm_repair_calls"] == int(bad == "name")
        assert requests[0]["prompt_cache_options"] == {"mode": "explicit", "ttl": "30m"}
        assert requests[0]["input"][0]["content"][0]["prompt_cache_breakpoint"] == {
            "mode": "explicit"
        }
        llm.client.close()


def test_unknown_repair_preserves_valid_first_relation_without_recharging(tmp_path):
    llm, requests = model([raw(), raw("없는브랜드")])
    with Store(tmp_path) as store:
        ledger = bind(llm, store)
        cache, page, video = AutomaticCache(store), {}, record()
        initial, pending = evaluate(video, page, llm, cache, store, {}, CACHE_VERSION)
        assert pending
        llm.client.close()
        count = []

        def timeout(request):
            count.append(1)
            raise httpx.ReadTimeout("synthetic secret URL", request=request)

        llm.client = httpx.Client(transport=httpx.MockTransport(timeout))
        for _ in range(2):
            try:
                value, _ = evaluate(video, page, llm, cache, store, {}, CACHE_VERSION)
            except LLMError:
                pass
        for _ in range(100):
            value, pending = evaluate(video, page, llm, cache, store, {}, CACHE_VERSION)
            assert value["advertisers"] == initial["advertisers"] and pending is None
        assert len(count) == 1 and ledger.totals()["llm_calls"] == 2
        assert ledger.totals()["llm_usage_unknown"] == 1
        assert "synthetic secret" not in str(
            list(store.connection.execute("SELECT payload FROM llm_calls"))
        )
        llm.client.close()


def test_three_unobserved_dispatches_survive_store_reopen_and_block_post(tmp_path):
    video = record()
    key = analysis_fingerprint(video, CACHE_VERSION)
    with Store(tmp_path) as store:
        ledger = CallLedger(store)
        for i in range(3):
            ledger.start({"call_id": str(i), "fingerprint": key, "purpose": "initial"})
    with Store(tmp_path) as store:
        llm = Mock()
        value, pending = evaluate(video, {}, llm, AutomaticCache(store), store, {}, CACHE_VERSION)
        assert not value["advertisers"] and pending is None
        llm.advertisers.assert_not_called()
        assert CallLedger(store).totals()["llm_usage_unknown"] == 3


def comment(video, key, text):
    return {
        "kind": "creator_comment",
        "text": text,
        "author_channel_id": video["channel_id"],
        "video_id": video["video_id"],
        "comment_id": key,
        "checked_at": video["fetched_at"],
    }


def test_comments_cached_twenty_times_and_transient_error_keeps_original_time(tmp_path):
    video = record()
    source = comment(video, "a", "브랜드A 소개")
    with Store(tmp_path) as store:
        cache = AutomaticCache(store)
        fetch = Mock(return_value=([source], []))
        for _ in range(20):
            assert cached_comments(video, cache, fetch)[0] == [source]
        assert fetch.call_count == 1
        prior = cache.get("comments:" + video["video_id"])
        prior["next_at"] = (utcnow() - timedelta(seconds=1)).isoformat()
        cache.set("comments:" + video["video_id"], prior)
        fetch.return_value = ([], ["network_error"])
        sources, errors, _ = cached_comments(video, cache, fetch)
        assert errors == ["network_error"] and sources == [source]
        assert sources[0]["checked_at"] == source["checked_at"]


def test_comment_order_reuses_legacy_cache_and_remaps_source_and_body_change_calls(tmp_path):
    video = {**record(), "description": ""}
    video["supplemental_sources"] = [
        comment(video, "z", "브랜드A 추천 https://branda.example/"),
        comment(video, "a", "새 영상 소개 https://other.example/"),
    ]
    llm, requests = model([raw(link_indexes=[0])])
    old_result = llm.advertisers(video)
    assert old_result["advertisers"][0]["source_field"] == "creator_comment:0"
    with Store(tmp_path) as store:
        cache = AutomaticCache(store)
        cache.set("advertisers:" + analysis_fingerprint(video, CACHE_VERSION), old_result)
        bind(llm, store)
        first, _ = evaluate(video, {}, llm, cache, store, {}, CACHE_VERSION)
        assert first["advertisers"][0]["source_field"] == "creator_comment:1"
        assert first["advertisers"][0]["links"] == old_result["advertisers"][0]["links"]
        assert first["advertisers"][0]["link_indexes"] == [1]
        video["supplemental_sources"].reverse()
        second, _ = evaluate(video, {}, llm, cache, store, {}, CACHE_VERSION)
        assert second == first and len(requests) == 1
        video["supplemental_sources"][0]["text"] += " 수정한 안내"
        evaluate(video, {}, llm, cache, store, {}, CACHE_VERSION)
        assert len(requests) == 2
    llm.client.close()


def test_cost_ledger_idempotent_unknown_usage_and_output_reasoning_not_double_counted(tmp_path):
    with Store(tmp_path) as store:
        ledger = CallLedger(store)
        base = {
            "call_id": "one",
            "fingerprint": "opaque",
            "model": "gpt-6-luna",
            "returned_model": "gpt-6-luna",
            "service_tier": "default",
            "purpose": "initial",
            "status": "COMPLETE",
        }
        ledger.start(base)
        measurement = {
            **base,
            "usage": {
                "input_tokens": 1000,
                "output_tokens": 1000,
                "input_tokens_details": {"cached_tokens": 200, "cache_write_tokens": 100},
                "output_tokens_details": {"reasoning_tokens": 500},
            },
        }
        assert ledger.finish(measurement)
        assert not ledger.finish(measurement)
        report = ledger.report({"newly_public_videos": 1})
        assert report["llm_output_tokens"] == 1000 and report["llm_calls"] == 1
        assert report["cost_by_purpose"]["initial"]["known_usd"] == "0.0005845"
        assert ledger.report({"newly_public_videos": 0})["calls_per_new_public_video"] is None
        assert clean_measurement({})["input_tokens"] is None
        assert clean_measurement({"usage": {"input_tokens": 0, "output_tokens": 0}})["usage_known"]


def empty_client():
    client = Mock()
    for name in ("search", "channels", "playlistItems", "videos"):
        getattr(client, name).return_value.list.return_value.execute.return_value = {"items": []}
    return client


def new_run(store):
    return store.new_run(utcnow() - timedelta(days=90), utcnow(), store.directory / "exports")


def test_two_lane_cursors_persist_across_runs_with_bounded_windows(tmp_path):
    client = empty_client()
    client.search.return_value.list.return_value.execute.return_value = {
        "items": [],
        "nextPageToken": "second",
    }
    with Store(tmp_path) as store:
        cache, run, budget = (
            AutomaticCache(store),
            new_run(store),
            AutomaticBudget(lambda *args: None),
        )
        cache.set("watermark", {"covered_until": utcnow().isoformat()})
        extend_window(store, run, {"days": 90}, cache)
        for _ in range(2):
            discover(store, run, client, budget, lambda *args: None, {"days": 90}, cache)
        visited = [p for p in store.jobs(run["id"]) if p.get("visited_at")]
        assert {p["scope"] for p in visited} == {"recent", "popular"}
        assert all(p["token"] == "second" for p in visited)
        archive = next(p for p in visited if p["scope"] == "popular")
        assert datetime.fromisoformat(archive["since"]) < utcnow() - timedelta(days=29)
        another = new_run(store)
        extend_window(store, another, {"days": 90}, cache)
        assert store.job(another["id"], archive["key"])["token"] == "second"
        archive.update(done=True)
        save_scan(store, another, archive, cache)
        third = new_run(store)
        extend_window(store, third, {"days": 90}, cache)
        assert store.job(third["id"], archive["key"])["done"]
        assert {p["order"] for p in store.jobs(third["id"])} == {"date", "relevance", "viewCount"}


def test_direct_window_boundary_language_all_and_deduplication(tmp_path):
    client = empty_client()
    now = utcnow()
    ids = ["DAY089VIDEO", "DAY091VIDEO"]
    client.search.return_value.list.return_value.execute.return_value = {
        "items": [{"id": {"videoId": v}} for v in ids]
    }
    client.videos.return_value.list.return_value.execute.return_value = {
        "items": [
            {
                "id": v,
                "snippet": {
                    "title": "한국어 광고",
                    "publishedAt": (now - timedelta(days=age)).isoformat(),
                },
                "paidProductPlacementDetails": {"hasPaidProductPlacement": True},
            }
            for v, age in zip(ids, [6, 31], strict=True)
        ]
    }
    with Store(tmp_path) as store:
        run, budget = new_run(store), AutomaticBudget(lambda *args: None)
        for order in ("date", "viewCount"):
            store.save_job(
                run["id"],
                {
                    "key": "scan:paid-v1:" + order,
                    "since": (now - timedelta(days=30)).isoformat(),
                    "until": run["until"],
                    "max_pages": 3,
                    "order": order,
                    "language": "all",
                    "scope": "recent" if order == "date" else "popular",
                    "done": False,
                },
            )
        for _ in range(3):
            discover(store, run, client, budget, lambda *args: None, {"days": 90})
        assert [p["key"] for p in store.jobs(run["id"]) if p["key"].startswith("analysis:")] == [
            "analysis:DAY089VIDEO"
        ]
        assert all(
            "relevanceLanguage" not in call.kwargs
            and "q" not in call.kwargs
            and call.kwargs["regionCode"] == "KR"
            for call in client.search.return_value.list.call_args_list
        )


def test_api_failure_cools_its_resource_then_probes_and_success_resets(tmp_path, monkeypatch):
    clock = [utcnow()]
    monkeypatch.setattr(automatic_limits, "utcnow", lambda: clock[0])
    monkeypatch.setattr("automation.collector.research.time.sleep", lambda _: None)
    client = empty_client()
    client.search.return_value.list.return_value.execute.side_effect = TimeoutError("secret")
    with Store(tmp_path) as store:
        cache, budget = AutomaticCache(store), AutomaticBudget(lambda *args: None)
        budget.bind_cache(cache)
        limited = LimitedClient(client, budget)
        with pytest.raises(APIError, match="network_error") as caught:
            execute(limited.search().list())
        assert caught.value.diagnostics["category"] == "timeout"
        with pytest.raises(APIError, match="circuit_open"):
            execute(limited.search().list())
        assert client.search.return_value.list.return_value.execute.call_count == 3
        assert execute(limited.videos().list())["items"] == []
        clock[0] += timedelta(minutes=16)
        with pytest.raises(APIError, match="network_error"):
            execute(limited.search().list())
        state = cache.get("youtube-circuit:search")
        assert datetime.fromisoformat(state["retry_at"]) == clock[0] + timedelta(minutes=15)
        clock[0] += timedelta(minutes=16)
        client.search.return_value.list.return_value.execute.side_effect = None
        execute(limited.search().list())
        assert cache.get("youtube-circuit:search") is None


def test_failed_latest_page_does_not_block_next_scope(tmp_path):
    client = empty_client()
    client.search.return_value.list.return_value.execute.side_effect = [
        APIError("network_error"),
        {"items": []},
    ]
    with Store(tmp_path) as store:
        run, budget = new_run(store), AutomaticBudget(lambda *args: None)
        for scope in ("recent", "popular"):
            store.save_job(
                run["id"],
                {
                    "key": "scan:paid-v1:" + scope,
                    "order": "date" if scope == "recent" else "viewCount",
                    "language": "ko",
                    "max_pages": 3,
                    "scope": scope,
                    "since": run["since"],
                    "until": run["until"],
                    "done": False,
                },
            )
        assert discover(store, run, client, budget, lambda *args: None) == "network_error"
        assert discover(store, run, client, budget, lambda *args: None) == ""
        assert store.job(run["id"], "scan:paid-v1:popular")["done"]


def test_independent_refresh_schedules_twice_in_unfinished_run_and_batches_fifty(
    tmp_path, monkeypatch
):
    from automation.collector import automatic_refresh

    now = [utcnow()]
    monkeypatch.setattr(automatic_refresh, "utcnow", lambda: now[0])
    monkeypatch.setattr("automation.collector.automatic_worker.utcnow", lambda: now[0])
    monkeypatch.setattr("automation.collector.research_store.utcnow", lambda: now[0])
    with Store(tmp_path) as store:
        cache, run = AutomaticCache(store), new_run(store)
        video = {**record(), "fetched_at": (now[0] - timedelta(days=2)).isoformat()}
        store.save_video(video)
        remote = Mock()
        remote.post.return_value = {
            "selection_version": 2,
            "video_ids": [video["video_id"]],
            "next_cursor": "",
        }
        job = {"id": "job", "lease_token": "lease", "options": {"refresh_feed_version": 1}}
        schedule_refresh(store, run, remote, job, cache)
        schedule_refresh(store, run, remote, job, cache)
        assert remote.post.call_count == 1
        now[0] += timedelta(hours=25)
        schedule_refresh(store, run, remote, job, cache)
        assert remote.post.call_count == 2 and not run["complete"]
        pages = [p for p in store.jobs(run["id"]) if p["key"].startswith("refresh:")]
        assert len(pages) == 2 and all(len(p["ids"]) <= 50 for p in pages)


@pytest.mark.parametrize("cycle", [False, True])
def test_refresh_cursors_follow_server_collation_and_reject_cycles(tmp_path, cycle):
    # en_US orders B after a; Python's ASCII comparison orders B before a.
    first, second, final = "aaaaaaaaaaa", "BBBBBBBBBBB", "CCCCCCCCCCC"
    remote = Mock()
    remote.post.side_effect = [
        {"selection_version": 2, "video_ids": [first], "next_cursor": first},
        {"selection_version": 2, "video_ids": [second], "next_cursor": second},
        {
            "selection_version": 2,
            "video_ids": [first if cycle else final],
            "next_cursor": first if cycle else "",
        },
    ]
    job = {"id": "job", "lease_token": "lease", "options": {"refresh_feed_version": 1}}
    with Store(tmp_path) as store:
        run = new_run(store)
        schedule_refresh(store, run, remote, job, AutomaticCache(store))
        schedule_refresh(store, run, remote, job, AutomaticCache(store))
        if cycle:
            with pytest.raises(LLMError, match="invalid_refresh_feed"):
                schedule_refresh(store, run, remote, job, AutomaticCache(store))
        else:
            schedule_refresh(store, run, remote, job, AutomaticCache(store))
            pages = [p for p in store.jobs(run["id"]) if p["key"].startswith("refresh:")]
            assert [p["ids"] for p in pages] == [[first], [second], [final]]
            assert AutomaticCache(store).get("refresh-feed") is None
        assert [c.args[1]["cursor"] for c in remote.post.call_args_list] == ["", first, second]


def test_uploads_use_official_playlist_and_recent_cursor_during_backfill(tmp_path):
    client = empty_client()
    client.channels.return_value.list.return_value.execute.return_value = {
        "items": [
            {
                "id": "creator-channel",
                "contentDetails": {"relatedPlaylists": {"uploads": "official-playlist"}},
            }
        ]
    }
    client.playlistItems.return_value.list.return_value.execute.return_value = {
        "items": [
            {"contentDetails": {"videoId": "ABCDEFGHIJK", "videoPublishedAt": utcnow().isoformat()}}
        ],
        "nextPageToken": "second",
    }
    client.videos.return_value.list.return_value.execute.return_value = {
        "items": [
            {
                "id": "ABCDEFGHIJK",
                "snippet": {
                    "title": "한국어 광고",
                    "channelId": "creator-channel",
                    "publishedAt": utcnow().isoformat(),
                },
                "paidProductPlacementDetails": {"hasPaidProductPlacement": True},
            }
        ]
    }
    with Store(tmp_path) as store:
        store.save_video(record())
        cache, run, budget = (
            AutomaticCache(store),
            new_run(store),
            AutomaticBudget(lambda *args: None),
        )
        # 이미 backfill 중인 채널의 최신 조회가 24시간 후에도 교대한다.
        cache.set(
            "channel:creator-channel",
            {
                "id": "creator-channel",
                "next_at": utcnow().isoformat(),
                "last_success": (utcnow() - timedelta(days=2)).isoformat(),
            },
        )
        for _ in range(3):
            uploads_step(store, run, client, budget, cache, 90)
        calls = client.playlistItems.return_value.list.call_args_list
        assert len(calls) == 2 and all(c.kwargs["playlistId"] == "official-playlist" for c in calls)
        pages = [p for p in store.jobs(run["id"]) if p["key"].startswith("uploads:")]
        assert {p["scope"] for p in pages if p.get("token")} == {"recent", "backfill"}
        assert len([p for p in store.jobs(run["id"]) if p["key"].startswith("analysis:")]) == 1
        another = new_run(store)
        schedule_uploads(store, another, cache, 90)
        assert all(p.get("token") == "second" for p in store.jobs(another["id"]))


def test_complete_worker_interleaves_search_analysis_and_second_route_uses_cache(
    tmp_path, monkeypatch
):
    from automation.collector import automatic_worker

    monkeypatch.setenv("RESEARCH_LLM_APPROVED", "true")
    monkeypatch.setattr(automatic_worker, "creator_comments", lambda *args: ([], []))
    llm, requests = model([raw()])
    monkeypatch.setattr(automatic_worker, "ResearchLLM", lambda *args: llm)
    sequence = []
    client = empty_client()

    def search():
        sequence.append("search")
        return {"items": [{"id": {"videoId": "ABCDEFGHIJK"}}]}

    client.search.return_value.list.return_value.execute.side_effect = search
    client.videos.return_value.list.return_value.execute.return_value = {
        "items": [
            {
                "id": "ABCDEFGHIJK",
                "snippet": {
                    "title": record()["title"],
                    "description": record()["description"],
                    "publishedAt": utcnow().isoformat(),
                },
                "paidProductPlacementDetails": {"hasPaidProductPlacement": True},
            }
        ]
    }
    remote = Mock()

    def post(operation, body):
        sequence.append(operation)
        return (
            {"completed": 1}
            if operation == "automatic-results"
            else {"video_ids": [], "next_cursor": ""}
        )

    remote.post.side_effect = post
    with Store(tmp_path) as store:
        job = {
            "id": "job",
            "lease_token": "lease",
            "options": {"days": 90, "min_views": 0, "refresh_feed_version": 1},
        }
        assert (
            run_automatic(
                remote, job, store, client, AutomaticBudget(lambda *args: None), lambda *args: None
            )[0]
            == "COMPLETE"
        )
        assert sequence.index("automatic-results") < sequence.index(
            "search", sequence.index("search") + 1
        )
        assert len(requests) == 1 and client.search.return_value.list.call_count == 5


def test_raw_expiry_does_not_reset_dispatch_limit_or_keep_expired_outbox(tmp_path):
    video = record()
    key = analysis_fingerprint(video, CACHE_VERSION)
    with Store(tmp_path) as store:
        run, ledger = new_run(store), CallLedger(store)
        for i in range(3):
            ledger.start({"call_id": str(i), "fingerprint": key, "purpose": "initial"})
        # Simulate 31 days without retaining real API source or usage rows.
        old = (utcnow() - timedelta(days=31)).isoformat()
        store.connection.execute("UPDATE llm_calls SET started_at=?", (old,))
        stale = {**video, "fetched_at": old}
        store.save_job(
            run["id"],
            {
                "key": "analysis:old",
                "records": [stale],
                "index": 0,
                "done": False,
                "outbox_algorithm": CACHE_VERSION,
                "outbox": {"key": "receipt", "result": {"record": stale}},
            },
        )
        store.purge()
        llm = Mock()
        evaluate(
            {**video, "fetched_at": utcnow().isoformat()},
            {},
            llm,
            AutomaticCache(store),
            store,
            {},
            CACHE_VERSION,
        )
        llm.advertisers.assert_not_called()
        assert ledger.dispatches(key) == 3 and ledger.totals()["llm_calls"] == 0
        page = store.job(run["id"], "analysis:old")
        assert not page["records"] and "outbox" not in page
        assert page["superseded_receipts"][0]["key"] == "receipt"
        assert store.job(run["id"], "refresh:retention:analysis:old")["ids"] == [video["video_id"]]


@pytest.mark.parametrize(
    "reason,empty",
    [
        ("commentsDisabled", True),
        ("network_error", False),
        ("circuit_open", False),
        ("forbidden", False),
    ],
)
def test_terminal_comment_empty_and_transient_cache_are_distinct(tmp_path, reason, empty):
    video = record()
    source = comment(video, "one", "브랜드A")
    with Store(tmp_path) as store:
        cache = AutomaticCache(store)
        cache.set(
            "comments:" + video["video_id"],
            {
                "sources": [source],
                "errors": [],
                "next_at": (utcnow() - timedelta(seconds=1)).isoformat(),
            },
        )
        sources, _, next_at = cached_comments(video, cache, lambda: ([], [reason]))
        assert sources == ([] if empty else [source])
        interval = datetime.fromisoformat(next_at) - utcnow()
        assert interval < timedelta(hours=2) if not empty else interval > timedelta(hours=23)


def test_legacy_pending_gets_only_one_remaining_repair(tmp_path):
    llm, requests = model([raw(), raw("없는브랜드")])
    with Store(tmp_path) as store:
        bind(llm, store)
        cache = AutomaticCache(store)
        page = {"validation_feedback": {"rejected_reasons": ["invalid_advertiser"]}}
        for _ in range(100):
            evaluate(record(), page, llm, cache, store, {}, CACHE_VERSION)
        assert len(requests) == 1
        assert CallLedger(store).totals()["llm_repair_calls"] == 1
        assert CallLedger(store).state(analysis_fingerprint(record(), CACHE_VERSION))[
            "legacy_attempts_unknown"
        ]
    llm.client.close()


def test_upload_metadata_original_expiry_not_extended_by_recent_scan(tmp_path, monkeypatch):
    from automation.collector import automatic_uploads

    clock = [utcnow()]
    monkeypatch.setattr(automatic_uploads, "utcnow", lambda: clock[0])
    client = empty_client()
    client.channels.return_value.list.return_value.execute.return_value = {
        "items": [
            {
                "id": "creator-channel",
                "contentDetails": {"relatedPlaylists": {"uploads": "official-playlist"}},
            }
        ]
    }
    with Store(tmp_path) as store:
        cache, run, budget = (
            AutomaticCache(store),
            new_run(store),
            AutomaticBudget(lambda *args: None),
        )
        store.save_video(record())
        uploads_step(store, run, client, budget, cache, 90)
        original = (
            datetime.fromisoformat(cache.get("channel:creator-channel")["fetched_at"])
            + timedelta(days=30)
        ).isoformat()
        uploads_step(store, run, client, budget, cache, 90)
        assert (
            cache.db.execute(
                "SELECT expires FROM automatic_cache WHERE key='channel:creator-channel'"
            ).fetchone()[0]
            <= original
        )
        clock[0] += timedelta(days=31)
        store.save_video({**record(), "fetched_at": clock[0].isoformat()})
        uploads_step(store, run, client, budget, cache, 90)
        assert client.channels.return_value.list.call_count == 2


def test_purge_promotes_fresh_pending_and_expires_old_comment_source(tmp_path):
    video = record()
    stale = {**video, "fetched_at": (utcnow() - timedelta(days=31)).isoformat()}
    with Store(tmp_path) as store:
        run = new_run(store)
        store.save_job(
            run["id"],
            {
                "key": "analysis:mixed",
                "records": [stale, {**video, "video_id": "SECONDVID12"}],
                "index": 0,
                "done": False,
                "outbox": {"key": "receipt", "result": {"record": stale}},
                "pending_record": video,
            },
        )
        expired_comment = {**video, "supplemental_sources": [comment(video, "a", "옛 댓글")]}
        expired_comment["supplemental_sources"][0]["checked_at"] = stale["fetched_at"]
        store.save_video(expired_comment)
        store.save_job(
            run["id"], {"key": "analysis:comment", "records": [expired_comment], "done": False}
        )
        store.purge()
        page = store.job(run["id"], "analysis:mixed")
        assert (
            not page["done"]
            and page["records"] == [video, {**video, "video_id": "SECONDVID12"}]
            and "pending_record" not in page
        )
        assert store.video(video["video_id"]) is None
        assert not store.job(run["id"], "analysis:comment")["records"]


def test_expired_playlist_cursor_refetches_channel_metadata_before_playlist(tmp_path):
    client = empty_client()
    client.channels.return_value.list.return_value.execute.return_value = {
        "items": [
            {
                "id": "creator-channel",
                "contentDetails": {"relatedPlaylists": {"uploads": "new-official"}},
            }
        ]
    }
    with Store(tmp_path) as store:
        run = new_run(store)
        old = (utcnow() - timedelta(days=31)).isoformat()
        store.save_job(
            run["id"],
            {
                "key": "uploads:old",
                "channel_id": "creator-channel",
                "playlist_id": "expired",
                "scope": "backfill",
                "since": run["since"],
                "source_fetched_at": old,
                "token": "expired-token",
                "done": False,
            },
        )
        store.purge()
        cache, budget = AutomaticCache(store), AutomaticBudget(lambda *args: None)
        uploads_step(store, run, client, budget, cache, 90)
        uploads_step(store, run, client, budget, cache, 90)
        assert client.channels.return_value.list.call_count == 1
        assert (
            client.playlistItems.return_value.list.call_args.kwargs["playlistId"] == "new-official"
        )
        assert "pageToken" not in client.playlistItems.return_value.list.call_args.kwargs


def test_missing_upload_playlist_waits_without_using_expired_metadata(tmp_path):
    with Store(tmp_path) as store:
        run = new_run(store)
        store.save_job(
            run["id"],
            {
                "key": "uploads:missing",
                "channel_id": "missing-channel",
                "scope": "backfill",
                "since": run["since"],
                "done": False,
            },
        )
        client, budget, cache = (
            empty_client(),
            AutomaticBudget(lambda *args: None),
            AutomaticCache(store),
        )
        uploads_step(store, run, client, budget, cache, 90)
        uploads_step(store, run, client, budget, cache, 90)
        assert client.channels.return_value.list.call_count == 1
        client.playlistItems.assert_not_called()
