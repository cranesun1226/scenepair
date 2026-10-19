"""재시작에도 유지되는 일일 수집 예산과 제공자 bucket별 대기."""

import math
import os
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from automation.collector import youtube_requests
from automation.collector.research import APIError
from automation.collector.research_store import utcnow

# 검색을 제외한 엔드포인트의 쿼터 풀(기본 10,000단위/일)에 대한 보수적 상한이다.
POOL_UNITS_DAILY = 7000
# 갱신은 기타 예산의 1/4과 이 값 중 작은 쪽까지만 쓴다.
REFRESH_DAILY_CALLS = 500
# 댓글 호출은 태평양 하루에 고르게 나누고, 시간당 몫의 1/24만큼 버스트 여유를 둔다.
COMMENT_BURST_DIVISOR = 24
COMMENT_RESOURCES = {"commentThreads", "comments"}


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
            "other": int(os.getenv("RESEARCH_YOUTUBE_DAILY_OTHER_CALLS", "10000")),
            "comments": int(os.getenv("RESEARCH_YOUTUBE_DAILY_COMMENT_CALLS", "6000")),
        }
        if any(value < 0 for value in self.limits.values()):
            raise ValueError("YouTube 일일 예산은 0 이상이어야 합니다.")
        cache.db.execute(
            "CREATE TABLE IF NOT EXISTS youtube_daily_usage ("
            "day TEXT NOT NULL,bucket TEXT NOT NULL,calls INTEGER NOT NULL,"
            "PRIMARY KEY(day,bucket))"
        )
        cache.db.commit()
        youtube_requests.initialize(cache.db)
        now = utcnow()
        self.reopen_increased_budgets(now)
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

    def refresh_limit(self):
        return min(REFRESH_DAILY_CALLS, self.limits["other"] // 4)

    def other_limit(self):
        # 지원하는 비검색 list 요청은 모두 1단위다. 기존 other 원장을 그대로
        # 사용해야 배포 전 호출과 이전 버전으로 rollback한 동안의 호출도 포함된다.
        return min(self.limits["other"], POOL_UNITS_DAILY)

    def reopen_increased_budgets(self, now):
        """설정 상향 후에는 이전 로컬 상한 때문에 자정까지 기다리지 않는다."""
        current = {**self.limits, "other": self.other_limit(), "refresh": self.refresh_limit()}
        previous = self.cache.get("youtube-budget-limits:v1") or {
            "search": 40,
            "other": 1000,
            "comments": 200,
            "refresh": 100,
        }
        local = now.astimezone(ZoneInfo("America/Los_Angeles"))
        day = local.date().isoformat()
        used = dict(
            self.cache.db.execute(
                "SELECT bucket,calls FROM youtube_daily_usage WHERE day=?", (day,)
            )
        )
        for bucket, limit in current.items():
            if limit <= previous.get(bucket, limit) or used.get(bucket, 0) >= limit:
                continue
            if bucket in {"comments", "refresh"} and used.get("other", 0) >= current["other"]:
                continue
            if bucket == "comments" and self.comment_pacing_retry(self.cache.db, day, local):
                continue
            key = "youtube-budget-pause:" + bucket
            pause = self.cache.get(key)
            if pause and pause.get("reason") == "budget_exhausted":
                self.cache.shorten_youtube_waits(
                    "search" if bucket == "search" else "other",
                    pause["retry_at"],
                    now.isoformat(),
                    reasons=("budget_exhausted",),
                )
                self.cache.set(key, {}, days=0)
        self.cache.set("youtube-budget-limits:v1", current)

    def comment_pacing_retry(self, db, day, local):
        """Return the next Pacific hour when comment calls are ahead of their even share, else None."""
        cap = self.limits["comments"]
        row = db.execute(
            "SELECT calls FROM youtube_daily_usage WHERE day=? AND bucket='comments'", (day,)
        ).fetchone()
        used = row[0] if row else 0
        midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
        reset = midnight + timedelta(days=1)
        elapsed = local.timestamp() - midnight.timestamp()
        duration = reset.timestamp() - midnight.timestamp()
        allowed = min(
            cap, math.ceil(cap * elapsed / duration) + max(10, cap // COMMENT_BURST_DIVISOR)
        )
        if used < allowed:
            return None
        return local.astimezone(ZoneInfo("UTC")).replace(
            minute=0, second=0, microsecond=0
        ) + timedelta(hours=1)

    def allowance(self, resource, route=None):
        """Maintenance cannot consume the remaining search/detail retry reserve."""
        if self.cache is None:
            return True
        local = utcnow().astimezone(ZoneInfo("America/Los_Angeles"))
        used = dict(
            self.cache.db.execute(
                "SELECT bucket,calls FROM youtube_daily_usage WHERE day=?",
                (local.date().isoformat(),),
            )
        )
        route = route or getattr(self, "request_purpose", "other")
        if resource != "search" and (
            route == "refresh" or resource in {"comments", "commentThreads"}
        ):
            pending = 0
            run_id = getattr(self, "request_run_id", "")
            if run_id:
                pending = self.cache.db.execute(
                    "SELECT count(*) FROM jobs WHERE run_id=? AND key>=? AND key<? "
                    "AND json_extract(payload,'$.done')=0 AND json_array_length(payload,'$.ids')>0",
                    (run_id, "scan:paid-v1:", "scan:paid-v1:\uffff"),
                ).fetchone()[0]
            reserved = min(
                self.other_limit(),
                3 * (max(0, self.limits["search"] - used.get("search", 0)) + pending),
            )
            if used.get("other", 0) >= self.other_limit() - reserved:
                return False
        if route == "refresh" and used.get("refresh", 0) >= self.refresh_limit():
            return False
        return True

    def reserve(self, resource, parameters=None):
        if self.cache is None:
            return
        local = utcnow().astimezone(ZoneInfo("America/Los_Angeles"))
        day = local.date().isoformat()
        reset = (local + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        reset = reset.astimezone(ZoneInfo("UTC"))
        buckets = ["search" if resource == "search" else "other"]
        if resource in COMMENT_RESOURCES:
            buckets.append("comments")
        route = getattr(self, "request_purpose", "other")
        if route == "refresh":
            buckets.append("refresh")
        limits = {**self.limits, "other": self.other_limit(), "refresh": self.refresh_limit()}
        db = self.cache.db
        blocked = None
        paced_until = None
        # 같은 저장소를 쓰는 모든 run/프로세스의 예약을 한 트랜잭션에서 차감한다.
        # API 전송 전에 예약을 디스크에 확정한다. 저장소는 worker 주 스레드가 소유한다.
        db.commit()
        db.execute("BEGIN IMMEDIATE")
        try:
            if not self.allowance(resource):
                blocked = "refresh" if route == "refresh" else "maintenance"
            if blocked is None and resource in COMMENT_RESOURCES:
                paced_until = self.comment_pacing_retry(db, day, local)
                if paced_until:
                    blocked = "comments"
            for bucket in buckets:
                if blocked:
                    break
                row = db.execute(
                    "SELECT calls FROM youtube_daily_usage WHERE day=? AND bucket=?", (day, bucket)
                ).fetchone()
                if (row[0] if row else 0) >= limits[bucket]:
                    blocked = bucket
                    break
            if blocked is None:
                for bucket in buckets:
                    db.execute(
                        "INSERT INTO youtube_daily_usage VALUES (?,?,1) "
                        "ON CONFLICT(day,bucket) DO UPDATE SET calls=calls+1",
                        (day, bucket),
                    )
                request_id = youtube_requests.start(
                    db,
                    day,
                    resource,
                    route
                    if route != "other"
                    else "comments"
                    if resource in {"comments", "commentThreads"}
                    else "other",
                    getattr(self, "request_run_id", ""),
                    parameters or {},
                )
            db.commit()
        except BaseException:
            db.rollback()
            raise
        if blocked:
            if (
                blocked == "other"
                and limits["other"] == POOL_UNITS_DAILY
                and not self.cache.get("youtube-pool-guard:" + day)
            ):
                self.cache.set(
                    "youtube-pool-guard:" + day, {"limit": POOL_UNITS_DAILY}, expires=reset
                )
                print(
                    "YouTube 쿼터 풀 가드 작동: 오늘 예약 단위가 "
                    f"{POOL_UNITS_DAILY}에 도달해 호출을 멈춥니다.",
                    file=sys.stderr,
                )
            # 풀 가드는 기타 예산과 같은 재개 시각을 쓰고, 댓글 분산은 다음 정시에 재개한다.
            retry = paced_until or reset
            key = blocked
            self.cache.set(
                "youtube-budget-pause:" + key,
                {"reason": "budget_exhausted", "retry_at": retry.isoformat()},
                expires=retry,
            )
            raise APIError("budget_exhausted", resource=resource)
        return request_id

    def finish_request(self, request_id, error=None):
        if self.cache:
            youtube_requests.finish(self.cache.db, request_id, error)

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
        request_id = self.reserve(resource, parameters)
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
        return request_id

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
