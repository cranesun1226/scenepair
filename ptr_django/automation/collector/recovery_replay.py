"""독립 주석·고정 모델 응답을 같은 SHA별 코드에 재생하는 오프라인 비교.

실제 모델 정확도/과금 측정이 아니다. 제공자 응답은 정답과 별도 정의되어 있다.
PYTHONPATH=<checkout>/ptr_django python recovery_replay.py
"""

import json
import os
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import httpx

from automation.collector.automatic_limits import AutomaticBudget
from automation.collector.automatic_llm import ResearchLLM
from automation.collector.automatic_usage import CallLedger
from automation.collector.automatic_worker import CACHE_VERSION, RUN_VERSION, run_automatic
from automation.collector.research_store import Store, stamp, utcnow


def candidate(name="합성브랜드", kind="PAID"):
    return dict(
        name=name, product="", kind=kind, source_id=0, link_indexes=[], aliases=[], keywords=[]
    )


def cases():
    paid = "합성브랜드 유료광고를 포함합니다."
    return [
        dict(id="normal", description=paid, outputs=[[candidate()]], expected=["합성브랜드"]),
        dict(
            id="multi",
            description="합성A 유료광고입니다. 합성B 유료광고입니다.",
            outputs=[[candidate("합성A"), candidate("합성B")]],
            expected=["합성A", "합성B"],
        ),
        dict(
            id="hashtag",
            description="#합성브랜드광고",
            outputs=[[candidate()]],
            expected=["합성브랜드"],
        ),
        dict(
            id="title",
            title="합성브랜드 [유료광고]",
            outputs=[[candidate()]],
            expected=["합성브랜드"],
        ),
        dict(
            id="comment_page",
            comment=paid,
            second_page=True,
            outputs=[[candidate()]],
            expected=["합성브랜드"],
        ),
        dict(
            id="creator_reply",
            comment=paid,
            reply=True,
            outputs=[[candidate()]],
            expected=["합성브랜드"],
        ),
        dict(
            id="long_comment",
            comment="일상 " * 700 + paid,
            outputs=[[candidate()]],
            expected=["합성브랜드"],
        ),
        dict(
            id="empty_once", description=paid, outputs=[[], [candidate()]], expected=["합성브랜드"]
        ),
        dict(
            id="affiliate",
            description="합성브랜드 링크 판매 수수료를 받습니다.",
            outputs=[[candidate(kind="AFFILIATE")]],
            expected=[],
        ),
        dict(
            id="self",
            description="제가 판매하는 합성브랜드입니다.",
            outputs=[[candidate(kind="SELF_PROMO")]],
            expected=[],
        ),
        dict(
            id="comparison",
            description="합성브랜드 비교 기록입니다.",
            outputs=[[candidate(kind="UNKNOWN")]],
            expected=[],
        ),
        dict(id="ordinary", description="오늘의 일상 기록입니다.", outputs=[[]], expected=[]),
        dict(id="viewer_comment", comment=paid, viewer=True, outputs=[[candidate()]], expected=[]),
        dict(id="unpaid", description=paid, paid=False, outputs=[[candidate()]], expected=[]),
        dict(id="uncertain", description=paid, audio="en", outputs=[[candidate()]], expected=[]),
        dict(
            id="title_comparison",
            title="합성브랜드 다른브랜드 비교",
            outputs=[[candidate()]],
            expected=[],
        ),
    ]


def replay(case, index, directory):
    video_id = f"REPLAY{index:05d}"
    record = dict(
        video_id=video_id,
        url="https://www.youtube.com/watch?v=" + video_id,
        channel_id="creator-channel",
        channel_name="제작자",
        title=case.get("title", "한국어 일상"),
        description=case.get("description", ""),
        default_audio_language=case.get("audio", "ko"),
        available=True,
        paid_promotion=case.get("paid", True),
        views=20000,
        fetched_at=stamp(),
    )
    client, remote = Mock(), Mock()
    calls = []
    for name in ("search", "channels", "playlistItems", "videos", "commentThreads", "comments"):
        getattr(client, name).return_value.list.return_value.execute.return_value = {"items": []}
    comment = dict(
        id="comment",
        snippet=dict(
            textDisplay=case.get("comment", ""),
            authorChannelId={"value": "viewer" if case.get("viewer") else "creator-channel"},
        ),
    )
    if case.get("comment"):
        if case.get("second_page"):
            client.commentThreads().list().execute.side_effect = [
                {"items": [], "nextPageToken": "second"},
                {"items": [{"snippet": {"topLevelComment": comment}}]},
            ]
        elif case.get("reply"):
            top = dict(
                id="top",
                snippet=dict(textDisplay="시청자 질문", authorChannelId={"value": "viewer"}),
            )
            client.commentThreads().list().execute.return_value = {
                "items": [{"snippet": {"topLevelComment": top, "totalReplyCount": 1}}]
            }
            client.comments().list().execute.return_value = {"items": [comment]}
        else:
            client.commentThreads().list().execute.return_value = {
                "items": [{"snippet": {"topLevelComment": comment}}]
            }

    def handler(request):
        payload = json.loads(request.content)
        output = [
            dict(value) for value in case["outputs"][min(len(calls), len(case["outputs"]) - 1)]
        ]
        data = json.loads(payload["input"][1]["content"][0]["text"])
        # 고정된 이름/역할은 유지하고, 현재 제공된 근거 구간의 위치만 선택한다.
        for value in output:
            value["source_id"] = next(
                (s["id"] for s in data["documents"] if value["name"] in s["text"]), 0
            )
        calls.append(payload)
        return httpx.Response(
            200,
            json={
                "status": "completed",
                "model": "gpt-6-luna",
                "service_tier": "default",
                "usage": {
                    "input_tokens": 50,
                    "output_tokens": 20,
                    "input_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 0},
                },
                "output": [
                    {
                        "type": "message",
                        "content": [
                            {"type": "output_text", "text": json.dumps({"advertisers": output})}
                        ],
                    }
                ],
            },
        )

    latest = []

    def post(operation, body):
        nonlocal latest
        if operation == "automatic-results":
            latest = body["result"]["advertisers"]
            return {"completed": int(any(a["kind"] in {"PAID", "PROMOTION"} for a in latest))}
        return {"video_ids": [], "next_cursor": ""}

    remote.post.side_effect = post
    comments_before = client.commentThreads().list.call_count + client.comments().list.call_count
    llm = ResearchLLM(
        "synthetic", lambda _: None, httpx.Client(transport=httpx.MockTransport(handler))
    )
    with Store(directory) as store:
        run = store.new_run(utcnow(), utcnow(), store.directory / "exports")
        run.update(algorithm_version=CACHE_VERSION, automatic_version=RUN_VERSION)
        store.save_run(run)
        store.save_job(
            run["id"], dict(key="analysis:" + video_id, records=[record], index=0, done=False)
        )
        job = dict(
            id="synthetic",
            lease_token="synthetic",
            options=dict(days=7, min_views=0, title_source_version=1),
            checkpoint={"run_id": run["id"]},
        )
        patches = [
            patch("automation.collector.automatic_worker." + name, lambda *args: "")
            for name in (
                "extend_window",
                "schedule_refresh",
                "collect_known_uploads",
                "discover",
                "refresh_step",
            )
        ]
        patches.append(
            patch("automation.collector.automatic_worker.ResearchLLM", lambda *args: llm)
        )
        for context in patches:
            context.start()
        try:
            for _ in range(3):
                if llm.client.is_closed:
                    llm.client = httpx.Client(transport=httpx.MockTransport(handler))
                run_automatic(
                    remote,
                    job,
                    store,
                    client,
                    AutomaticBudget(lambda *args: None),
                    lambda *args: None,
                )
                pending = [
                    p
                    for p in store.jobs(run["id"])
                    if not p["done"] and p.get("retry_reason") == "invalid_advertiser"
                ]
                if not pending:
                    break
                for page in pending:
                    page.pop("retry_at", None)
                    store.save_job(run["id"], page)
            report = CallLedger(store).report({})
            predicted = sorted({a["name"] for a in latest if a["kind"] in {"PAID", "PROMOTION"}})
            return dict(
                id=case["id"],
                expected=case["expected"],
                predicted=predicted,
                llm_calls=len(calls),
                input_tokens=report.get("llm_input_tokens", 0),
                output_tokens=report.get("llm_output_tokens", 0),
                request_characters=sum(
                    sum(len(c["text"]) for item in p["input"] for c in item["content"])
                    for p in calls
                ),
                comment_calls=client.commentThreads().list.call_count
                + client.comments().list.call_count
                - comments_before,
                estimated_mock_usd=str(
                    sum(float(v["known_usd"]) for v in report["cost_by_purpose"].values())
                ),
            )
        finally:
            for context in reversed(patches):
                context.stop()
            llm.client.close()


def main():
    os.environ["RESEARCH_LLM_APPROVED"] = "true"
    os.environ["RESEARCH_ANALYSIS_CONCURRENCY"] = "1"
    rows = []
    with TemporaryDirectory() as directory:
        for index, case in enumerate(cases()):
            rows.append(replay(case, index, directory + "/" + case["id"]))
    expected = sum(len(row["expected"]) for row in rows)
    predicted = sum(len(row["predicted"]) for row in rows)
    matched = sum(len(set(row["expected"]) & set(row["predicted"])) for row in rows)
    print(
        json.dumps(
            dict(
                mode="offline_frozen_responses",
                cases=len(rows),
                expected=expected,
                matched=matched,
                predicted=predicted,
                recall=matched / expected,
                precision=matched / predicted if predicted else None,
                false_positive_relations=predicted - matched,
                llm_calls=sum(row["llm_calls"] for row in rows),
                comment_calls=sum(row["comment_calls"] for row in rows),
                input_tokens=sum(row["input_tokens"] for row in rows),
                output_tokens=sum(row["output_tokens"] for row in rows),
                request_characters=sum(row["request_characters"] for row in rows),
                rows=rows,
            ),
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
