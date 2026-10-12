"""보존된 원문 중 이번 규칙의 영향을 받는 후보만 별도 작업으로 복구한다."""

import json
import re
from datetime import datetime, timedelta

from automation.automatic_contract import video_language
from automation.collector.automatic_analysis import analysis_fingerprint, relation_retention_days
from automation.collector.automatic_usage import MAX_DISPATCHES, CallLedger
from automation.collector.research_store import utcnow
from automation.youtube_advertiser_contract import PAID_DISCLOSURE, title_evidence


def recovery_reason(record, state, options):
    if not record.get("available") or record.get("paid_promotion") is not True:
        return ""
    if record.get("views", 0) < options.get("min_views", 0):
        return ""
    if options.get("target_language", "ko") == "ko" and video_language(record) != "confirmed":
        return "language_uncertain" if video_language(record) == "uncertain" else ""
    existing = state.get("repair_result") or state.get("initial_result")
    if state.get("terminal_reason") or state.get("batch_pending"):
        return ""
    if not existing or not existing.get("advertisers"):
        if title_evidence(record):
            return "title_evidence"
        if PAID_DISCLOSURE.search(record.get("description", "")):
            return "unidentified"
        if (
            existing is not None
            and (state.get("initial_completed") or state.get("repair_completed"))
            and not re.search(r"댓글|comment", record.get("description", ""), re.I)
        ):
            return ""
        # 댓글 확장으로 회복할 기회를 주되 성공한 원문에는 추가 호출하지 않는다.
        return "comments_unexplored" if not record.get("supplemental_sources") else ""
    if hashtag_rejection(record, existing):
        return "hashtag_grounding"
    return ""


def hashtag_rejection(record, existing):
    reasons = existing.get("diagnostics", {}).get("rejected_reasons", [])
    text = (
        record.get("description", "")
        + "\n"
        + "\n".join(s.get("text", "") for s in record.get("supplemental_sources", []))
    )
    return "ungrounded_advertiser" in reasons and bool(re.search(r"#\w+(?:광고|협찬)", text))


def schedule_recovery(store, run, cache, version, options, stats, progress=lambda: None):
    ledger = CallLedger(store)
    active_ids = set()
    for (payload,) in store.connection.execute(
        "SELECT j.payload FROM jobs j JOIN job_queue q ON j.run_id=q.run_id AND j.key=q.key WHERE q.done=0"
    ):
        pending = json.loads(payload)
        active_ids.update(
            r.get("video_id") for r in pending.get("records", [])[pending.get("index", 0) :]
        )
        active_ids.add(
            pending.get("outbox", {}).get("result", {}).get("record", {}).get("video_id")
        )
        active_ids.add(pending.get("pending_record", {}).get("video_id"))
        active_ids.update(pending.get("ids", []))
    for (payload,) in store.connection.execute("SELECT payload FROM videos"):
        progress()
        record = json.loads(payload)
        if (
            record["video_id"] in active_ids
            or not record.get("available")
            or record.get("paid_promotion") is not True
        ):
            continue
        record["title_source_version"] = options.get("title_source_version", 0)
        published = record.get("published_at")
        if published and datetime.fromisoformat(
            published.replace("Z", "+00:00")
        ) < utcnow() - timedelta(days=options["days"]):
            continue
        key = analysis_fingerprint(record, version)
        state = {**(cache.get("analysis-state:" + key) or {}), **ledger.state(key)}
        legacy = cache.get("advertisers:" + key)
        if not state and legacy is not None:
            state["initial_result"] = legacy
        reason = recovery_reason(record, state, options)
        if not reason or ledger.dispatches(key) >= MAX_DISPATCHES:
            continue
        marker = "candidate-recovery:v1:" + key + ":" + options.get("target_language", "ko")
        if cache.get(marker):
            continue
        # 확정되지 않은 전송·분석·Batch 작업은 원래 작업에서 이어 간다.
        job_key = "analysis:recovery:" + record["video_id"]
        page = {
            "key": job_key,
            "records": [record],
            "index": 0,
            "done": False,
            "recovery_reason": reason,
        }
        if not relation_retention_days(record):
            page = {
                "key": "refresh:recovery:" + record["video_id"],
                "ids": [record["video_id"]],
                "done": False,
            }
        store.save_job(run["id"], page)
        active_ids.add(record["video_id"])
        cache.set(marker, {"reason": reason, "run_id": run["id"]}, days=30)
        stats["recovery_scheduled"] = stats.get("recovery_scheduled", 0) + 1
