"""승인된 영상 목록을 현재 판정 프롬프트로 다시 판정한다.

서버 DB에는 쓰지 않는다. 보존된 원문(videos)과 댓글 캐시로 분석 입력을 만들고, 결과를 JSON 파일로만 남긴다.
반영은 서버의 rejudge_youtube_advertisers --judgments가 검토 후 수행한다.

    python -m automation.collector.rejudge --ids ids.json --output results.json
"""

import argparse
import json
import os
import re
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from automation.automatic_contract import fingerprint
from automation.collector.automatic_analysis import valid_sources
from automation.collector.automatic_llm import LLMError, ResearchLLM
from automation.collector.automatic_usage import clean_measurement
from automation.youtube_advertiser_contract import MODEL, VERSION

DEFAULT_DB = "/state/automatic/jobs.sqlite3"
USAGE_FIELDS = ("input_tokens", "cached_tokens", "output_tokens", "reasoning_tokens")


def utcnow():
    return datetime.now(timezone.utc)


def private_file(path, flags):
    return os.open(path, flags, 0o600)


def load_record(connection, video_id):
    """원문 보존 기간 안의 영상만 재판정한다. 댓글 캐시가 만료됐으면 설명만으로 판정한다."""
    row = connection.execute("SELECT payload FROM videos WHERE id=?", (video_id,)).fetchone()
    if row is None:
        return None
    record = json.loads(row[0])
    if record.get("video_id") != video_id:
        return None
    try:
        if datetime.fromisoformat(record["fetched_at"]) <= utcnow() - timedelta(days=30):
            return None
    except (KeyError, TypeError, ValueError):
        return None
    cached = connection.execute(
        "SELECT payload FROM automatic_cache WHERE key=? AND expires>?",
        ("comments:" + video_id, utcnow().isoformat()),
    ).fetchone()
    comments = json.loads(cached[0]) if cached else {}
    record["supplemental_sources"] = valid_sources(record, list(comments.get("sources", [])))
    record["rejudge_comment_errors"] = (
        comments.get("errors", []) if cached else ["source_scan_pending"]
    )
    return record


def judge(llm, record):
    try:
        value = llm.advertisers(record)
    except LLMError as exc:
        return {"status": "llm_error", "reason": str(exc)}
    except Exception as exc:  # 한 영상의 예외가 전체 재판정을 멈추지 않게 한다.
        return {"status": "error", "reason": type(exc).__name__}
    diagnostics = dict(value["diagnostics"])
    if record.get("rejudge_comment_errors"):
        diagnostics["comments"] = {"scope": "deferred", "errors": record["rejudge_comment_errors"]}
    return {
        "status": "ok",
        "record": record,
        "advertisers": value["advertisers"],
        "diagnostics": diagnostics,
    }


def usage_of(llm):
    if not llm.calls:
        return {}
    last = clean_measurement(llm.calls[-1])
    return {field: last.get(field) for field in USAGE_FIELDS}


def run(video_ids, *, db_path, api_key, workers=4, max_calls=5000, on_result=None, on_call=None):
    if not api_key:
        raise SystemExit("RESEARCH_OPENAI_API_KEY가 없습니다.")
    limiter = threading.Lock()
    calls = 0
    stop_reason = None

    def reserve(search):
        nonlocal calls
        if search:
            raise LLMError("unsupported_llm_operation")
        with limiter:
            if stop_reason:
                raise LLMError(stop_reason)
            if calls >= max_calls:
                raise LLMError("llm_attempt_limit")
            calls += 1

    connection = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=60)
    try:
        records = {video_id: load_record(connection, video_id) for video_id in video_ids}
    finally:
        connection.close()
    local = threading.local()

    def work(video_id):
        nonlocal stop_reason
        record = records[video_id]
        if record is None:
            return {"video_id": video_id, "status": "no_record"}
        if not hasattr(local, "llm"):
            local.llm = ResearchLLM(api_key, reserve)
            if on_call:
                local.llm.before_dispatch = lambda value: on_call({**value, "status": "STARTED"})
                local.llm.observe = on_call
        # 같은 스레드의 이전 영상 usage를 실패한 다음 영상에 복사하지 않는다.
        local.llm.calls.clear()
        local.llm.context = {
            "fingerprint": fingerprint(["rejudge", video_id, record]),
            "purpose": "self_channel_rejudge",
        }
        outcome = judge(local.llm, record)
        if outcome.get("reason") in {
            "llm_rate_limited",
            "llm_quota_exceeded",
            "llm_auth_failed",
            "llm_model_unavailable",
        }:
            with limiter:
                stop_reason = outcome["reason"]
        outcome["video_id"] = video_id
        outcome["usage"] = usage_of(local.llm)
        return outcome

    def completed(video_id):
        outcome = work(video_id)
        if on_result:
            on_result(outcome)
        return outcome

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(completed, video_ids))
    return {
        "generated_at": utcnow().isoformat(),
        "model": MODEL,
        "version": VERSION,
        "results": results,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--ids", required=True, help="서버가 내보낸 영상 ID JSON 경로")
    parser.add_argument(
        "--output", required=True, help="결과를 새로 쓸 JSON 경로(기존 파일은 덮어쓰지 않음)"
    )
    parser.add_argument("--db", default=DEFAULT_DB)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--max-calls", type=int, default=5000)
    args = parser.parse_args(argv)
    if args.workers < 1 or args.max_calls < 1:
        parser.error("--workers·--max-calls는 양수여야 합니다.")
    if os.getenv("RESEARCH_LLM_APPROVED", "false").lower() != "true":
        parser.error("RESEARCH_LLM_APPROVED=true 설정이 필요합니다.")
    with open(args.ids, encoding="utf-8") as handle:
        source = json.load(handle)
    if (
        not isinstance(source, dict)
        or source.get("model") != MODEL
        or source.get("version") != VERSION
    ):
        parser.error("영상 목록의 모델·계약 버전이 현재 실행기와 다릅니다.")
    video_ids = source.get("video_ids")
    if not isinstance(video_ids, list) or any(
        not isinstance(video_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id)
        for video_id in video_ids
    ):
        parser.error("영상 ID 목록을 확인하세요.")
    video_ids = list(dict.fromkeys(video_ids))
    # 유료 호출 전에 출력 경로를 확보한다. 기존 파일·쓰기 불가 경로 때문에 호출이 유실되면 안 된다.
    with (
        open(args.output, "x", encoding="utf-8", opener=private_file) as handle,
        open(args.output + ".calls.jsonl", "x", encoding="utf-8", opener=private_file) as journal,
    ):
        write_lock = threading.Lock()
        first = True
        handle.write(
            json.dumps({"generated_at": utcnow().isoformat(), "model": MODEL, "version": VERSION})[
                :-1
            ]
            + ', "results": ['
        )
        handle.flush()

        def save_result(result):
            nonlocal first
            with write_lock:
                if not first:
                    handle.write(",")
                json.dump(result, handle, ensure_ascii=False)
                first = False
                handle.flush()
                os.fsync(handle.fileno())

        def save_call(measurement):
            with write_lock:
                journal.write(json.dumps(clean_measurement(measurement)) + "\n")
                journal.flush()
                os.fsync(journal.fileno())

        payload = run(
            video_ids,
            db_path=args.db,
            api_key=os.getenv("RESEARCH_OPENAI_API_KEY", ""),
            workers=args.workers,
            max_calls=args.max_calls,
            on_result=save_result,
            on_call=save_call,
        )
        handle.write("]}")
    counts = {}
    for result in payload["results"]:
        counts[result["status"]] = counts.get(result["status"], 0) + 1
    print(json.dumps(counts, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
