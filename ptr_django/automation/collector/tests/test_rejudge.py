"""재판정 실행기: 원문 보존 기간 안의 영상만 판정하고, 결과 파일만 새로 쓴다."""

import json
import sqlite3

import pytest

from automation.collector import rejudge
from automation.collector.automatic_llm import LLMError

PRESENT = "AAAAAAAAAAA"
FAILING = "BBBBBBBBBBB"
MISSING = "CCCCCCCCCCC"


def make_db(path):
    connection = sqlite3.connect(path)
    connection.execute("create table videos (id text primary key, payload text, fetched_at text)")
    connection.execute(
        "create table automatic_cache (key text primary key, payload text, expires text)"
    )
    for video_id in (PRESENT, FAILING):
        record = {
            "video_id": video_id,
            "url": "https://www.youtube.com/watch?v=" + video_id,
            "available": True,
            "paid_promotion": True,
            "views": 20000,
            "fetched_at": "2026-10-18T00:00:00+00:00",
            "title": "새로운 하루",
            "description": "브랜드A 유료광고",
            "channel_name": "브랜드A리뷰",
            "channel_id": "ch",
            "published_on": "2026-10-17",
            "title_source_version": 1,
        }
        connection.execute(
            "insert into videos values (?,?,?)",
            (video_id, json.dumps(record), record["fetched_at"]),
        )
    connection.execute(
        "insert into automatic_cache values (?,?,?)",
        ("comments:" + PRESENT, json.dumps({"sources": []}), "2999-01-01T00:00:00+00:00"),
    )
    connection.commit()
    connection.close()


class FakeLLM:
    def __init__(self, key, reserve):
        self.reserve = reserve
        self.calls = []

    def advertisers(self, record):
        self.reserve(False)
        if record["video_id"] == FAILING:
            raise LLMError("llm_rate_limited")
        measurement = {
            "input_tokens": 1200,
            "cached_tokens": 0,
            "output_tokens": 40,
            "reasoning_tokens": 0,
        }
        self.calls.append(measurement)
        return {
            "advertisers": [
                {
                    "name": "브랜드A",
                    "product": "",
                    "kind": "SELF_PROMO",
                    "source_field": "description",
                    "excerpt": record["description"],
                    "link_indexes": [],
                    "aliases": [],
                    "keywords": [],
                    "links": [],
                    "promoted_names": ["브랜드A"],
                }
            ],
            "diagnostics": {"rejected_count": 0, "rejected_reasons": []},
        }


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "jobs.sqlite3"
    make_db(path)
    monkeypatch.setattr(rejudge, "ResearchLLM", FakeLLM)
    return str(path)


def test_run_judges_retained_videos_and_marks_missing_ones(db):
    payload = rejudge.run([PRESENT, FAILING, MISSING], db_path=db, api_key="key", workers=2)
    by_id = {result["video_id"]: result for result in payload["results"]}
    assert by_id[PRESENT]["status"] == "ok"
    assert by_id[PRESENT]["advertisers"][0]["kind"] == "SELF_PROMO"
    assert by_id[PRESENT]["record"]["supplemental_sources"] == []
    assert by_id[PRESENT]["usage"]["input_tokens"] == 1200
    assert by_id[FAILING]["status"] == "llm_error"
    assert by_id[FAILING]["reason"] == "llm_rate_limited"
    assert by_id[MISSING]["status"] == "no_record"


def test_run_stops_at_call_limit_without_external_calls(db):
    payload = rejudge.run([PRESENT, PRESENT], db_path=db, api_key="key", workers=1, max_calls=1)
    statuses = sorted(result["status"] for result in payload["results"])
    assert statuses == ["llm_error", "ok"]


def test_run_requires_api_key(db):
    with pytest.raises(SystemExit):
        rejudge.run([PRESENT], db_path=db, api_key="")


def test_main_writes_new_file_only(db, tmp_path, monkeypatch):
    ids = tmp_path / "ids.json"
    ids.write_text(json.dumps({"video_ids": [PRESENT]}), encoding="utf-8")
    output = tmp_path / "results.json"
    monkeypatch.setenv("RESEARCH_OPENAI_API_KEY", "key")
    rejudge.main(["--ids", str(ids), "--output", str(output), "--db", db, "--workers", "1"])
    written = json.loads(output.read_text(encoding="utf-8"))
    assert written["model"] and written["results"][0]["status"] == "ok"
    with pytest.raises(FileExistsError):
        rejudge.main(["--ids", str(ids), "--output", str(output), "--db", db, "--workers", "1"])
