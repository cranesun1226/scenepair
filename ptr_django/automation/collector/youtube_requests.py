"""원문·API 키 없이 실제 YouTube 전송 시도와 목적을 보존한다."""

import hashlib
import json
import uuid
from contextlib import contextmanager

from automation.collector.research_store import stamp


@contextmanager
def purpose(budget, name, run_id=""):
    previous = getattr(budget, "request_purpose", "other")
    previous_run = getattr(budget, "request_run_id", "")
    budget.request_purpose, budget.request_run_id = name, run_id
    try:
        yield
    finally:
        budget.request_purpose, budget.request_run_id = previous, previous_run


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS youtube_requests (
            id TEXT PRIMARY KEY, started_at TEXT NOT NULL, finished_at TEXT,
            day TEXT NOT NULL, resource TEXT NOT NULL, purpose TEXT NOT NULL,
            run_id TEXT NOT NULL, fingerprint TEXT NOT NULL, id_count INTEGER NOT NULL,
            outcome TEXT NOT NULL, http_status INTEGER, reason TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS youtube_requests_time ON youtube_requests(started_at);
        CREATE INDEX IF NOT EXISTS youtube_requests_target ON youtube_requests(fingerprint,started_at);
    """)


def start(db, day, resource, route, run_id, parameters):
    # Only explicitly public request parameters participate. Never persist raw IDs,
    # page tokens, API credentials, search text or exception messages.
    allowed = {
        k: v
        for k, v in parameters.items()
        if k
        in {
            "part",
            "id",
            "videoId",
            "pageToken",
            "type",
            "order",
            "regionCode",
            "relevanceLanguage",
            "videoPaidProductPlacement",
            "publishedAfter",
            "publishedBefore",
            "maxResults",
            "channelId",
            "playlistId",
            "q",
        }
    }
    if isinstance(allowed.get("id"), str):
        allowed["id"] = ",".join(sorted(set(filter(None, allowed["id"].split(",")))))
    digest = hashlib.sha256(json.dumps([resource, allowed], sort_keys=True).encode()).hexdigest()
    request_id = str(uuid.uuid4())
    count = len(set(filter(None, str(parameters.get("id", "")).split(","))))
    db.execute(
        "INSERT INTO youtube_requests "
        "(id,started_at,day,resource,purpose,run_id,fingerprint,id_count,outcome) "
        "VALUES (?,?,?,?,?,?,?,?, 'STARTED')",
        (request_id, stamp(), day, resource, route, run_id, digest, count),
    )
    return request_id


def finish(db, request_id, error=None):
    if not request_id:
        return
    status = 200 if error is None else getattr(getattr(error, "resp", None), "status", None)
    reason = "" if error is None else "http_error" if status else "transport_error"
    if status:
        try:
            candidate = (
                json.loads(error.content).get("error", {}).get("errors", [{}])[0].get("reason")
            )
            if candidate in {
                "quotaExceeded",
                "dailyLimitExceeded",
                "forbidden",
                "commentsDisabled",
                "videoNotFound",
                "playlistNotFound",
                "authError",
                "keyInvalid",
                "rateLimitExceeded",
                "backendError",
                "invalidParameter",
            }:
                reason = candidate
        except (ValueError, AttributeError, IndexError, TypeError):
            pass
    db.execute(
        "UPDATE youtube_requests SET finished_at=?,outcome=?,http_status=?,reason=? WHERE id=?",
        (stamp(), "SUCCESS" if error is None else "ERROR", status, reason, request_id),
    )
    db.commit()
