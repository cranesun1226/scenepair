"""댓글 분산, 쿼터 풀 가드, 갱신 상한을 실제 예약 장부로 검증한다."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from automation.collector import automatic_limits
from automation.collector.automatic_limits import AutomaticBudget
from automation.collector.automatic_worker import AutomaticCache
from automation.collector.research import APIError
from automation.collector.research_store import Store, utcnow
from automation.collector.youtube_requests import purpose

PACIFIC = ZoneInfo("America/Los_Angeles")
UTC = ZoneInfo("UTC")


def pacific(monkeypatch, *, day=20, hour=0):
    moment = datetime(2026, 10, day, hour, tzinfo=PACIFIC).astimezone(UTC)
    monkeypatch.setattr(automatic_limits, "utcnow", lambda: moment)
    # The budget and its cache must share a clock, including after the fixture date.
    monkeypatch.setattr("automation.collector.automatic_worker.utcnow", lambda: moment)
    monkeypatch.setattr("automation.collector.research_store.utcnow", lambda: moment)
    return moment


def budget_for(store):
    run = store.new_run(utcnow() - timedelta(days=1), utcnow(), store.directory / "exports")
    budget = AutomaticBudget(lambda *args: None)
    budget.bind_cache(AutomaticCache(store))
    return run, budget


def test_comment_calls_are_spread_over_the_pacific_day(tmp_path, monkeypatch):
    monkeypatch.setenv("RESEARCH_YOUTUBE_DAILY_COMMENT_CALLS", "240")
    with Store(tmp_path) as store:
        run, budget = budget_for(store)
        # 01:00 PT: even share 10 + burst 10 = 20 comment calls may be sent.
        pacific(monkeypatch, hour=1)
        with purpose(budget, "comments", run["id"]):
            for _ in range(20):
                budget.reserve("commentThreads", {})
            with pytest.raises(APIError, match="budget_exhausted"):
                budget.reserve("commentThreads", {})
            pause = budget.cache.get("youtube-budget-pause:comments")
            assert (
                pause["retry_at"]
                == datetime(2026, 10, 20, 2, tzinfo=PACIFIC).astimezone(UTC).isoformat()
            )
            # The next Pacific hour releases another even share instead of waiting for midnight.
            pacific(monkeypatch, hour=2)
            budget.reserve("commentThreads", {})


def test_pool_guard_stops_before_the_daily_unit_pool_is_spent(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(automatic_limits, "POOL_UNITS_DAILY", 250)
    with Store(tmp_path) as store:
        run, budget = budget_for(store)
        pacific(monkeypatch, hour=12)
        with purpose(budget, "paid_recent", run["id"]):
            for _ in range(250):
                budget.reserve("videos", {})
            with pytest.raises(APIError, match="budget_exhausted"):
                budget.reserve("videos", {})
        assert "쿼터 풀 가드" in capsys.readouterr().err
        reset = datetime(2026, 10, 21, tzinfo=PACIFIC).astimezone(UTC).isoformat()
        assert budget.cache.get("youtube-budget-pause:other")["retry_at"] == reset


def test_refresh_is_capped_at_500_or_a_quarter_of_the_other_budget(tmp_path):
    with Store(tmp_path) as store:
        _, budget = budget_for(store)
        assert budget.refresh_limit() == 500
        budget.limits["other"] = 1000
        assert budget.refresh_limit() == 250


def test_search_stays_outside_the_unit_pool(tmp_path, monkeypatch):
    monkeypatch.setattr(automatic_limits, "POOL_UNITS_DAILY", 1)
    with Store(tmp_path) as store:
        run, budget = budget_for(store)
        pacific(monkeypatch, hour=12)
        with purpose(budget, "paid_recent", run["id"]):
            budget.reserve("search", {})
            budget.reserve("search", {})
            budget.reserve("videos", {})
            with pytest.raises(APIError, match="budget_exhausted"):
                budget.reserve("videos", {})


def test_pool_guard_counts_calls_from_the_previous_release(tmp_path, monkeypatch):
    monkeypatch.setattr(automatic_limits, "POOL_UNITS_DAILY", 250)
    pacific(monkeypatch, hour=12)
    with Store(tmp_path) as store:
        run, budget = budget_for(store)
        store.connection.execute(
            "INSERT INTO youtube_daily_usage VALUES ('2026-10-20','other',249)"
        )
        store.connection.commit()
        with purpose(budget, "paid_recent", run["id"]):
            budget.reserve("videos", {})
            with pytest.raises(APIError, match="budget_exhausted"):
                budget.reserve("videos", {})


def test_maintenance_leaves_new_discovery_room_under_the_pool_guard(tmp_path, monkeypatch):
    monkeypatch.setattr(automatic_limits, "POOL_UNITS_DAILY", 125)
    pacific(monkeypatch, hour=12)
    with Store(tmp_path) as store:
        run, budget = budget_for(store)
        # 40 future searches reserve 120 detail/retry calls from the effective pool.
        store.connection.execute("INSERT INTO youtube_daily_usage VALUES ('2026-10-20','other',5)")
        store.connection.commit()
        for resource, route in [("commentThreads", "comments"), ("videos", "refresh")]:
            with purpose(budget, route, run["id"]):
                with pytest.raises(APIError, match="budget_exhausted"):
                    budget.reserve(resource, {})
        with purpose(budget, "paid_recent", run["id"]):
            budget.reserve("videos", {})


def test_increased_comments_resume_saved_jobs_without_resetting_calls(tmp_path, monkeypatch):
    now = pacific(monkeypatch, hour=12)
    monkeypatch.setenv("RESEARCH_YOUTUBE_DAILY_COMMENT_CALLS", "200")
    with Store(tmp_path) as store:
        run, budget = budget_for(store)
        reset = (now + timedelta(days=1)).isoformat()
        store.connection.execute(
            "INSERT INTO youtube_daily_usage VALUES ('2026-10-20','comments',200)"
        )
        store.connection.commit()
        budget.cache.set(
            "youtube-budget-pause:comments",
            {"reason": "budget_exhausted", "retry_at": reset},
            expires=now + timedelta(days=1),
        )
        store.save_job(
            run["id"],
            {
                "key": "analysis:preserved",
                "records": [],
                "done": False,
                "retry_at": reset,
                "retry_reason": "source_retry_pending",
                "cursor": "preserved",
            },
        )
        budget.cache.set(
            "comments:preserved",
            {"errors": ["budget_exhausted"], "next_at": reset, "sources": ["preserved"]},
        )
        monkeypatch.setenv("RESEARCH_YOUTUBE_DAILY_COMMENT_CALLS", "6000")
        budget.bind_cache(budget.cache)
        assert not budget.cache.get("youtube-budget-pause:comments")
        page = store.job(run["id"], "analysis:preserved")
        assert page["retry_at"] == now.isoformat()
        assert page["cursor"] == "preserved"
        assert budget.cache.get("comments:preserved") == {
            "errors": ["budget_exhausted"],
            "next_at": now.isoformat(),
            "sources": ["preserved"],
        }
        assert (
            store.connection.execute(
                "SELECT calls FROM youtube_daily_usage WHERE bucket='comments'"
            ).fetchone()[0]
            == 200
        )


@pytest.mark.parametrize("month,day,hours", [(3, 8, 23), (11, 1, 25)])
def test_comment_pacing_uses_the_actual_dst_day_length(tmp_path, monkeypatch, month, day, hours):
    local = datetime(2026, month, day, 12, tzinfo=PACIFIC)
    monkeypatch.setattr(automatic_limits, "utcnow", lambda: local.astimezone(UTC))
    monkeypatch.setenv("RESEARCH_YOUTUBE_DAILY_COMMENT_CALLS", str(hours * 240))
    with Store(tmp_path) as store:
        _, budget = budget_for(store)
        elapsed_hours = (local.timestamp() - local.replace(hour=0).timestamp()) / 3600
        allowed = int(elapsed_hours * 240) + hours * 10
        store.connection.execute(
            "INSERT INTO youtube_daily_usage VALUES (?,'comments',?)",
            (local.date().isoformat(), allowed - 1),
        )
        assert (
            budget.comment_pacing_retry(store.connection, local.date().isoformat(), local) is None
        )
        store.connection.execute("UPDATE youtube_daily_usage SET calls=calls+1")
        assert budget.comment_pacing_retry(store.connection, local.date().isoformat(), local) == (
            local.astimezone(UTC) + timedelta(hours=1)
        )
