"""재판정 실행기: 원문 보존 기간 안의 영상만 판정하고, 결과 파일만 새로 쓴다."""

import json
import sqlite3
from datetime import timedelta
from unittest.mock import patch

import httpx
import pytest

from automation.collector import rejudge
from automation.collector.automatic_llm import LLMError, ResearchLLM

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
            "fetched_at": rejudge.utcnow().isoformat(),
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
        self.calls.append(
            {
                "usage": {
                    "input_tokens": measurement["input_tokens"],
                    "output_tokens": measurement["output_tokens"],
                    "input_tokens_details": {"cached_tokens": 0},
                    "output_tokens_details": {"reasoning_tokens": 0},
                }
            }
        )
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
    payload = rejudge.run([PRESENT, FAILING, MISSING], db_path=db, api_key="key", workers=1)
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
    ids.write_text(
        json.dumps({"model": rejudge.MODEL, "version": rejudge.VERSION, "video_ids": [PRESENT]}),
        encoding="utf-8",
    )
    output = tmp_path / "results.json"
    monkeypatch.setenv("RESEARCH_OPENAI_API_KEY", "key")
    monkeypatch.setenv("RESEARCH_LLM_APPROVED", "true")
    rejudge.main(["--ids", str(ids), "--output", str(output), "--db", db, "--workers", "1"])
    written = json.loads(output.read_text(encoding="utf-8"))
    assert written["model"] and written["results"][0]["status"] == "ok"
    assert output.stat().st_mode & 0o777 == 0o600
    with patch.object(rejudge, "run") as run, pytest.raises(FileExistsError):
        rejudge.main(["--ids", str(ids), "--output", str(output), "--db", db, "--workers", "1"])
    run.assert_not_called()


def test_failed_next_video_does_not_inherit_previous_usage(db):
    payload = rejudge.run([PRESENT, FAILING], db_path=db, api_key="key", workers=1)
    assert payload["results"][0]["usage"]["input_tokens"] == 1200
    assert payload["results"][1]["usage"] == {}


def test_load_record_rejects_expired_text(db):
    with sqlite3.connect(db) as connection:
        record = json.loads(
            connection.execute("select payload from videos where id=?", (PRESENT,)).fetchone()[0]
        )
        record["fetched_at"] = (rejudge.utcnow() - timedelta(days=31)).isoformat()
        connection.execute("update videos set payload=? where id=?", (json.dumps(record), PRESENT))
        assert rejudge.load_record(connection, PRESENT) is None


def test_missing_comment_cache_marks_analysis_partial(db):
    with sqlite3.connect(db) as connection:
        connection.execute("delete from automatic_cache")
    payload = rejudge.run([PRESENT], db_path=db, api_key="key", workers=1)
    assert payload["results"][0]["diagnostics"]["comments"] == {
        "scope": "deferred",
        "errors": ["source_scan_pending"],
    }


def test_provider_limit_stops_later_dispatches(db, monkeypatch):
    dispatched = []

    def factory(key, reserve):
        def track(search):
            reserve(search)
            dispatched.append(True)

        return FakeLLM(key, track)

    monkeypatch.setattr(rejudge, "ResearchLLM", factory)
    payload = rejudge.run([FAILING, PRESENT], db_path=db, api_key="key", workers=1)
    assert len(dispatched) == 1
    assert [r["reason"] for r in payload["results"]] == ["llm_rate_limited"] * 2


def test_main_journals_before_http_and_preserves_unknown_usage(db, tmp_path, monkeypatch):
    ids = tmp_path / "ids.json"
    ids.write_text(
        json.dumps({"model": rejudge.MODEL, "version": rejudge.VERSION, "video_ids": [PRESENT]})
    )
    output = tmp_path / "results.json"
    journal = tmp_path / "results.json.calls.jsonl"

    def handler(request):
        entries = [json.loads(line) for line in journal.read_text().splitlines()]
        assert entries[-1]["status"] == "STARTED"
        return httpx.Response(429, json={"error": {"code": "rate_limit_exceeded"}})

    monkeypatch.setattr(
        rejudge,
        "ResearchLLM",
        lambda key, reserve: ResearchLLM(
            key, reserve, client=httpx.Client(transport=httpx.MockTransport(handler))
        ),
    )
    monkeypatch.setenv("RESEARCH_OPENAI_API_KEY", "synthetic-secret")
    monkeypatch.setenv("RESEARCH_LLM_APPROVED", "true")
    rejudge.main(["--ids", str(ids), "--output", str(output), "--db", db, "--workers", "1"])
    entries = [json.loads(line) for line in journal.read_text().splitlines()]
    assert [entry["status"] for entry in entries] == ["STARTED", "FAILED"]
    assert entries[0]["call_id"] == entries[1]["call_id"]
    assert "synthetic-secret" not in journal.read_text()
    assert json.loads(output.read_text())["results"][0]["usage"]["input_tokens"] is None
