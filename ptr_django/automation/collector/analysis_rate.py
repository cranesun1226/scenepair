"""coordinator가 관측한 프로젝트 한도 안에서만 신규 요청을 허용한다."""

import json
import time
from collections import deque


class RateGate:
    def __init__(self, concurrency, clock=time.monotonic):
        self.clock = clock
        self.concurrency = concurrency
        self.limits = {}
        self.remaining = {}
        self.events = deque()

    def observe(self, measurement):
        now = self.clock()
        headers = measurement.get("rate_limits", {})
        for kind in ("requests", "tokens"):
            limit = headers.get("limit-" + kind)
            if limit:
                self.limits[kind] = limit
            remaining = headers.get("remaining-" + kind)
            reset = headers.get("reset-" + kind)
            if remaining is not None and reset is not None:
                previous = self.remaining.get(kind)
                if previous and now < previous[1]:
                    remaining = min(remaining, previous[0])
                self.remaining[kind] = (remaining, now + reset)

    def estimate(self, payload):
        # 예약은 실제 출력 평균이 아니라 최대 출력과 보수적인 입력 추정으로 한다.
        return json.loads(payload).get("max_output_tokens", 6500) + max(1, len(payload) // 3)

    def allowed(self, inflight, tokens):
        now = self.clock()
        while self.events and self.events[0][0] <= now - 60:
            self.events.popleft()
        if inflight >= self.concurrency:
            return False
        demand = {
            "requests": len(self.events) + 1,
            "tokens": sum(event[1] for event in self.events) + tokens,
        }
        for kind, value in demand.items():
            limit = self.limits.get(kind)
            if limit and kind == "tokens" and tokens > limit:
                # 로컬 토큰 추정만으로 영구 거절하지 않는다. 단독 요청으로 제공자가 판정한다.
                if inflight:
                    return False
                continue
            if limit and value > limit:
                return False
            remaining = self.remaining.get(kind)
            requested = 1 if kind == "requests" else tokens
            if remaining and now < remaining[1] and requested > remaining[0]:
                return False
        return True

    def dispatched(self, tokens):
        now = self.clock()
        self.events.append((now, tokens))
        for kind, requested in (("requests", 1), ("tokens", tokens)):
            remaining = self.remaining.get(kind)
            if remaining and now < remaining[1]:
                self.remaining[kind] = (max(0, remaining[0] - requested), remaining[1])
