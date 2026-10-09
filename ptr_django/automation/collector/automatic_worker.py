"""YouTube 원문 판정과 영속 재개. 외부 기업 조사나 서비스 DB에 접근하지 않는다."""

import json
import os
import re
import uuid
from datetime import datetime, timedelta

from automation.automatic_contract import MODEL, fingerprint, korean_video
from automation.collector.automatic_discovery import discover, extend_window, resumable_reason
from automation.collector.automatic_llm import LLMError, ResearchLLM
from automation.collector.relationship_sources import creator_comments
from automation.collector.research import APIError
from automation.collector.research_store import stamp, utcnow
from automation.youtube_advertiser_contract import VERSION

RUN_VERSION = 3
CACHE_VERSION = 19


def relation_retention_days(record):
    """캐시 수명은 원래 API 수집 시각의 30일 보존 기한을 넘지 않는다."""
    try:
        fetched = datetime.fromisoformat(record["fetched_at"])
        return max(0, min(30, (fetched + timedelta(days=30) - utcnow()).total_seconds() / 86400))
    except (KeyError, TypeError, ValueError):
        return 0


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

    def set(self, key, value, days=30):
        self.db.execute(
            "INSERT OR REPLACE INTO automatic_cache VALUES (?,?,?)",
            (
                key,
                json.dumps(value, ensure_ascii=False),
                (utcnow() + timedelta(days=days)).isoformat(),
            ),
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
    checkpoint = job.get("checkpoint", {})
    try:
        run = store.get_run(checkpoint["run_id"]) if checkpoint else None
    except (KeyError, ValueError):
        run = None
    if run is None:
        now = utcnow()
        since = now - timedelta(days=min(7, options["days"]))
        watermark = cache.get("watermark")
        if watermark and watermark.get("covered_until"):
            covered = datetime.fromisoformat(watermark["covered_until"])
            since = max(since, min(now, covered) - timedelta(days=1))
        run = store.new_run(since, now, store.directory / "exports")
        until = now
        while until > since:
            beginning = max(since, until - timedelta(days=1))
            store.save_job(
                run["id"],
                {
                    "key": "paid:" + beginning.isoformat(),
                    "since": beginning.isoformat(),
                    "until": until.isoformat(),
                    "done": False,
                },
            )
            until = beginning
        retained = [row[0] for row in store.connection.execute("SELECT id FROM videos")]
        if options.get("refresh_feed_version") == 1:
            cursor, seen, cursors = "", set(retained), set()
            while True:
                budget.check()
                page = remote.post(
                    "refresh-videos",
                    {
                        "job_id": job["id"],
                        "lease_token": job["lease_token"],
                        "cursor": cursor,
                    },
                )
                ids, next_cursor = page.get("video_ids"), page.get("next_cursor")
                if not isinstance(ids, list) or len(ids) > 50 or not isinstance(next_cursor, str):
                    raise LLMError("invalid_refresh_feed")
                if any(
                    not isinstance(v, str) or not re.fullmatch(r"[A-Za-z0-9_-]{11}", v) for v in ids
                ):
                    raise LLMError("invalid_refresh_feed")
                for video_id in ids:
                    if video_id not in seen:
                        seen.add(video_id)
                        retained.append(video_id)
                if not next_cursor:
                    break
                if not ids or next_cursor != ids[-1] or next_cursor in cursors:
                    raise LLMError("invalid_refresh_feed")
                cursors.add(next_cursor)
                cursor = next_cursor
        for offset in range(0, len(retained), 50):
            store.save_job(
                run["id"],
                {
                    "key": "refresh:" + str(offset),
                    "ids": retained[offset : offset + 50],
                    "done": False,
                },
            )
        heartbeat(budget.stats, {"run_id": run["id"]})
    if run.get("automatic_version", 1) not in {1, 2, RUN_VERSION}:
        raise LLMError("policy_changed")
    _upgrade_queue(store, run)
    credentials = {"job_id": job["id"], "lease_token": job["lease_token"]}
    budget.stats.update(llm_calls=0, llm_search_calls=0, completed=0, held=0, analysis_failed=0)
    if hasattr(budget, "bind_cache"):
        budget.bind_cache(cache)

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

    def observe(measurement):
        usage = measurement.get("usage") or {}
        values = {
            "llm_input_tokens": usage.get("input_tokens", 0),
            "llm_output_tokens": usage.get("output_tokens", 0),
            "llm_failed_calls": int(measurement["status"] != "COMPLETE"),
        }
        key = "usage:" + utcnow().date().isoformat()
        daily = cache.get(key) or {}
        for field, value in values.items():
            if type(value) is int and value >= 0:
                budget.stats[field] = budget.stats.get(field, 0) + value
                daily[field] = daily.get(field, 0) + value
        cache.set(key, daily, days=30)

    llm.observe = observe
    next_discovery = utcnow()
    discovery_reason = ""

    def transmit(page):
        outbox = page.get("outbox")
        if not outbox:
            return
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
        for key in ("completed", "held"):
            budget.stats[key] += counts.get(key, 0)
        page.pop("outbox", None)
        page.pop("outbox_algorithm", None)
        page["index"] = page.get("index", 0) + 1
        current = page.pop("pending_record", None)
        if current:
            page.update(records=[current], index=0, done=False)
        if page.get("index", 0) >= len(page.get("records", [])):
            page["done"] = True
        store.save_job(run["id"], page)

    try:
        while True:
            budget.check()
            if utcnow() >= next_discovery:
                extend_window(store, run, options)
                discovery_reason = discover(store, run, client, budget, heartbeat)
                next_discovery = utcnow() + timedelta(hours=1)
            pages = [
                p
                for p in store.jobs(run["id"])
                if not p["done"] and not p["key"].startswith("scan:")
            ]
            ready = [
                p
                for p in pages
                if p.get("outbox")
                or not p.get("retry_at")
                or datetime.fromisoformat(p["retry_at"]) <= utcnow()
            ]
            ready = [p for p in ready if "records" in p or p.get("outbox")]
            if not ready:
                break
            page = _next_page(ready, run)
            store.save_run(run)
            page = store.job(run["id"], page["key"])
            transmit(page)
            if page["done"]:
                continue
            if page.get("index", 0) >= len(page["records"]):
                page["done"] = True
                store.save_job(run["id"], page)
                continue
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
            record = page["records"][page.get("index", 0)]
            store.save_video(record)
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
                continue
            if not record.get("available") or record.get("paid_promotion") is not True:
                result["reason"] = (
                    "unavailable" if not record.get("available") else "paid_marker_removed"
                )
            elif options.get("target_language", "ko") == "ko" and not korean_video(record):
                result["reason"] = "outside_language"
            elif record["views"] < options["min_views"]:
                result["reason"] = "below_views"
            else:
                try:
                    sources, errors = creator_comments(record, client)
                    record["supplemental_sources"] = sources
                    result["diagnostics"] = {
                        "comments": {"sources": len(sources), "errors": errors}
                    }
                    cache_key = "advertisers:" + fingerprint(
                        [
                            record.get("video_id"),
                            record.get("channel_id"),
                            record.get("title"),
                            record.get("description"),
                            [{k: v for k, v in s.items() if k != "checked_at"} for s in sources],
                            MODEL,
                            CACHE_VERSION,
                        ]
                    )
                    analyzed = cache.get(cache_key)
                    if analyzed is None:
                        analyzed = (
                            llm.advertisers(record, feedback=page["validation_feedback"])
                            if page.get("validation_feedback")
                            else llm.advertisers(record)
                        )
                        # 일부 후보 검증 실패는 정상 후보를 먼저 전달하며 다음 재개에서 다시 검사한다.
                        if not analyzed.get("diagnostics", {}).get("rejected_count"):
                            cache.set(cache_key, analyzed, days=relation_retention_days(record))
                    result["advertisers"] = analyzed["advertisers"]
                    result["diagnostics"].update(analyzed.get("diagnostics", {}))
                    if not any(
                        item["kind"] in {"PAID", "PROMOTION"} for item in result["advertisers"]
                    ):
                        result["reason"] = (
                            "advertiser_unidentified"
                            if not result["advertisers"]
                            else "relationship_unconfirmed"
                        )
                except LLMError as exc:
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
                            seconds = (
                                exc.feedback.get("retry_seconds", 60)
                                if str(exc) == "llm_rate_limited"
                                else 3600
                            )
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
                        break
                    budget.stats["analysis_failed"] += 1
                    attempts = page.get("retry_attempts", 0) + 1
                    page.update(
                        retry_attempts=attempts,
                        retry_reason=str(exc),
                        retry_at=(
                            utcnow() + timedelta(seconds=min(1800, 60 * 2 ** min(attempts - 1, 5)))
                        ).isoformat(),
                    )
                    store.save_job(run["id"], page)
                    discovery_reason = discovery_reason or str(exc)
                    continue
                except APIError as exc:
                    discovery_reason = discovery_reason or resumable_reason(exc)
                    page.update(
                        retry_reason=exc.reason,
                        retry_at=(utcnow() + timedelta(minutes=5)).isoformat(),
                    )
                    store.save_job(run["id"], page)
                    continue
            page.pop("retry_at", None)
            page.pop("retry_reason", None)
            page.pop("retry_attempts", None)
            page["outbox"] = {"key": str(uuid.uuid4()), "result": result}
            page["outbox_algorithm"] = CACHE_VERSION
            store.save_job(run["id"], page)
            transmit(page)
            comment_errors = result.get("diagnostics", {}).get("comments", {}).get("errors", [])
            transient_sources = set(comment_errors) & {
                "quotaExceeded",
                "dailyLimitExceeded",
                "network_error",
                "temporary_api_error",
            }
            if result.get("diagnostics", {}).get("rejected_count") or transient_sources:
                # 정상 결과의 영수증은 확정하고 잘못된 후보는 별도 재판정 기한을 둔다.
                pause = cache.get("youtube-pause:other") if transient_sources else None
                retry_at = (
                    pause["retry_at"] if pause else (utcnow() + timedelta(minutes=5)).isoformat()
                )
                if result.get("diagnostics", {}).get("rejected_count"):
                    page["validation_feedback"] = {
                        "rejected_reasons": result["diagnostics"].get("rejected_reasons", []),
                        "instruction": "이전 판정의 잘못된 이름·별칭·상품·링크 선택을 현재 원문 구간에서 다시 선택한다. 확인할 수 없으면 빈 값으로 둔다.",
                    }
                page.update(
                    index=max(0, page["index"] - 1),
                    done=False,
                    retry_reason="source_retry_pending"
                    if transient_sources
                    else "invalid_advertiser",
                    retry_at=retry_at,
                )
                store.save_job(run["id"], page)
            heartbeat(budget.stats, {"run_id": run["id"]})
        remaining = store.jobs(run["id"])
        pending = any(not p["done"] for p in remaining)
        budget.stats["analysis_pending"] = sum(
            max(0, len(p.get("records", p.get("ids", []))) - p.get("index", 0))
            for p in remaining
            if not p["done"] and not p["key"].startswith("scan:")
        )
        budget.stats["analysis_retrying"] = sum(
            bool(p.get("retry_at")) for p in remaining if not p["done"]
        )
        if pending:
            store.save_run(run)
            return "PARTIAL", discovery_reason or "analysis_pending"
        run["complete"] = True
        store.save_run(run)
        cache.set("watermark", {"covered_until": run["until"]}, days=3650)
        return "COMPLETE", ""
    finally:
        llm.client.close()
