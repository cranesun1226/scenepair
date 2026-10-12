"""내부 총량 상한 없이 사용량을 기록하고 실제 YouTube 할당량 소진만 기억한다."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from automation.collector.research import APIError
from automation.collector.research_store import utcnow


def next_quota_reset(now):
    local = now.astimezone(ZoneInfo("America/Los_Angeles"))
    return (
        (local + timedelta(days=1))
        .replace(hour=0, minute=0, second=0, microsecond=0)
        .astimezone(now.tzinfo)
    )


class AutomaticBudget:
    def __init__(self, heartbeat):
        self.heartbeat = heartbeat
        self.stats = {"api_calls": 0, "search_calls": 0, "videos": 0}
        self.ids = set()
        self.cache = None

    def bind_cache(self, cache):
        self.cache = cache
        now = utcnow()
        deadline = min(next_quota_reset(now), now + timedelta(minutes=15))
        for bucket in ("search", "other"):
            key = "youtube-pause:" + bucket
            pause = cache.get(key)
            if (
                pause
                and pause.get("reason") == "quotaExceeded"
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
        if resource == "search" and self.cache:
            # 제공자 프로젝트의 일일 검색 한도. 프로세스/run 재시작으로 초기화하지 않는다.
            day = utcnow().astimezone(ZoneInfo("America/Los_Angeles")).date().isoformat()
            key = "youtube-search-usage:" + day
            used = self.cache.get(key) or 0
            if used >= 100:
                self.failed(resource, "dailyLimitExceeded")
                raise APIError("dailyLimitExceeded", resource=resource)
            self.cache.set(key, used + 1, days=2)
        self.stats["api_calls"] += 1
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
            failures = state.get("failures", 0) + 1
            state.update(failures=failures, diagnostics=diagnostics or {})
            if failures >= 3:
                delay = 30 if state.get("retry_at") else 5
                state["retry_at"] = (utcnow() + timedelta(minutes=delay)).isoformat()
            self.cache.set(key, state, days=1)
            return
        if reason not in {"quotaExceeded", "dailyLimitExceeded"}:
            return
        bucket = "search" if resource == "search" else "other"
        now = utcnow()
        reset = next_quota_reset(now)
        if reason == "quotaExceeded":
            # 응답이 일일 한도를 명시하지 않으면 회복 여부를 낮은 빈도로 재확인한다.
            reset = min(reset, now + timedelta(minutes=15))
        self.cache.set(
            "youtube-pause:" + bucket,
            {"reason": reason, "retry_at": reset.isoformat()},
            days=(reset - now).total_seconds() / 86400,
        )
