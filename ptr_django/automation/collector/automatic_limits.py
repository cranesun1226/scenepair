"""내부 총량 상한 없이 사용량을 기록하고 실제 YouTube 할당량 소진만 기억한다."""

from datetime import datetime, timedelta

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
