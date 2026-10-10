"""모의 YouTube·GPT와 실제 보호된 Django HTTP를 잇는 독립 수집기 스모크."""

import json
import os
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from automation.collector import automatic_worker, config
from automation.collector.research import video_record
from automation.collector.research_store import Store, utcnow
from automation.collector.server_worker import Remote, capabilities, process

assert os.environ.get("SMOKE_PROJECT", "").startswith("porturun-smoke-")

DESCRIPTION = "자동 스모크A의 상품A를 추천합니다. https://ictmarket.or.kr:8443/promotion?id=5&token=private 판매처C는 제품 판매처입니다."
CREATOR_COMMENT = "자동 스모크B 가입 혜택 https://ajd.kr/smoke?secret=private"
model_calls = []


class API:
    def __init__(self):
        self.search_calls = 0
        self.orders = set()
        self.channel_calls = 0
        self.playlist_calls = 0

    def __getattr__(self, resource):
        def listing(**params):
            if resource == "search":
                if self.search_calls == 0:
                    assert self.playlist_calls == 1 and not model_calls
                assert params["videoPaidProductPlacement"] == "true"
                self.search_calls += 1
                self.orders.add(params["order"])
                assert "q" not in params and "regionCode" not in params
                assert params["maxResults"] == 50
                body = {
                    "items": [
                        {"id": {"videoId": key}}
                        for key in ("ABCDEFGHIJK", "LMNOPQRSTUV", "ZYXWVUTSRQP")
                    ]
                    if self.search_calls == 1
                    else []
                }
            elif resource == "videos":
                body = {
                    "items": [
                        {
                            "id": key,
                            "snippet": {
                                "channelId": "UC-smoke",
                                "channelTitle": "모의 크리에이터",
                                "title": "한국어 홍보 검증 영상",
                                "description": DESCRIPTION,
                                "defaultAudioLanguage": "ko",
                                "publishedAt": (
                                    utcnow() - timedelta(minutes=1)
                                ).isoformat(),
                            },
                            "statistics": {"viewCount": "20000"},
                            "paidProductPlacementDetails": {
                                "hasPaidProductPlacement": key == "ABCDEFGHIJK"
                            },
                        }
                        for key in params["id"].split(",")
                        if key != "ZYXWVUTSRQP"
                    ]
                }
            elif resource == "channels":
                assert params["part"] == "contentDetails" and params["id"] == "UC-smoke"
                self.channel_calls += 1
                body = {
                    "items": [
                        {
                            "id": "UC-smoke",
                            "contentDetails": {
                                "relatedPlaylists": {
                                    "uploads": "official-smoke-uploads"
                                }
                            },
                        }
                    ]
                }
            elif resource == "playlistItems":
                assert (
                    params["playlistId"] == "official-smoke-uploads"
                    and params["maxResults"] == 50
                )
                self.playlist_calls += 1
                body = {
                    "items": [
                        {
                            "contentDetails": {
                                "videoId": key,
                                "videoPublishedAt": utcnow().isoformat(),
                            }
                        }
                        for key in ("ABCDEFGHIJK", "LMNOPQRSTUV", "ZYXWVUTSRQP")
                    ]
                }
            elif resource == "commentThreads":
                assert params["videoId"] == "ABCDEFGHIJK"
                body = {
                    "items": [
                        {
                            "snippet": {
                                "topLevelComment": {
                                    "id": "comment-" + author,
                                    "snippet": {
                                        "authorChannelId": {"value": author},
                                        "textDisplay": text,
                                    },
                                }
                            }
                        }
                        for author, text in (
                            ("UC-viewer", "뷰어만 언급한 브랜드D"),
                            ("UC-smoke", CREATOR_COMMENT),
                        )
                    ]
                }
            else:
                raise AssertionError("예상하지 못한 모의 YouTube 자원")
            return SimpleNamespace(execute=lambda: body)

        return lambda: SimpleNamespace(list=listing)


def model_response(request):
    body = json.loads(request.content)
    assert (
        body["model"] == "gpt-6-luna" and body["store"] is False and "tools" not in body
    )
    assert "token=private" not in json.dumps(body) and "뷰어만" not in json.dumps(
        body, ensure_ascii=False
    )
    assert body["input"][0]["role"] == "developer"
    assert body["input"][0]["content"][0]["prompt_cache_breakpoint"] == {
        "mode": "explicit"
    }
    assert body["prompt_cache_options"] == {"mode": "explicit", "ttl": "30m"}
    data = json.loads(body["input"][1]["content"][0]["text"])
    assert data["video_id"] == "ABCDEFGHIJK" and data["paid_promotion"] is True
    source_ids = {
        document["source_field"]: document["id"] for document in data["documents"]
    }
    indexes = {link["source_field"]: link["index"] for link in data["source_links"]}
    items = []
    for name, product, kind, field in (
        ("자동 스모크A", "상품A", "PROMOTION", "description"),
        ("자동 스모크B", "", "PROMOTION", "creator_comment:0"),
        ("판매처C", "", "RETAILER", "description"),
    ):
        items.append(
            {
                "name": name,
                "product": product,
                "kind": kind,
                "source_id": source_ids[field],
                "link_indexes": [] if kind == "RETAILER" else [indexes[field]],
                "aliases": [],
                "keywords": ["구매 혜택"],
            }
        )
    model_calls.append(data["video_id"])
    return httpx.Response(
        200,
        json={
            "status": "completed",
            "usage": {"input_tokens": 50, "output_tokens": 20},
            "output": [
                {
                    "type": "message",
                    "content": [
                        {
                            "type": "output_text",
                            "text": json.dumps(
                                {"advertisers": items}, ensure_ascii=False
                            ),
                        }
                    ],
                }
            ],
        },
    )


real_judge = automatic_worker.ResearchLLM


def mock_judge(key, reserve):
    assert key == "synthetic-smoke-key"
    return real_judge(
        key,
        reserve,
        httpx.Client(transport=httpx.MockTransport(model_response), trust_env=False),
    )


class ReceiptRemote(Remote):
    def post(self, operation, body):
        value = super().post(operation, body)
        if operation == "automatic-results":
            assert super().post(operation, body) == value
        return value


remote = ReceiptRemote(
    os.environ["RESEARCH_API_ORIGIN"], os.environ["RESEARCH_API_TOKEN"]
)
assert capabilities()["automatic_ready"]
# 아직 점유한 수동 작업은 외부 호출 없이 종료한다. 다음 claim부터 실제 자동 scheduler를 쓴다.
assert remote.post("claim", capabilities()) is None
job = remote.post("claim", capabilities())
assert job and job["kind"] == "automatic" and job["options"]["version"] == 2
api = API()
# 이미 알려진 채널의 원문을 외부 SQLite에만 준비한다. 첫 검색/모델
# 호출 전에 해당 채널의 uploads 확보가 끝났는지 실제 HTTP 흐름에서 확인한다.
with Store(os.path.join(os.environ["RESEARCH_DATA_DIR"], "automatic")) as store:
    item = api.videos().list(id="ABCDEFGHIJK").execute()["items"][0]
    store.save_video(video_record(item, {"source": "smoke-known-channel"}))
with patch.object(automatic_worker, "ResearchLLM", mock_judge):
    process(
        remote,
        job,
        os.environ["RESEARCH_DATA_DIR"],
        config.load_settings(),
        lambda _: api,
    )
assert model_calls == ["ABCDEFGHIJK"] and api.search_calls >= job["options"]["days"] * 3
assert api.orders == {"date", "relevance", "viewCount"}
assert api.channel_calls == 1 and api.playlist_calls == 1
assert remote.post("claim", capabilities()) is None
print("모의 GPT1회·YouTube 원문·실제 내부 HTTP·동일 영수증 재전송·자동 작업 완료 통과")
