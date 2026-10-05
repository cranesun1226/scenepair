"""YouTube·기업 외부 통신 없이 실제 내부 API를 사용하는 수집 스모크."""

import os
from datetime import timedelta
from types import SimpleNamespace

from automation.collector import config
from automation.collector.research_store import utcnow
from automation.collector.server_worker import Remote, capabilities, process

assert os.environ.get("SMOKE_PROJECT", "").startswith("porturun-smoke-")


class API:
    def __getattr__(self, resource):
        def listing(**params):
            if resource == "search":
                body = {
                    "items": [
                        {"id": {"videoId": key}}
                        for key in ("ABCDEFGHIJK", "LMNOPQRSTUV", "ZYXWVUTSRQP")
                    ]
                }
            elif resource == "channels" or params.get("part") == "brandPartner":
                body = {"items": []}
            elif resource == "videos":
                body = {
                    "items": [
                        {
                            "id": key,
                            "snippet": {
                                "channelId": "UC-smoke",
                                "channelTitle": "모의 크리에이터",
                                "title": "협찬 검증용 영상",
                                "description": "브랜드의 유료광고 포함"
                                if key == "ABCDEFGHIJK"
                                else "제품만 제공받음"
                                if key == "LMNOPQRSTUV"
                                else "#유료광고",
                                "publishedAt": (utcnow() - timedelta(minutes=1)).isoformat(),
                            },
                            "paidProductPlacementDetails": {
                                "hasPaidProductPlacement": key == "ABCDEFGHIJK"
                            },
                        }
                        for key in params["id"].split(",")
                    ]
                }
            else:
                raise AssertionError("예상하지 못한 모의 API")
            return SimpleNamespace(execute=lambda: body)

        return lambda: SimpleNamespace(list=listing)


remote = Remote(os.environ["RESEARCH_API_ORIGIN"], os.environ["RESEARCH_API_TOKEN"])
job = remote.post("claim", capabilities())
assert job and job["kind"] == "research"
process(remote, job, os.environ["RESEARCH_DATA_DIR"], config.load_settings(), lambda _: API())
assert remote.post("claim", capabilities()) is None
print("모의 외부 API 수집·내부 HTTP 배치 전송 통과")
