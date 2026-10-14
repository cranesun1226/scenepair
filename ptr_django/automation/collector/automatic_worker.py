"""YouTube 원문 판정과 영속 재개. 외부 기업 조사나 서비스 DB에 접근하지 않는다."""

import copy
import json
import os
import re
import time
import uuid
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timedelta

from automation.automatic_contract import MODEL, fingerprint, korean_video, video_language
from automation.collector.analysis_rate import RateGate
from automation.collector.automatic_analysis import (
    TRANSIENT_SOURCES,
    analysis_fingerprint,
    cached_comments,
    canonical_sources,
    completed_result,
    description_basis,
    description_evidence,
    evaluate_steps,
    preserve_verified,
    relation_retention_days,
    valid_sources,
)
from automation.collector.automatic_backlog import inherit_analysis
from automation.collector.automatic_batch import BatchQueue
from automation.collector.automatic_discovery import discover, extend_window, resumable_reason
from automation.collector.automatic_intake import collect_known_uploads
from automation.collector.automatic_llm import CallOutcome, LLMError, ResearchLLM
from automation.collector.automatic_refresh import refresh_step, schedule_refresh
from automation.collector.automatic_uploads import uploads_step
from automation.collector.automatic_usage import TOKEN_FIELDS, CallLedger, clean_measurement
from automation.collector.candidate_recovery import schedule_recovery
from automation.collector.channel_discovery import search_channels
from automation.collector.channel_intake import collect_candidates
from automation.collector.config import analysis_concurrency, uploads_steps
from automation.collector.publication_priority import PublicationPriority
from automation.collector.relationship_sources import creator_comments
from automation.collector.research import APIError
from automation.collector.research_store import stamp, utcnow
from automation.collector.source_scheduler import SourceScheduler
from automation.collector.supply_funnel import observe as observe_supply
from automation.collector.supply_funnel import totals as funnel_totals
from automation.youtube_advertiser_contract import VERSION

RUN_VERSION = 4
CACHE_VERSION = 19


def needs_comment_probe(record, analyzed):
    return (
        not any(item["kind"] in {"PAID", "PROMOTION"} for item in analyzed["advertisers"])
        or bool(analyzed.get("diagnostics", {}).get("rejected_count"))
        or bool(re.search(r"댓글|comment", record.get("description", ""), re.I))
        or int(fingerprint(record["video_id"])[:8], 16) % 10 == 0
        or bool(record.get("supplemental_sources"))
    )


class AutomaticCache:
    def __init__(self, store):
        self.store = store
        self.db = store.connection
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS automatic_cache (key TEXT PRIMARY KEY, payload TEXT NOT NULL, expires TEXT NOT NULL)"
        )
        self.db.execute("DELETE FROM automatic_cache WHERE expires<=?", (stamp(),))
        self.db.commit()

    def get(self, key):
        row = self.db.execute(
            "SELECT payload FROM automatic_cache WHERE key=? AND expires>?", (key, stamp())
        ).fetchone()
        return json.loads(row[0]) if row else None

    def set(self, key, value, days=30, expires=None):
        self.db.execute(
            "INSERT OR REPLACE INTO automatic_cache VALUES (?,?,?)",
            (
                key,
                json.dumps(value, ensure_ascii=False),
                (expires or (utcnow() + timedelta(days=days))).isoformat(),
            ),
        )
        self.db.commit()

    def shorten_youtube_waits(self, bucket, previous, deadline):
        rows = self.db.execute(
            "SELECT j.run_id,j.key,j.payload FROM job_queue q JOIN jobs j "
            "ON j.run_id=q.run_id AND j.key=q.key "
            "WHERE q.done=0 AND q.retrying=1 AND (q.ready_at=? OR q.ready_at='') "
            "AND json_extract(j.payload,'$.retry_at')=?",
            (previous, previous),
        ).fetchall()
        selected = []
        for run_id, key, payload in rows:
            page = json.loads(payload)
            is_other = not key.startswith(("scan:", "channel-search:")) or "ids" in page
            affected = (
                page.get("retry_reason") == "source_retry_pending"
                and bucket == "other"
                or page.get("retry_reason") in {"quotaExceeded", "dailyLimitExceeded"}
                and is_other == (bucket == "other")
            )
            if affected:
                selected.append((deadline, run_id, key))
        self.db.executemany(
            "UPDATE jobs SET payload=json_set(payload,'$.retry_at',?) WHERE run_id=? AND key=?",
            selected,
        )
        self.db.executemany(
            "UPDATE job_queue SET ready_at=? WHERE run_id=? AND key=? AND ready_at!=''",
            selected,
        )
        self.db.execute(
            "UPDATE automatic_cache SET payload=json_set(payload,'$.retry_at',?) "
            "WHERE key>=? AND key<? AND json_extract(payload,'$.retry_at')=? "
            "AND json_extract(payload,'$.retry_reason') IN ('quotaExceeded','dailyLimitExceeded') "
            "AND (json_type(payload,'$.ids') IS NOT NULL)=?",
            (deadline, "discovery:scan:", "discovery:scan:\uffff", previous, bucket == "other"),
        )
        if bucket == "other":
            self.db.execute(
                "UPDATE automatic_cache SET payload=json_set(payload,'$.next_at',?) "
                "WHERE key>=? AND key<? AND json_extract(payload,'$.next_at')>? "
                "AND EXISTS (SELECT 1 FROM json_each(automatic_cache.payload,'$.errors') "
                "WHERE value IN ('quotaExceeded','dailyLimitExceeded'))",
                (deadline, "comments:", "comments:\uffff", deadline),
            )
        self.db.commit()


def _upgrade_queue(store, run):
    """이전 결과의 영수증 지문을 남기고 살아 있는 원문을 새 계약으로 재판정한다."""
    if run.get("algorithm_version") == CACHE_VERSION:
        return
    for page in store.jobs(run["id"]):
        if page["key"].startswith("scan:") or not (
            "records" in page or page.get("outbox") or page.get("pending_record")
        ):
            continue
        old = page.pop("outbox", None)
        page.pop("outbox_algorithm", None)
        if old:
            page.setdefault("superseded_receipts", []).append(
                {"key": old["key"], "digest": fingerprint(old["result"]), "superseded_at": stamp()}
            )
        # 전송 대기 결과만 남은 영상도 회수한다. 캐시가 더 최신이면 그 원문을 사용한다.
        sources = list(page.get("records", []))
        if old and isinstance(old.get("result", {}).get("record"), dict):
            sources.append(old["result"]["record"])
        current = page.pop("pending_record", None)
        if current:
            sources.append(current)
        newest = {}
        for source in sources:
            video_id = source.get("video_id")
            if not isinstance(video_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
                continue
            for candidate in (source, store.video(video_id)):
                if not candidate:
                    continue
                try:
                    fetched = datetime.fromisoformat(candidate["fetched_at"])
                    if fetched.tzinfo is None:
                        continue
                except (KeyError, TypeError, ValueError):
                    continue
                previous = newest.get(video_id)
                if previous is None or previous[0] is None or fetched >= previous[0]:
                    newest[video_id] = (fetched, candidate)
            newest.setdefault(video_id, (None, source))
        records = [value[1] for value in newest.values() if relation_retention_days(value[1]) > 0]
        expired = [
            video_id for video_id, value in newest.items() if relation_retention_days(value[1]) <= 0
        ]
        if expired:
            store.save_job(
                run["id"], {"key": "refresh:upgrade:" + page["key"], "ids": expired, "done": False}
            )
        page.update(records=records, index=0, done=not records)
        page.pop("retry_at", None)
        page.pop("retry_reason", None)
        page.pop("turn", None)
        store.save_job(run["id"], page)
    run["algorithm_version"] = CACHE_VERSION
    run["automatic_version"] = RUN_VERSION
    run["complete"] = False
    store.save_run(run)


def _next_page(ready, run):
    """최신 구간과 고정된 방문 순환을 교대한다. 새 작업이 현재 순환을 늘리지 않는다."""
    by_key = {page["key"]: page for page in ready}
    remaining = [key for key in run.get("queue_round", []) if key in by_key]
    if not remaining:
        remaining = list(by_key)
    visits = run.get("queue_visits", 0)
    urgent = [
        page
        for page in ready
        if page["key"].startswith("refresh:")
        and any(
            not record.get("available") or record.get("paid_promotion") is not True
            for record in page.get("records", [])[page.get("index", 0) :]
        )
    ]
    page = urgent[0] if urgent else (by_key[remaining[0]] if visits % 2 == 0 else ready[-1])
    run["queue_round"] = [key for key in remaining if key != page["key"]]
    run["queue_visits"] = visits + 1
    return page


def run_automatic(remote, job, store, client, budget, heartbeat):
    if os.getenv("RESEARCH_LLM_APPROVED", "false").lower() != "true":
        raise LLMError("llm_policy_not_approved")
    options = job["options"]
    if options.get("target_language", "ko") not in {"ko", "all"}:
        raise LLMError("invalid_language")
    cache = AutomaticCache(store)
    # 전문 댓글/필드 ID를 이해하지 못하는 수집기로 공유 상태를 재개하지 않는다.
    cache.set("collector-protocol:v3", True, days=30)
    cache.set("collector-protocol:v4", True, days=30)
    checkpoint = job.get("checkpoint", {})
    try:
        run = store.get_run(checkpoint["run_id"]) if checkpoint else None
    except (KeyError, ValueError):
        run = None
    if run is None:
        now = utcnow()
        since = now - timedelta(days=options["days"])
        run = store.new_run(since, now, store.directory / "exports")
        run.update(algorithm_version=CACHE_VERSION, automatic_version=RUN_VERSION)
        store.save_run(run)
        heartbeat(budget.stats, {"run_id": run["id"]})
    if run.get("automatic_version", 1) not in {1, 2, 3, RUN_VERSION}:
        raise LLMError("policy_changed")
    _upgrade_queue(store, run)
    inherit_analysis(store, run, CACHE_VERSION, budget.check)
    run["collection_options"] = {
        k: options.get(k, default)
        for k, default in (("days", 90), ("target_language", "ko"), ("min_views", 0))
    }
    store.save_run(run)
    schedule_recovery(store, run, cache, CACHE_VERSION, options, budget.stats, budget.check)
    if options["min_views"] == 0 and not cache.get("below-views-requeued:v4"):
        for (payload,) in store.connection.execute("SELECT payload FROM videos"):
            record = json.loads(payload)
            if not (
                record.get("available")
                and record.get("paid_promotion") is True
                and (
                    options.get("target_language", "ko") == "all"
                    or video_language(record) != "outside"
                )
                and record.get("views", 0) < 10000
                and relation_retention_days(record) > 0
            ):
                continue
            key = "analysis:" + record["video_id"]
            current = store.job(run["id"], key)
            if current and current.get("outbox"):
                continue
            store.save_job(run["id"], {"key": key, "records": [record], "index": 0, "done": False})
        cache.set("below-views-requeued:v4", True, days=3650)
    credentials = {"job_id": job["id"], "lease_token": job["lease_token"]}
    budget.stats.update(llm_calls=0, llm_search_calls=0, completed=0, held=0, analysis_failed=0)

    def reserve(search):
        if search:
            raise LLMError("unsupported_llm_operation")
        budget.check()
        pause = cache.get("llm-pause")
        if pause and datetime.fromisoformat(pause["retry_at"]) > utcnow():
            raise LLMError(pause["reason"])
        budget.stats["llm_calls"] += 1
        heartbeat(budget.stats, {"run_id": run["id"]})

    llm = ResearchLLM(os.getenv("RESEARCH_OPENAI_API_KEY", ""), reserve)
    llm.job_id = job["id"]
    ledger = CallLedger(store)
    llm.before_dispatch = ledger.start

    def observe(measurement):
        if not ledger.finish(measurement):
            return
        gate.observe(measurement)
        cleaned = clean_measurement(measurement)
        values = {
            **{counter: cleaned[field] for field, counter in TOKEN_FIELDS.items()},
            "llm_failed_calls": int(measurement["status"] != "COMPLETE"),
            "llm_usage_unknown": int(not cleaned["usage_known"]),
            "llm_initial_calls": int(cleaned["purpose"] == "initial"),
            "llm_repair_calls": int(cleaned["purpose"] == "repair"),
        }
        key = "usage:" + utcnow().date().isoformat()
        daily = cache.get(key) or {}
        for field, value in values.items():
            if type(value) is int and value >= 0:
                budget.stats[field] = budget.stats.get(field, 0) + value
                daily[field] = daily.get(field, 0) + value
        cache.set(key, daily, days=30)

    llm.observe = observe
    next_schedule = utcnow()
    next_intake = utcnow()
    next_candidates = utcnow()
    next_progress = utcnow()
    discovery_reason = ""

    def persist_result(record, analyzed):
        key = analysis_fingerprint(record, CACHE_VERSION)
        state = {**(cache.get("analysis-state:" + key) or {}), **ledger.state(key)}
        state["repair_result" if state.get("repair_completed") else "initial_result"] = analyzed
        ledger.save_state(key, state)
        cache.set("analysis-state:" + key, state, days=relation_retention_days(record))
        cache.set("advertisers:" + key, analyzed, days=relation_retention_days(record))

    def transmit(page):
        outbox = page.get("outbox")
        if not outbox:
            return
        budget.check()
        if page.get("outbox_algorithm") != CACHE_VERSION:
            page.setdefault("superseded_receipts", []).append(
                {
                    "key": outbox["key"],
                    "digest": fingerprint(outbox["result"]),
                    "superseded_at": stamp(),
                }
            )
            page.pop("outbox", None)
            page.pop("outbox_algorithm", None)
            store.save_job(run["id"], page)
            return
        counts = remote.post("automatic-results", {**credentials, **outbox})
        video_id = outbox["result"].get("record", {}).get("video_id")
        if video_id:
            cache.set(
                "public-video:" + video_id,
                {
                    "public": bool(
                        counts.get("newly_public_videos") or counts.get("updated_public_videos")
                    )
                },
                days=20 / 1440,
            )
        for key in ("newly_public_videos", "updated_public_videos", "new_relations"):
            budget.stats[key] = budget.stats.get(key, 0) + counts.get(key, 0)
        for key in ("completed", "held"):
            budget.stats[key] += counts.get(key, 0)
        page.pop("outbox", None)
        page.pop("outbox_algorithm", None)
        page.pop("analysis_result_ready", None)
        page["index"] = page.get("index", 0) + 1
        current = page.pop("pending_record", None)
        if current:
            page.update(records=[current], index=0, done=False)
        if page.get("index", 0) >= len(page.get("records", [])):
            page["done"] = True
        followup = page.pop("source_retry_after_receipt", None)
        if followup and not current:
            if len(page.get("records", [])) > 1:
                record = outbox["result"]["record"]
                key = "analysis:source-followup:" + record["video_id"]
                existing = store.job(run["id"], key) or {}
                if not existing or existing.get("done"):
                    store.save_job(
                        run["id"],
                        {
                            "key": key,
                            "records": [record],
                            "index": 0,
                            "done": False,
                            "retry_reason": "source_retry_pending",
                            "retry_at": followup,
                            "source_deferred_basis": description_basis(record),
                            "analysis_fingerprint": page.get("analysis_fingerprint", ""),
                        },
                    )
                elif existing.get("records", [{}])[0].get("fetched_at", "") < record["fetched_at"]:
                    existing["pending_record"] = record
                    store.save_job(run["id"], existing)
            else:
                page.update(
                    index=max(0, page["index"] - 1),
                    done=False,
                    retry_reason="source_retry_pending",
                    retry_at=followup,
                )
        store.save_job(run["id"], page)
        return bool(followup and not current)

    def process_page(page):
        nonlocal discovery_reason
        page = store.job(run["id"], page["key"])
        if transmit(page):
            return None
        if page["done"]:
            return None
        if page.get("index", 0) >= len(page["records"]):
            page["done"] = True
            store.save_job(run["id"], page)
            return None
        if page["key"].startswith("refresh:"):
            index = page.get("index", 0)
            urgent_index = next(
                (
                    offset
                    for offset in range(index, len(page["records"]))
                    if not page["records"][offset].get("available")
                    or page["records"][offset].get("paid_promotion") is not True
                ),
                index,
            )
            if urgent_index != index:
                # 기존 outbox를 같은 영수증으로 접수한 뒤 남은 원문만 재배치한다.
                page["records"].insert(index, page["records"].pop(urgent_index))
                store.save_job(run["id"], page)
        index = page.get("index", 0)
        record = page["records"][index]
        latest = store.video(record["video_id"])
        if latest and latest["fetched_at"] > record["fetched_at"]:
            record = page["records"][index] = latest
        # 새 서버가 만든 작업에서만 확장 출처를 전송한다. 이전 작업의 설명/댓글 계약은 유지한다.
        record["title_source_version"] = options.get("title_source_version", 0)
        store.save_video(record)
        repair_retry_at = source_retry_at = None
        result = {
            "version": VERSION,
            "model": MODEL,
            "record": record,
            "advertisers": [],
            "reason": "",
        }
        if not relation_retention_days(record):
            # 만료 원문을 모델/서버로 보내지 않고 상세 갱신을 기다린다.
            expired_ids = list(
                dict.fromkeys(r["video_id"] for r in page["records"][page.get("index", 0) :])
            )
            page.pop("records", None)
            page.update(ids=expired_ids, index=0, retry_reason="expired_source")
            if not page["key"].startswith("refresh:"):
                page["done"] = True
                store.save_job(
                    run["id"],
                    {
                        "key": "refresh:expired:" + record["video_id"],
                        "ids": expired_ids,
                        "done": False,
                    },
                )
            store.save_job(run["id"], page)
            return None
        if not record.get("available") or record.get("paid_promotion") is not True:
            result["reason"] = (
                "unavailable" if not record.get("available") else "paid_marker_removed"
            )
        elif options.get("target_language", "ko") == "ko" and not korean_video(record):
            result["reason"] = (
                "language_uncertain"
                if video_language(record) == "uncertain"
                else "outside_language"
            )
        elif record["views"] < options["min_views"]:
            result["reason"] = "below_views"
        else:
            try:
                youtube_pause = cache.get("youtube-pause:other") or {}
                comment_circuit = cache.get("youtube-circuit:commentThreads") or {}
                blocked = youtube_pause.get("reason", "")
                if (
                    comment_circuit.get("retry_at")
                    and datetime.fromisoformat(comment_circuit["retry_at"]) > utcnow()
                ):
                    blocked = blocked or "circuit_open"
                prior_comments = cache.get("comments:" + record["video_id"]) or {}
                record["supplemental_sources"] = valid_sources(
                    record,
                    record.get("supplemental_sources", []) or prior_comments.get("sources", []),
                )
                previous_completed = completed_result(record, cache, store, CACHE_VERSION)
                reused = previous_completed is not None
                already_public = (cache.get("public-video:" + record["video_id"]) or {}).get(
                    "public", False
                )
                source_pending = page.get("retry_reason") == "source_retry_pending" or bool(
                    set(prior_comments.get("errors", [])) & TRANSIENT_SOURCES
                )
                source_first = options.get("source_collection_version") == 1
                source_errors = []
                source_deferred = False
                original_source = copy.deepcopy(record)
                canonical_sources(original_source)
                original_key = analysis_fingerprint(original_source, CACHE_VERSION)
                existing_dispatch = bool(
                    ledger.state(original_key).get("batch_pending")
                    or cache.get("llm-outcome:" + original_key)
                )
                if existing_dispatch and page.get("source_retry_after_receipt"):
                    source_deferred = True
                    source_retry_at = page["source_retry_after_receipt"]
                    source_errors = prior_comments.get("errors") or ["source_scan_pending"]
                if source_first and not existing_dispatch and (not reused or source_pending):
                    if (
                        reused
                        and not already_public
                        and page.get("source_deferred_basis") != description_basis(record)
                    ):
                        # 유효한 완료 결과를 댓글 재시도로 막거나 재과금하지 않는다.
                        sources = record["supplemental_sources"]
                        source_errors = prior_comments.get("errors") or ["source_scan_pending"]
                        source_retry_at = (
                            page.get("retry_at") or prior_comments.get("next_at") or stamp()
                        )
                    else:
                        sources, source_errors, source_retry_at = cached_comments(
                            record,
                            cache,
                            lambda: creator_comments(record, client, cache),
                            blocked,
                            expanded=True,
                            source_version=2,
                        )
                    record["supplemental_sources"] = sources
                    if set(source_errors) & TRANSIENT_SOURCES:
                        pause = cache.get("youtube-pause:other") or {}
                        source_retry_at = pause.get("retry_at") or source_retry_at
                        source_deferred = (
                            not already_public
                            and (reused or description_evidence(record))
                            and page.get("source_deferred_basis") != description_basis(record)
                        )
                        if not source_deferred:
                            page.update(
                                done=False,
                                retry_reason="source_retry_pending",
                                retry_at=source_retry_at,
                                source_deferred_basis=description_basis(record),
                            )
                            page["records"][index] = record
                            store.save_video(record)
                            store.save_job(run["id"], page)
                            return None
                        # Batch가 generator를 닫아도 댓글 보강을 영수증에 인계한다.
                        page["source_retry_after_receipt"] = source_retry_at
                        store.save_job(run["id"], page)
                analyzed, repair_retry_at = yield from evaluate_steps(
                    record, page, llm, cache, store, budget.stats, CACHE_VERSION
                )
                if (
                    source_first
                    and previous_completed
                    and not source_deferred
                    and original_source.get("supplemental_sources")
                    != record["supplemental_sources"]
                ):
                    analyzed = preserve_verified(
                        original_source, record, previous_completed, analyzed
                    )
                    persist_result(record, analyzed)
                # 기본은 설명 먼저. 미식별·부분 실패·댓글 안내·10% 표본은 댓글을 확장한다.
                probe = not source_first and (
                    source_pending or (not reused and needs_comment_probe(record, analyzed))
                )
                sources, errors = record["supplemental_sources"], source_errors
                if probe:
                    sources, errors, source_retry_at = cached_comments(
                        record,
                        cache,
                        lambda: creator_comments(record, client),
                        blocked,
                        expanded=True,
                    )
                if "videoNotFound" in errors:
                    store.save_job(
                        run["id"],
                        {
                            "key": "refresh:missing:" + record["video_id"],
                            "ids": [record["video_id"]],
                            "done": False,
                        },
                    )
                changed_sources = sources != record["supplemental_sources"]
                previous_record = copy.deepcopy(record)
                record["supplemental_sources"] = sources
                result["diagnostics"] = {"comments": {"sources": len(sources), "errors": errors}}
                result["diagnostics"]["comments"]["scope"] = (
                    "deferred"
                    if source_deferred
                    else "source_first"
                    if source_first and (not reused or source_pending)
                    else "expanded"
                    if probe
                    else "reused"
                    if reused
                    else "deferred"
                )
                if changed_sources:
                    previous_analyzed = analyzed
                    analyzed, repair_retry_at = yield from evaluate_steps(
                        record, page, llm, cache, store, budget.stats, CACHE_VERSION
                    )
                    analyzed = preserve_verified(
                        previous_record, record, previous_analyzed, analyzed
                    )
                    persist_result(record, analyzed)
                result["advertisers"] = analyzed["advertisers"]
                result["diagnostics"].update(analyzed.get("diagnostics", {}))
                # 네트워크 대기 중 수집된 새 원문을 오래된 사본으로 덮어쓰지 않는다.
                latest = store.video(record["video_id"])
                if latest and datetime.fromisoformat(latest["fetched_at"]) > datetime.fromisoformat(
                    record["fetched_at"]
                ):
                    page["records"][page.get("index", 0)] = latest
                    page["done"] = False
                    page.pop("pending_record", None)
                    store.save_job(run["id"], page)
                    return None
                current = store.job(run["id"], page["key"])
                if current.get("pending_record"):
                    page["pending_record"] = current["pending_record"]
                store.save_video(record)
                if not any(item["kind"] in {"PAID", "PROMOTION"} for item in result["advertisers"]):
                    result["reason"] = (
                        "advertiser_unidentified"
                        if not result["advertisers"]
                        else "relationship_unconfirmed"
                    )
            except LLMError as exc:
                if str(exc) == "llm_batch_pending":
                    page.update(
                        retry_reason=str(exc),
                        retry_at=(utcnow() + timedelta(minutes=5)).isoformat(),
                    )
                    store.save_job(run["id"], page)
                    return None
                if str(exc) in {
                    "llm_auth_failed",
                    "llm_model_unavailable",
                    "llm_not_configured",
                }:
                    # 설정 오류는 모든 영상에 공통이다. 원문·대기열을 유지해 수정 후 재개한다.
                    store.save_job(run["id"], page)
                    heartbeat(budget.stats, {"run_id": run["id"]})
                    return "FAILED", str(exc)
                if exc.provider_limited:
                    pause = cache.get("llm-pause")
                    if not pause or datetime.fromisoformat(pause["retry_at"]) <= utcnow():
                        seconds = exc.feedback.get("retry_seconds", 900)
                        cache.set(
                            "llm-pause",
                            {
                                "reason": str(exc),
                                "retry_at": (utcnow() + timedelta(seconds=seconds)).isoformat(),
                            },
                            days=1,
                        )
                    discovery_reason = str(exc)
                    store.save_job(run["id"], page)
                    return "PAUSED", str(exc)
                budget.stats["analysis_failed"] += 1
                attempts = page.get("retry_attempts", 0) + 1
                page.update(
                    retry_attempts=attempts,
                    retry_reason=str(exc),
                    retry_at=(
                        utcnow() + timedelta(seconds=60 if attempts == 1 else 300)
                    ).isoformat(),
                )
                store.save_job(run["id"], page)
                return None
            except APIError as exc:
                discovery_reason = discovery_reason or resumable_reason(exc)
                page.update(
                    retry_reason=exc.reason,
                    retry_at=(utcnow() + timedelta(minutes=5)).isoformat(),
                )
                store.save_job(run["id"], page)
                return None
        page.pop("retry_at", None)
        page.pop("retry_reason", None)
        page.pop("retry_attempts", None)
        analysis_state = (
            "excluded"
            if result["reason"]
            in {"unavailable", "paid_marker_removed", "outside_language", "below_views"}
            else "language_pending"
            if result["reason"] == "language_uncertain"
            else "partial"
            if repair_retry_at
            else "identified"
            if result["advertisers"] and not result["reason"]
            else "unidentified"
        )
        result.setdefault("diagnostics", {})["collection"] = {
            "video": "acquired"
            if record.get("available") and record.get("paid_promotion") is True
            else "excluded",
            "language": video_language(record),
            "analysis": analysis_state,
        }
        observe_supply(store, record, "analysis", analysis_state, result["reason"])
        processed = budget.stats.get("analysis_processed", 0) + 1
        budget.stats["analysis_processed"] = processed
        if processed == 1 or processed % 100 == 0:
            budget.stats["supply_funnel"] = funnel_totals(store)
        page["outbox"] = {"key": str(uuid.uuid4()), "result": result}
        page["outbox_algorithm"] = CACHE_VERSION
        comment_errors = result.get("diagnostics", {}).get("comments", {}).get("errors", [])
        transient_sources = set(comment_errors) & TRANSIENT_SOURCES
        if transient_sources:
            page["source_deferred_basis"] = description_basis(record)
            pause = cache.get("youtube-pause:other") or {}
            page["source_retry_after_receipt"] = pause.get("retry_at") or source_retry_at
            budget.stats["source_deferred_results"] = (
                budget.stats.get("source_deferred_results", 0) + 1
            )
        store.save_job(run["id"], page)
        if transmit(page):
            heartbeat(budget.stats, {"run_id": run["id"]})
            return None
        if repair_retry_at:
            # 정상 결과의 영수증은 확정하고 잘못된 후보는 별도 재판정 기한을 둔다.
            retry_at = repair_retry_at
            if repair_retry_at:
                page["validation_feedback"] = {
                    "rejected_reasons": result["diagnostics"].get("rejected_reasons", []),
                    "instruction": "이전 판정의 잘못된 이름·별칭·상품·링크 선택을 현재 원문 구간에서 다시 선택한다. 확인할 수 없으면 빈 값으로 둔다.",
                }
            page.update(
                index=max(0, page["index"] - 1),
                done=False,
                retry_reason="invalid_advertiser",
                retry_at=retry_at,
            )
            store.save_job(run["id"], page)
        heartbeat(budget.stats, {"run_id": run["id"]})

    def advance(steps, value=None, error=None):
        try:
            return steps.throw(error) if error else steps.send(value)
        except StopIteration as done:
            return done.value

    concurrency = analysis_concurrency()
    gate = RateGate(concurrency)
    pool = ThreadPoolExecutor(max_workers=concurrency, thread_name_prefix="ppl-http")
    pending = {}
    continuations = []
    deferred = set()
    final = None
    waiting = None
    next_discovery = utcnow()
    control_id = options.get("analysis_control_id", "")
    budget.analysis_paused = bool(options.get("analysis_paused", False))
    store.index_jobs(run["id"])
    publication_priority = PublicationPriority(
        store, cache, remote, credentials, run["id"], options.get("publication_status_version") == 1
    )
    if hasattr(budget, "bind_cache"):
        budget.bind_cache(cache)
    ledger.recover_started()
    budget.stats["analysis_concurrency"] = concurrency
    source_scheduler = SourceScheduler(budget.stats)
    source_api_baseline = dict(run.get("source_api_usage", {}))
    publication_baseline = dict(run.get("publication_usage", {}))
    publication_fields = ("newly_public_videos", "updated_public_videos", "new_relations")

    def save_source_usage():
        run["source_api_usage"] = {
            key: source_api_baseline.get(key, 0) + budget.stats.get(key, 0)
            for key in ("youtube_comment_calls", "youtube_acquisition_calls")
        }
        run["publication_usage"] = {
            key: publication_baseline.get(key, 0) + budget.stats.get(key, 0)
            for key in publication_fields
        }
        run["pipeline_progress"] = {
            "updated_at": stamp(),
            "queue": store.pipeline_totals(run["id"]),
            "youtube_wait": cache.get("youtube-pause:other") or {},
            "llm_wait": cache.get("llm-pause") or {},
            "publication": run["publication_usage"],
            "priority": publication_priority.counts,
        }
        store.save_run(run)

    def resume(page_key, steps, value=None, error=None):
        result = advance(steps, value, error)
        if isinstance(result, dict):
            continuations.append((page_key, steps, result))
            return None
        return result

    def stage_outcome(outcome, original):
        measurement = json.loads(outcome.measurement)
        key = "llm-outcome:" + measurement["fingerprint"]
        cache.set(
            key,
            {
                "call_id": measurement["call_id"],
                "purpose": measurement["purpose"],
                "context": {
                    k: measurement[k] for k in ("fingerprint", "purpose", "attempt", "job_id")
                },
                "measurement": outcome.measurement,
                "value": outcome.value,
                "error": str(outcome.error) if outcome.error else None,
                "feedback": outcome.error.feedback if outcome.error else {},
            },
            days=relation_retention_days(original),
        )
        return key

    def complete(future):
        page_key, video_id, steps, parse, original = pending.pop(future)
        outcome = future.result()
        key = stage_outcome(outcome, original)
        try:
            value = llm.finish(outcome)
            analyzed = advance(parse, value)
            result = resume(page_key, steps, analyzed)
        except LLMError as exc:
            result = resume(page_key, steps, error=exc)
        cache.set(key, {}, days=0)
        deferred.clear()
        budget.stats["analysis_inflight"] = len(pending)
        return result

    batches = BatchQueue(store, llm, ledger, cache, budget.stats, stage_outcome, run["id"])
    bulk_waiting = set()

    def submit(item):
        page, video_id, steps, parse, specification, context, original = item
        if not relation_retention_days(original):
            return True, resume(page["key"], steps, error=LLMError("expired_source"))
        try:
            tokens = gate.estimate(llm.plan(*specification))
            if not gate.allowed(len(pending), tokens):
                return False, None
            llm.context = context
            prepared = llm.prepare(*specification)
        except LLMError as exc:
            return True, resume(page["key"], steps, error=exc)
        gate.dispatched(tokens)
        future = pool.submit(llm.send, prepared)
        pending[future] = (page["key"], video_id, steps, parse, original)
        budget.stats["analysis_inflight"] = len(pending)
        budget.stats["analysis_peak_inflight"] = max(
            len(pending), budget.stats.get("analysis_peak_inflight", 0)
        )
        return True, None

    try:
        while True:
            budget.check()
            batches.tick(allow_submit=not getattr(budget, "analysis_paused", False))
            publication_priority.tick()
            if bulk_waiting and batches.can_enqueue():
                bulk_waiting.clear()
            for future in list(pending):
                if future.done():
                    result = complete(future)
                    if result and (not final or result[0] == "FAILED"):
                        final = result
            if final:
                if pending:
                    wait(pending, timeout=0.2, return_when=FIRST_COMPLETED)
                    continue
                if final[0] == "FAILED":
                    return final
                discovery_reason = final[1]
                if concurrency == 1:
                    break
                final = None
            if utcnow() >= next_schedule:
                cache.set("collector-protocol:v3", True, days=30)
                cache.set("collector-protocol:v4", True, days=30)
                if options.get("channel_discovery_version") != 1:
                    extend_window(store, run, options, cache)
                next_schedule = utcnow() + timedelta(hours=1)
            if utcnow() >= next_progress:
                _, analysis_pending, retrying = store.queue_totals(run["id"])
                budget.stats.update(analysis_pending=analysis_pending, analysis_retrying=retrying)
                save_source_usage()
                next_progress = utcnow() + timedelta(seconds=30)
            acquisition_progress = False
            youtube_pause = cache.get("youtube-pause:other")
            if youtube_pause:
                discovery_reason = youtube_pause["reason"]
            active_analysis = (
                options.get("source_collection_version") == 1
                and not getattr(budget, "analysis_paused", False)
                and not youtube_pause
            )
            excluded = tuple([item[0] for item in pending.values()] + list(deferred | bulk_waiting))
            acquisition_due = source_scheduler.acquisition_due(
                budget.stats,
                sources_waiting=active_analysis
                and store.sources_waiting(run["id"], excluded=excluded),
                analysis_ready=active_analysis
                and len(pending) < concurrency
                and store.sources_waiting(run["id"], prepared=True, excluded=excluded),
                blocked=bool(youtube_pause),
            )
            if (
                acquisition_due
                and options.get("channel_discovery_version") == 1
                and utcnow() >= next_candidates
            ):
                before_intake = budget.stats.get("discovery_steps", 0)
                before_completed = budget.stats.get("channel_seed_completed", 0)
                candidate_reason = collect_candidates(
                    store, run, remote, job, client, budget, cache, uploads_steps()
                )
                discovery_reason = candidate_reason or discovery_reason
                acquisition_progress = (
                    budget.stats.get("discovery_steps", 0) > before_intake
                    or budget.stats.get("channel_seed_completed", 0) > before_completed
                )
                next_candidates = utcnow()
            # 확보는 한 단계씩 교대한다. 진행 중인 LLM HTTP는 수집 완료를 기다리지 않는다.
            if (
                acquisition_due
                and options.get("channel_discovery_version") != 1
                and utcnow() >= next_intake
            ):
                intake_reason = collect_known_uploads(
                    store, run, client, budget, cache, options["days"], uploads_step, 1
                )
                discovery_reason = intake_reason or discovery_reason
                next_intake = utcnow() + (
                    timedelta(minutes=15)
                    if intake_reason or not run.get("uploads_intake", {}).get("pending_channels")
                    else timedelta(seconds=5)
                )
            steps_before = budget.stats.get("discovery_steps", 0)
            initial_backfill = cache.get("channel-backfill-pending") is True
            if (
                not initial_backfill
                and acquisition_due
                and not acquisition_progress
                and (concurrency == 1 or utcnow() >= next_discovery)
            ):
                schedule_refresh(store, run, remote, job, cache)
                reason = (
                    (
                        ""
                        if initial_backfill
                        else search_channels(store, run, client, budget, remote, job, cache)
                    )
                    if options.get("channel_discovery_version") == 1
                    else discover(store, run, client, budget, heartbeat, options, cache)
                )
                other_reason = refresh_step(store, run, client, budget, cache)
                discovery_reason = reason or other_reason or discovery_reason
                next_discovery = utcnow()
            # 초기 확보도 한 단계 뒤 분석에 실행 기회를 준다. 확보 완료를 기다리지 않고
            # 준비된 원문을 분석·접수하며 진행 중인 HTTP/Batch 결과도 계속 회수한다.
            revised = getattr(budget, "analysis_control_id", control_id)
            if revised != control_id:
                control_id = revised
                if not getattr(budget, "analysis_paused", False):
                    cache.set("llm-pause", {}, days=0)
            pause = cache.get("llm-pause")
            llm_blocked = bool(pause and datetime.fromisoformat(pause["retry_at"]) > utcnow())
            if getattr(budget, "analysis_paused", False):
                time.sleep(0.2)
                continue
            if waiting is not None:
                dispatched, result = submit(waiting)
                if dispatched:
                    waiting = None
                    final = result or final
                else:
                    time.sleep(0.2)
                continue
            if len(pending) >= concurrency:
                wait(pending, timeout=0.2, return_when=FIRST_COMPLETED)
                continue
            continued = continuations.pop(0) if continuations else None
            page = (
                store.job(run["id"], continued[0])
                if continued
                else store.next_analysis(
                    run,
                    excluded=tuple(
                        [item[0] for item in pending.values()] + list(deferred | bulk_waiting)
                    ),
                    sources_blocked=bool(cache.get("youtube-pause:other"))
                    and options.get("source_collection_version") == 1,
                    llm_blocked=llm_blocked,
                )
            )
            if page is None:
                if pending:
                    wait(pending, timeout=0.2, return_when=FIRST_COMPLETED)
                    continue
                if budget.stats.get("discovery_steps", 0) > steps_before or cache.get(
                    "refresh-feed"
                ):
                    continue
                if bulk_waiting or batches.enabled and batches.group():
                    time.sleep(0.2)
                    continue
                if llm_blocked and concurrency == 1:
                    return "PARTIAL", pause["reason"]
                if options.get("channel_discovery_version") == 1:
                    time.sleep(0.2)
                    continue
                break
            records = page.get("records", [])
            index = page.get("index", 0)
            video_id = records[index]["video_id"] if index < len(records) else ""
            urgent = index < len(records) and (
                not records[index].get("available")
                or records[index].get("paid_promotion") is not True
            )
            if video_id and not urgent and any(item[1] == video_id for item in pending.values()):
                deferred.add(page["key"])
                continue
            store.save_run(run)
            if continued:
                _, steps, request = continued
            else:
                steps = process_page(page)
                request = advance(steps)
            if not isinstance(request, dict):
                final = request or final
                continue
            llm.context = request["context"]
            video_id = request["record"]["video_id"]
            if any(item[1] == video_id for item in pending.values()):
                deferred.add(page["key"])
                steps.close()
                continue
            staged_key = "llm-outcome:" + request["context"]["fingerprint"]
            staged = cache.get(staged_key)
            if concurrency == 1 and not staged and not batches.eligible(request):
                llm.stage = lambda outcome, original=request["record"]: stage_outcome(
                    outcome, original
                )
                try:
                    value = (
                        llm.advertisers(request["record"], feedback=request["feedback"])
                        if request["feedback"]
                        else llm.advertisers(request["record"])
                    )
                    final = resume(page["key"], steps, value) or final
                except LLMError as exc:
                    final = resume(page["key"], steps, error=exc) or final
                finally:
                    llm.stage = None
                cache.set(staged_key, {}, days=0)
                continue
            parse_record = request["record"]
            if (
                staged
                and json.loads(staged["measurement"]).get("source_format") != "full_fields_v1"
            ):
                # 배포 전 제출한 Batch의 source_id는 당시 700/900자 구간으로 해석한다.
                parse_record = {**parse_record, "_legacy_source_segments": True}
            parse = llm.advertisers_steps(parse_record, request["feedback"])
            specification = advance(parse)
            if isinstance(specification, dict):
                final = resume(page["key"], steps, specification) or final
                continue
            if staged and staged.get("purpose") == request["context"]["purpose"]:
                try:
                    outcome = CallOutcome(
                        staged["measurement"],
                        staged["value"],
                        LLMError(staged["error"], staged["feedback"]) if staged["error"] else None,
                    )
                    analyzed = advance(parse, llm.finish(outcome))
                    final = resume(page["key"], steps, analyzed) or final
                except LLMError as exc:
                    final = resume(page["key"], steps, error=exc) or final
                cache.set(staged_key, {}, days=0)
                continue
            if batches.eligible(request):
                if not batches.can_enqueue():
                    bulk_waiting.add(page["key"])
                    steps.close()
                    parse.close()
                    continue
                try:
                    batches.enqueue(page, request, specification)
                except LLMError as exc:
                    final = resume(page["key"], steps, error=exc) or final
                finally:
                    steps.close()
                    parse.close()
                continue
            waiting = (
                page,
                video_id,
                steps,
                parse,
                specification,
                request["context"],
                request["record"],
            )
        count, analysis_pending, retrying = store.queue_totals(run["id"])
        budget.stats["supply_funnel"] = funnel_totals(store)
        budget.stats["analysis_pending"] = analysis_pending
        budget.stats["analysis_retrying"] = retrying
        if count:
            store.save_run(run)
            return "PARTIAL", discovery_reason or "analysis_pending"
        run["complete"] = True
        store.save_run(run)
        cache.set("watermark", {"covered_until": run["until"]}, days=3650)
        return "COMPLETE", ""
    finally:
        save_source_usage()
        for _, steps, _ in continuations:
            steps.close()
        if waiting is not None:
            waiting[2].close()
            waiting[3].close()
        # 강제 중단 전 완료 측정과 outbox를 먼저 기록한다. 임대 손실 때의 결과 전송은 재개 후 처리한다.
        pool.shutdown(wait=True)
        for future in list(pending):
            try:
                # 중지/임대 손실 뒤에는 결과 POST를 하지 않는다. 재개가 같은 호출을
                # 재전송하지 않도록 원 응답과 사용량만 먼저 영속화한다.
                _, _, steps, parse, original = pending.pop(future)
                outcome = future.result()
                stage_outcome(outcome, original)
                llm.finish(outcome)
                steps.close()
                parse.close()
            except Exception:
                # 원장에는 STARTED가 남으므로 재개 때 UNKNOWN으로 격리한다.
                pass
        llm.client.close()
