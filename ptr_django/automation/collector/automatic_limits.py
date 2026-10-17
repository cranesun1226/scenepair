"""재시작에도 유지되는 일일 수집 예산과 제공자 bucket별 대기."""

import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from automation.collector.research import APIError
from automation.collector.research_store import utcnow


class AutomaticBudget:
    def __init__(self, heartbeat):
        self.heartbeat = heartbeat
        self.stats = {"api_calls": 0, "search_calls": 0, "videos": 0}
        self.ids = set()
        self.cache = None

    def bind_cache(self, cache):
        self.cache = cache
        self.limits = {
            "search": int(os.getenv("RESEARCH_YOUTUBE_DAILY_SEARCH_CALLS", "40")),
            "other": int(os.getenv("RESEARCH_YOUTUBE_DAILY_OTHER_CALLS", "1000")),
            "comments": int(os.getenv("RESEARCH_YOUTUBE_DAILY_COMMENT_CALLS", "200")),
        }
        if any(value < 0 for value in self.limits.values()):
            raise ValueError("YouTube 일일 예산은 0 이상이어야 합니다.")
        cache.db.execute(
            "CREATE TABLE IF NOT EXISTS youtube_daily_usage ("
            "day TEXT NOT NULL,bucket TEXT NOT NULL,calls INTEGER NOT NULL,"
            "PRIMARY KEY(day,bucket))"
        )
        cache.db.commit()
        now = utcnow()
        deadline = now + timedelta(minutes=15)
        for bucket in ("search", "other"):
            key = "youtube-pause:" + bucket
            pause = cache.get(key)
            if (
                pause
                and pause.get("reason") in {"quotaExceeded", "dailyLimitExceeded"}
                and datetime.fromisoformat(pause["retry_at"]) > deadline
            ):
                cache.shorten_youtube_waits(bucket, pause["retry_at"], deadline.isoformat())
                cache.set(
                    key,
                    {**pause, "retry_at": deadline.isoformat()},
                    days=(deadline - now).total_seconds() / 86400,
                )

    def check(self):
        self.heartbeat(self.stats)

    def reserve(self, resource):
        if self.cache is None:
            return
        local = utcnow().astimezone(ZoneInfo("America/Los_Angeles"))
        day = local.date().isoformat()
        reset = (local + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        reset = reset.astimezone(ZoneInfo("UTC"))
        buckets = ["search" if resource == "search" else "other"]
        if resource in {"commentThreads", "comments"}:
            buckets.append("comments")
        db = self.cache.db
        blocked = None
        # 같은 저장소를 쓰는 모든 run/프로세스의 예약을 한 트랜잭션에서 차감한다.
        # API 전송 전에 예약을 디스크에 확정한다. 저장소는 worker 주 스레드가 소유한다.
        db.commit()
        db.execute("BEGIN IMMEDIATE")
        try:
            for bucket in buckets:
                row = db.execute(
                    "SELECT calls FROM youtube_daily_usage WHERE day=? AND bucket=?", (day, bucket)
                ).fetchone()
                if (row[0] if row else 0) >= self.limits[bucket]:
                    blocked = bucket
                    break
            if blocked is None:
                for bucket in buckets:
                    db.execute(
                        "INSERT INTO youtube_daily_usage VALUES (?,?,1) "
                        "ON CONFLICT(day,bucket) DO UPDATE SET calls=calls+1",
                        (day, bucket),
                    )
            db.commit()
        except BaseException:
            db.rollback()
            raise
        if blocked:
            self.cache.set(
                "youtube-budget-pause:" + blocked,
                {"reason": "budget_exhausted", "retry_at": reset.isoformat()},
                expires=reset,
            )
            raise APIError("budget_exhausted", resource=resource)

    def before(self, resource, parameters):
        self.check()
        bucket = "search" if resource == "search" else "other"
        pause = self.cache.get("youtube-pause:" + bucket) if self.cache else None
        if pause:
            raise APIError(pause["reason"])
        circuit = self.cache.get("youtube-circuit:" + resource) if self.cache else None
        if (
            circuit
            and circuit.get("retry_at")
            and datetime.fromisoformat(circuit["retry_at"]) > utcnow()
        ):
            raise APIError("circuit_open", resource=resource)
        self.reserve(resource)
        self.stats["api_calls"] += 1
        if resource != "search":
            metric = (
                "youtube_comment_calls"
                if resource in {"commentThreads", "comments"}
                else "youtube_acquisition_calls"
            )
            self.stats[metric] = self.stats.get(metric, 0) + 1
        if resource == "search":
            self.stats["search_calls"] += 1
        if resource == "videos" and "snippet" in parameters.get("part", ""):
            self.ids.update(filter(None, parameters.get("id", "").split(",")))
            self.stats["videos"] = len(self.ids)

    def succeeded(self, resource):
        if self.cache:
            self.cache.set("youtube-circuit:" + resource, {}, days=0)

    def failed(self, resource, reason, diagnostics=None):
        if self.cache is None:
            return
        if reason in {"network_error", "temporary_api_error"}:
            key = "youtube-circuit:" + resource
            state = self.cache.get(key) or {}
            state.update(
                retry_at=(utcnow() + timedelta(minutes=15)).isoformat(),
                diagnostics=diagnostics or {},
            )
            self.cache.set(key, state, days=15 / 1440)
            return
        if reason not in {"quotaExceeded", "dailyLimitExceeded"}:
            return
        bucket = "search" if resource == "search" else "other"
        now = utcnow()
        reset = now + timedelta(minutes=15)
        self.cache.set(
            "youtube-pause:" + bucket,
            {
                "reason": reason,
                "retry_at": reset.isoformat(),
                "origin": "provider",
                "resource": resource,
            },
            days=(reset - now).total_seconds() / 86400,
        )
