"""누락 복구와 정상 관계·이전 원장·비용 경계의 사용자 관찰 동작."""

import copy
from datetime import timedelta
from unittest.mock import Mock

import pytest

from automation.automatic_contract import video_language
from automation.collector.automatic_analysis import (
    analysis_fingerprint,
    evaluate,
    preserve_verified,
)
from automation.collector.automatic_discovery import discover, extend_window, save_scan
from automation.collector.automatic_limits import AutomaticBudget
from automation.collector.automatic_uploads import seed_channels, uploads_step
from automation.collector.automatic_usage import CallLedger
from automation.collector.automatic_worker import CACHE_VERSION, AutomaticCache, needs_comment_probe
from automation.collector.candidate_recovery import schedule_recovery
from automation.collector.recovery_replay import cases, replay
from automation.collector.relationship_sources import creator_comments
from automation.collector.research import APIError
from automation.collector.research_store import Store, utcnow
from automation.collector.server_worker import public_progress
from automation.collector.supply_funnel import record_intake, totals
from automation.collector.tests.test_automatic import model, raw, record
from automation.youtube_advertiser_contract import name_in_text, title_evidence


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"default_audio_language": "en"}, "uncertain"),
        ({"title": "English", "description": "유료광고 포함"}, "uncertain"),
        ({"title": "English", "description": "English", "default_audio_language": "en"}, "outside"),
        ({"default_audio_language": "ko"}, "confirmed"),
    ],
)
def test_language_conflicts_remain_distinct_from_confirmed(changes, expected):
    assert video_language({**record(), **changes}) == expected


def test_language_all_reaches_known_channel_uploads_and_exclusions_are_counted(tmp_path):
    video = {
        **record(),
        "title": "English",
        "description": "English",
        "default_audio_language": "en",
    }
    client = Mock()
    client.playlistItems().list().execute.return_value = {
        "items": [
            {
                "contentDetails": {
                    "videoId": video["video_id"],
                    "videoPublishedAt": utcnow().isoformat(),
                }
            }
        ]
    }
    with Store(tmp_path) as store:
        store.save_video(video)
        cache = AutomaticCache(store)
        run = store.new_run(utcnow(), utcnow(), tmp_path / "exports")
        run["collection_options"] = {"target_language": "all"}
        assert seed_channels(store, cache, run) == {video["channel_id"]}
        cache.set(
            "channel:" + video["channel_id"],
            {
                "playlist_id": "uploads",
                "fetched_at": video["fetched_at"],
                "last_success": video["fetched_at"],
            },
        )
        budget = AutomaticBudget(lambda *args: None)
        uploads_step(store, run, client, budget, cache, 7)
        assert store.job(run["id"], "analysis:" + video["video_id"]) is not None
        assert totals(store) == [
            {"stage": "uploads", "state": "acquired", "reason": "eligible", "videos": 1}
        ]
        record_intake(store, [video, video], "search", {}, budget.stats)
        assert next(row for row in totals(store) if row["stage"] == "search")["videos"] == 1
        assert (
            next(row for row in totals(store) if row["stage"] == "search")["reason"]
            == "outside_language"
        )


def test_new_generation_keeps_completed_history_and_pending_cursor(tmp_path, monkeypatch):
    now = utcnow()
    monkeypatch.setattr("automation.collector.automatic_discovery.utcnow", lambda: now)
    with Store(tmp_path) as store:
        cache = AutomaticCache(store)
        run = store.new_run(now - timedelta(days=7), now, tmp_path / "exports")
        extend_window(store, run, {"days": 7}, cache)
        old = next(p for p in store.jobs(run["id"], "scan:") if p["scope"] == "popular")
        old.update(done=True)
        save_scan(store, run, old, cache)
        pending = next(p for p in store.jobs(run["id"], "scan:") if p["scope"] == "recent")
        pending.update(token="keep", ids=["ABCDEFGHIJK"], next_token="next")
        save_scan(store, run, pending, cache)
        now += timedelta(hours=25)
        extend_window(store, run, {"days": 7}, cache)
        resumed = store.job(run["id"], old["key"])
        assert resumed["done"]
        assert len(store.jobs(run["id"], "scan:")) == 10
        assert store.job(run["id"], pending["key"])["ids"] == ["ABCDEFGHIJK"]
        assert store.job(run["id"], pending["key"])["token"] == "keep"


def test_same_generation_keeps_immutable_window_and_completion(tmp_path, monkeypatch):
    now = utcnow().replace(hour=1)
    monkeypatch.setattr("automation.collector.automatic_discovery.utcnow", lambda: now)
    with Store(tmp_path) as store:
        run = store.new_run(now, now, tmp_path / "exports")
        extend_window(store, run, {"days": 7})
        today = next(p for p in store.jobs(run["id"], "scan:") if p["scope"] == "recent")
        today["done"] = True
        save_scan(store, run, today)
        now += timedelta(hours=1)
        extend_window(store, run, {"days": 7})
        extended = store.job(run["id"], today["key"])
        assert extended["done"] and extended["until"] == today["until"]
        assert extended["since"] < today["until"]


def test_two_search_lanes_reuse_details_without_extending_source_age(tmp_path):
    video = {**record(), "published_at": utcnow().isoformat()}
    client = Mock()
    client.search().list().execute.return_value = {
        "items": [{"id": {"videoId": video["video_id"]}}]
    }
    with Store(tmp_path) as store:
        store.save_video(video)
        run = store.new_run(utcnow() - timedelta(days=7), utcnow(), tmp_path / "exports")
        for order in ("date", "viewCount"):
            store.save_job(
                run["id"],
                dict(
                    key="scan:paid-v1:" + order,
                    since=run["since"],
                    until=run["until"],
                    scope="recent" if order == "date" else "popular",
                    language="ko",
                    max_pages=3,
                    order=order,
                    done=False,
                ),
            )
        budget = AutomaticBudget(lambda *args: None)
        for _ in range(3):
            discover(store, run, client, budget, lambda *args: None, {"days": 7})
        client.videos.assert_not_called()
        assert store.video(video["video_id"])["fetched_at"] == video["fetched_at"]
        assert budget.stats["detail_cache_hits"] == 2
        assert len(list(store.jobs(run["id"], "analysis:"))) == 1


def test_recovery_keeps_success_calls_outbox_and_unknown_attempt_limits(tmp_path):
    good, _ = model([raw()])
    with Store(tmp_path) as store:
        cache, ledger = AutomaticCache(store), CallLedger(store)
        good.before_dispatch, good.observe = ledger.start, ledger.finish
        video = record()
        evaluate(video, {}, good, cache, store, {}, CACHE_VERSION)
        store.save_video(video)
        run = store.new_run(utcnow(), utcnow(), tmp_path / "exports")
        empty = {
            **video,
            "video_id": "EMPTYVIDEO1",
            "url": "https://www.youtube.com/watch?v=EMPTYVIDEO1",
        }
        store.save_video(empty)
        unknown = {**video, "video_id": "UNKNOWN0001"}
        store.save_video(unknown)
        unknown_key = analysis_fingerprint(unknown, CACHE_VERSION)
        for index in range(3):
            ledger.start({"call_id": str(index), "fingerprint": unknown_key, "purpose": "initial"})
        outbox = {**video, "video_id": "OUTBOX00001"}
        store.save_video(outbox)
        page = dict(
            key="analysis:outbox",
            done=False,
            records=[outbox],
            outbox={"key": "same", "result": {"record": outbox}},
        )
        store.save_job(run["id"], page)
        history = list(store.connection.execute("SELECT * FROM llm_calls"))
        options = dict(days=7, min_views=0, target_language="ko")
        schedule_recovery(store, run, cache, CACHE_VERSION, options, {})
        schedule_recovery(store, run, cache, CACHE_VERSION, options, {})
        assert store.job(run["id"], "analysis:recovery:EMPTYVIDEO1") is not None
        assert store.job(run["id"], "analysis:recovery:" + video["video_id"]) is None
        assert store.job(run["id"], "analysis:recovery:UNKNOWN0001") is None
        assert store.job(run["id"], page["key"]) == page
        assert list(store.connection.execute("SELECT * FROM llm_calls")) == history
        assert ledger.dispatches(unknown_key) == 3
    good.client.close()


def test_old_empty_result_gets_one_repair_on_same_fingerprint_and_keeps_ledger(tmp_path):
    video = record()
    llm, requests = model([raw()])
    with Store(tmp_path) as store:
        ledger, cache = CallLedger(store), AutomaticCache(store)
        key = analysis_fingerprint(video, CACHE_VERSION)
        ledger.start(dict(call_id="old", fingerprint=key, purpose="initial"))
        ledger.finish(dict(call_id="old", fingerprint=key, purpose="initial", status="COMPLETE"))
        ledger.save_state(
            key,
            dict(
                initial_completed=True,
                initial_result={"advertisers": [], "diagnostics": {}},
                repair_pending=False,
            ),
        )
        cache.set(
            "analysis-state:" + key,
            dict(
                initial_completed=True,
                initial_result={"advertisers": [], "diagnostics": {}},
                repair_pending=False,
            ),
        )
        old_call = store.connection.execute(
            "SELECT payload FROM llm_calls WHERE id='old'"
        ).fetchone()
        llm.before_dispatch, llm.observe = ledger.start, ledger.finish
        for _ in range(10):
            result, retry = evaluate(video, {}, llm, cache, store, {}, CACHE_VERSION)
            assert result["advertisers"][0]["name"] == "브랜드A" and retry is None
        assert len(requests) == 1 and ledger.dispatches(key) == 2
        assert (
            store.connection.execute("SELECT payload FROM llm_calls WHERE id='old'").fetchone()
            == old_call
        )
    llm.client.close()


def test_comment_page_failure_keeps_already_verified_creator_source():
    client = Mock()
    client.commentThreads().list().execute.side_effect = [
        {
            "items": [
                {
                    "snippet": {
                        "topLevelComment": {
                            "id": "creator",
                            "snippet": {
                                "authorChannelId": {"value": record()["channel_id"]},
                                "textDisplay": "브랜드A 유료광고",
                            },
                        }
                    }
                }
            ],
            "nextPageToken": "second",
        },
        APIError("network_error"),
    ]
    sources, errors = creator_comments(record(), client)
    assert sources[0]["text"] == "브랜드A 유료광고" and errors == ["network_error"]


def test_additional_sources_do_not_erase_valid_first_relationship():
    video = record()
    llm, _ = model([raw()])
    previous = llm.advertisers(video)
    current = preserve_verified(
        copy.deepcopy(video), video, previous, {"advertisers": [], "diagnostics": {}}
    )
    assert current["advertisers"] == previous["advertisers"]
    changed = {**video, "description": "광고가 삭제됐습니다."}
    assert not preserve_verified(video, changed, previous, {"advertisers": []})["advertisers"]
    llm.client.close()


@pytest.mark.parametrize(
    "title",
    [
        "브랜드A 브랜드B 비교 [유료광고]",
        "유료광고가 아닙니다",
        "브랜드A 리뷰",
        "유료광고 논란 뉴스",
    ],
)
def test_ambiguous_or_negative_title_does_not_become_source(title):
    assert not title_evidence({**record(), "title": title})


def test_hashtag_boundary_does_not_accept_longer_brand():
    assert name_in_text("브랜드A", "#브랜드A광고")
    assert not name_in_text("브랜드A", "#브랜드AB광고")
    assert not name_in_text("브랜드A", "다른브랜드A광고")


def test_description_success_defers_unsampled_comments_but_honors_explicit_pointer():
    analyzed = {"advertisers": [{"kind": "PAID"}], "diagnostics": {}}
    assert not needs_comment_probe(record(), analyzed)
    assert needs_comment_probe({**record(), "description": "고정 댓글 확인"}, analyzed)


def test_local_funnel_diagnostics_never_break_previous_server_integer_heartbeat():
    assert public_progress(
        {
            "supply_funnel": [{"videos": 1}],
            "search_eligible": 3,
            "detail_cache_hits": 2,
            "search_new_ids_date": 1,
            "recovery_scheduled": 1,
            "llm_calls": 4,
        }
    ) == {"llm_calls": 4}


@pytest.mark.parametrize("concurrency", [1, 8])
def test_frozen_replay_recovers_cases_without_false_positive_relations(
    tmp_path, monkeypatch, concurrency
):
    monkeypatch.setenv("RESEARCH_LLM_APPROVED", "true")
    monkeypatch.setenv("RESEARCH_ANALYSIS_CONCURRENCY", str(concurrency))
    rows = [replay(case, index, tmp_path / case["id"]) for index, case in enumerate(cases())]
    assert all(row["predicted"] == sorted(row["expected"]) for row in rows)
    assert next(row for row in rows if row["id"] == "empty_once")["llm_calls"] == 2
    assert next(row for row in rows if row["id"] == "normal")["comment_calls"] == 0


def test_comment_location_and_fetch_time_do_not_change_old_analysis_fingerprint(tmp_path):
    from automation.collector.tests.test_supply import comment

    video = record()
    video["supplemental_sources"] = [comment(video, "one", "브랜드A 추천")]
    old_key = analysis_fingerprint(video, CACHE_VERSION)
    llm, calls = model([raw()])
    with Store(tmp_path) as store:
        ledger, cache = CallLedger(store), AutomaticCache(store)
        llm.before_dispatch, llm.observe = ledger.start, ledger.finish
        expected, _ = evaluate(video, {}, llm, cache, store, {}, CACHE_VERSION)
        video["fetched_at"] = utcnow().isoformat()
        video["supplemental_sources"][0].update(text_offset=0, checked_at=video["fetched_at"])
        assert analysis_fingerprint(video, CACHE_VERSION) == old_key
        actual, _ = evaluate(video, {}, llm, cache, store, {}, CACHE_VERSION)
        assert actual == expected and len(calls) == 1 and ledger.dispatches(old_key) == 1
    llm.client.close()


@pytest.mark.parametrize("pending", [None, "page", "cache"])
def test_completed_analysis_only_retries_pending_comments_without_paying_again(
    tmp_path, monkeypatch, pending
):
    from automation.automatic_contract import fingerprint
    from automation.collector import automatic_worker
    from automation.collector.tests.test_automatic import queue

    monkeypatch.setenv("RESEARCH_LLM_APPROVED", "true")
    monkeypatch.setenv("RESEARCH_ANALYSIS_CONCURRENCY", "1")
    for name in (
        "extend_window",
        "schedule_refresh",
        "discover",
        "refresh_step",
    ):
        monkeypatch.setattr(automatic_worker, name, lambda *args: "")
    probe = Mock(return_value=([], []))
    monkeypatch.setattr(automatic_worker, "creator_comments", probe)
    video = record()
    video["video_id"] = next(
        f"CACHE{i:06d}" for i in range(100) if int(fingerprint(f"CACHE{i:06d}")[:8], 16) % 10 == 0
    )
    video["url"] = "https://www.youtube.com/watch?v=" + video["video_id"]
    video["description"] += " 댓글 확인"
    llm, calls = model([raw()])
    monkeypatch.setattr(automatic_worker, "ResearchLLM", lambda *args: llm)
    with Store(tmp_path) as store:
        ledger, cache = CallLedger(store), AutomaticCache(store)
        llm.before_dispatch, llm.observe = ledger.start, ledger.finish
        initial, _ = evaluate(video, {}, llm, cache, store, {}, CACHE_VERSION)
        run, job = queue(store, [video])
        if pending == "page":
            page = store.job(run["id"], "analysis:" + video["video_id"])
            page["retry_reason"] = "source_retry_pending"
            store.save_job(run["id"], page)
        elif pending == "cache":
            cache.set(
                "comments:" + video["video_id"],
                {
                    "sources": [],
                    "errors": ["network_error"],
                    "expanded": True,
                    "next_at": (utcnow() - timedelta(seconds=1)).isoformat(),
                },
            )
        remote = Mock()
        remote.post.return_value = {"completed": 1}
        assert automatic_worker.run_automatic(
            remote, job, store, Mock(), AutomaticBudget(lambda *args: None), lambda *args: None
        ) == ("COMPLETE", "")
        assert probe.call_count == (1 if pending else 0)
        assert len(calls) == ledger.totals()["llm_calls"] == 1
        sent = remote.post.call_args.args[1]["result"]
        assert sent["advertisers"] == initial["advertisers"]
        assert sent["diagnostics"]["comments"]["scope"] == ("expanded" if pending else "reused")
