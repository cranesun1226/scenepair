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
