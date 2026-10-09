"""내부 총량 상한 없이 사용량을 기록하고 실제 YouTube 할당량 소진만 기억한다."""

from datetime import timedelta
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

    def check(self):
        self.heartbeat(self.stats)

    def before(self, resource, parameters):
        self.check()
        bucket = "search" if resource == "search" else "other"
        pause = self.cache.get("youtube-pause:" + bucket) if self.cache else None
        if pause:
            raise APIError(pause["reason"])
        self.stats["api_calls"] += 1
        if resource == "search":
            self.stats["search_calls"] += 1
        if resource == "videos" and "snippet" in parameters.get("part", ""):
            self.ids.update(filter(None, parameters.get("id", "").split(",")))
            self.stats["videos"] = len(self.ids)

    def failed(self, resource, reason):
        if reason not in {"quotaExceeded", "dailyLimitExceeded"} or self.cache is None:
            return
        bucket = "search" if resource == "search" else "other"
        now = utcnow()
        reset = next_quota_reset(now)
        self.cache.set(
            "youtube-pause:" + bucket,
            {"reason": reason, "retry_at": reset.isoformat()},
            days=(reset - now).total_seconds() / 86400,
        )
