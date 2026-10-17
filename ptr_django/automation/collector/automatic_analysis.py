"""원문 지문별 판정·부분 결과·보정 기회. 수집 시각 갱신은 새 추론 기회가 아니다."""

import copy
import re
from datetime import datetime, timedelta

from automation.automatic_contract import MODEL, fingerprint
from automation.collector.automatic_llm import LLMError
from automation.collector.automatic_usage import MAX_DISPATCHES, CallLedger
from automation.collector.research_store import utcnow
from automation.youtube_advertiser_contract import (
    PAID_DISCLOSURE,
    extract_source_links,
    title_evidence,
    validate_video_advertisers,
    youtube_source,
)

MINOR_REJECTIONS = {
    "invalid_advertiser_product",
    "invalid_advertiser_alias",
    "invalid_advertiser_links",
}
TRANSIENT_SOURCES = {
    "forbidden",
    "source_scan_pending",
    "quotaExceeded",
    "dailyLimitExceeded",
    "network_error",
    "temporary_api_error",
    "circuit_open",
    "budget_exhausted",
}


def description_evidence(record):
    """명시적 고지가 있는 보존 원문은 댓글 보강과 독립적으로 검증할 수 있다."""
    text = record.get("description", "")
    return bool(
        PAID_DISCLOSURE.search(text)
        or re.search(r"추천|구매|구입|가입|할인|혜택|쿠폰|프로모션|https?://", text, re.I)
        or title_evidence(record)
    )


def description_basis(record):
    # 확인 시각은 새 분석/공개 기회가 아니다. 원문이 바뀐 경우만 다시 선택한다.
    return fingerprint(
        [record.get(k) for k in ("video_id", "channel_id", "title", "description")] + [MODEL]
    )


def relation_retention_days(record):
    try:
        dates = [datetime.fromisoformat(record["fetched_at"])]
        dates.extend(
            datetime.fromisoformat(s["checked_at"]) for s in record.get("supplemental_sources", [])
        )
        return max(0, min(30, (min(dates) + timedelta(days=30) - utcnow()).total_seconds() / 86400))
    except (KeyError, TypeError, ValueError):
        return 0


def analysis_fingerprint(record, version):
    return fingerprint(
        [
            record.get("video_id"),
            record.get("channel_id"),
            record.get("title"),
            record.get("description"),
            [
                {k: v for k, v in s.items() if k not in {"checked_at", "text_offset"}}
                for s in record.get("supplemental_sources", [])
            ],
            MODEL,
            version,
        ]
    )


def valid_sources(record, sources):
    proposed = {**record, "supplemental_sources": sources}
    return [
        source
        for i, source in enumerate(sources)
        if youtube_source(proposed, f"creator_comment:{i}")
    ]


def cached_comments(record, cache, fetch, blocked_reason="", *, expanded=False, source_version=0):
    key = "comments:" + record["video_id"]
    previous = cache.get(key) or {}
    previous_sources = valid_sources(record, previous.get("sources", []))
    if (
        previous
        and datetime.fromisoformat(previous["next_at"]) > utcnow()
        and (not expanded or previous.get("expanded"))
        and (not source_version or previous.get("source_version") == source_version)
    ):
        return previous_sources, previous.get("errors", []), previous["next_at"]
    if blocked_reason:
        # YouTube가 막혀도 확보한 원문으로 판정한다. 기존 댓글/시각을 지우거나 갱신하지 않는다.
        sources = previous_sources or valid_sources(record, record.get("supplemental_sources", []))
        return sources, [blocked_reason], (utcnow() + timedelta(hours=1)).isoformat()
    sources, errors = fetch()
    sources = valid_sources(record, sources)
    if set(errors) & TRANSIENT_SOURCES and previous_sources:
        preserved = {fingerprint([s.get("comment_id"), s.get("text")]): s for s in previous_sources}
        for source in sources:
            preserved.setdefault(
                fingerprint([source.get("comment_id"), source.get("text")]), source
            )
        sources = list(preserved.values())
    delay = (
        timedelta(0)
        if "source_scan_pending" in errors
        else timedelta(minutes=15)
        if set(errors) & TRANSIENT_SOURCES
        else timedelta(days=1)
    )
    next_at = (utcnow() + delay).isoformat()
    pause = (
        cache.get("youtube-pause:other")
        if set(errors) & {"quotaExceeded", "dailyLimitExceeded"}
        else None
    )
    if pause:
        next_at = min(next_at, pause["retry_at"])
    if "budget_exhausted" in errors:
        pause = cache.get("youtube-budget-pause:other") or cache.get(
            "youtube-budget-pause:comments"
        )
        if pause:
            next_at = pause["retry_at"]
    value = {
        "sources": sources,
        "errors": errors,
        "next_at": next_at,
        "expanded": expanded,
        "source_version": source_version,
    }
    # 만료 뒤 일시 실패의 fallback도 원래 댓글 확인 기한 내에서만 사용할 수 있다.
    cache.set(key, value, days=relation_retention_days({**record, "supplemental_sources": sources}))
    return sources, errors, next_at


def canonical_sources(record):
    original = record.get("supplemental_sources", [])
    ordered = sorted(
        enumerate(original),
        key=lambda p: (
            p[1].get("comment_id", ""),
            fingerprint({k: v for k, v in p[1].items() if k not in {"checked_at", "text_offset"}}),
        ),
    )
    record["supplemental_sources"] = [s for _, s in ordered]
    return {
        f"creator_comment:{old}": f"creator_comment:{new}" for new, (old, _) in enumerate(ordered)
    }


def revalidate(record, analyzed, remap=None, link_remap=None):
    value = copy.deepcopy(analyzed)
    for item in value["advertisers"]:
        if link_remap is not None:
            item["link_indexes"] = [link_remap[i] for i in item["link_indexes"]]
        for source in [item, *item.get("aliases", [])]:
            if remap:
                source["source_field"] = remap.get(
                    source.get("source_field"), source.get("source_field")
                )
    value["advertisers"] = validate_video_advertisers(record, value["advertisers"])
    return value


def completed_result(record, cache, store, version):
    """원장과 유효 결과가 완료된 지문은 댓글 표본·보정에 다시 넣지 않는다."""
    current = copy.deepcopy(record)
    canonical_sources(current)
    key = analysis_fingerprint(current, version)
    state = {**(cache.get("analysis-state:" + key) or {}), **CallLedger(store).state(key)}
    if state.get("repair_pending") or state.get("batch_pending"):
        return None
    value = (
        state.get("repair_result") or state.get("initial_result") or cache.get("advertisers:" + key)
    )
    if value is None:
        return None
    from automation.collector.candidate_recovery import recovery_reason

    if recovery_reason(current, {**state, "initial_result": value}, {"target_language": "all"}):
        return None
    try:
        return revalidate(current, value)
    except (KeyError, TypeError, ValueError):
        return None


def preserve_verified(previous_record, record, previous, current):
    """추가 댓글 재판정도 같은 원문에서 유효한 이전 관계를 보존한다."""
    remap = {}
    for index, source in enumerate(previous_record.get("supplemental_sources", [])):
        for new_index, new_source in enumerate(record.get("supplemental_sources", [])):
            if source.get("comment_id") == new_source.get("comment_id") and source.get(
                "text"
            ) == new_source.get("text"):
                remap[f"creator_comment:{index}"] = f"creator_comment:{new_index}"
                break
    old_links, new_links = extract_source_links(previous_record), extract_source_links(record)
    link_remap = {}
    for index, link in enumerate(old_links):
        for new_index, new_link in enumerate(new_links):
            if (
                link["url"] == new_link["url"]
                and remap.get(link["source_field"], link["source_field"])
                == new_link["source_field"]
            ):
                link_remap[index] = new_index
                break
    retained = []
    for item in previous["advertisers"]:
        field = item["source_field"]
        if youtube_source(previous_record, field) != youtube_source(
            record, remap.get(field, field)
        ):
            continue
        try:
            retained.extend(
                revalidate(record, {"advertisers": [item]}, remap, link_remap)["advertisers"]
            )
        except (KeyError, TypeError, ValueError):
            continue
    merged = {}
    for item in [*retained, *current["advertisers"]]:
        merged.setdefault(
            fingerprint([item["name"], item["source_field"], item["link_indexes"]]), item
        )
    value = copy.deepcopy(current)
    value["advertisers"] = list(merged.values())[:50]
    return value


def evaluate(record, page, llm, cache, store, stats, version):
    """단일 요청 호출자의 기존 인터페이스를 유지한다."""
    steps = evaluate_steps(record, page, llm, cache, store, stats, version)
    try:
        request = next(steps)
        llm.context = request["context"]
        try:
            value = (
                llm.advertisers(request["record"], feedback=request["feedback"])
                if request["feedback"] is not None
                else llm.advertisers(request["record"])
            )
        except LLMError as exc:
            return steps.throw(exc)
        return steps.send(value)
    except StopIteration as done:
        return done.value


def evaluate_steps(record, page, llm, cache, store, stats, version):
    """반환값은 정상/부분 판정, 다음 보정 시각. 전송 영수증은 worker가 책임진다."""
    old_key = analysis_fingerprint(record, version)
    old_links = extract_source_links(record)
    remap = canonical_sources(record)
    key = analysis_fingerprint(record, version)
    new_links = extract_source_links(record)
    link_remap = {
        i: next(
            j
            for j, current in enumerate(new_links)
            if current["url"] == link["url"]
            and current["source_field"] == remap.get(link["source_field"], link["source_field"])
        )
        for i, link in enumerate(old_links)
    }
    state_key = "analysis-state:" + key
    ledger = CallLedger(store)
    state = {**(cache.get(state_key) or {}), **ledger.state(key)}
    legacy = cache.get("advertisers:" + key) or cache.get("advertisers:" + old_key)
    if not state and legacy is not None:
        try:
            value = revalidate(
                record,
                legacy,
                remap if old_key != key and not cache.get("advertisers:" + key) else None,
                link_remap if old_key != key and not cache.get("advertisers:" + key) else None,
            )
        except (ValueError, KeyError, TypeError):
            value = None
        if value is not None:
            state.update(initial_result=value, initial_completed=True, repair_pending=False)
    if page.get("analysis_fingerprint") and page["analysis_fingerprint"] != key:
        page.pop("validation_feedback", None)
    page["analysis_fingerprint"] = key
    if not state and page.get("validation_feedback"):
        state = {"legacy_attempts_unknown": True, "repair_pending": True}
    existing = state.get("repair_result") or state.get("initial_result")
    from automation.collector.candidate_recovery import hashtag_rejection

    suspicious_empty = (
        existing is not None
        and not existing.get("advertisers")
        and (ledger.dispatches(key) > 0 or legacy is not None)
        and (PAID_DISCLOSURE.search(record.get("description", "")) or title_evidence(record))
    )
    # 같은 지문·원장을 이어서 한 번만 복구한다. 정상·Batch·실패/미확인 호출은 건드리지 않는다.
    recoverable_hashtag = existing is not None and hashtag_rejection(record, existing)
    if (
        (suspicious_empty and not state.get("repair_completed") or recoverable_hashtag)
        and not state.get("recovery_attempted")
        and not state.get("terminal_reason")
        and not state.get("batch_pending")
    ):
        state.update(repair_pending=True, recovery_attempted=True)
    if existing is None and (
        state.get("repair_completed")
        or state.get("initial_completed")
        and not state.get("repair_pending")
    ):
        state["terminal_reason"] = "analysis_result_expired"

    def save_state():
        ledger.save_state(key, state)
        cache.set(state_key, state, days=relation_retention_days(record))

    if existing is not None and not state.get("repair_pending"):
        try:
            existing = revalidate(record, existing)
        except (ValueError, TypeError, KeyError):
            state.update(terminal_reason="invalid_cached_source", repair_pending=False)
            return {
                "advertisers": [],
                "diagnostics": {"rejected_count": 1, "rejected_reasons": ["invalid_cached_source"]},
            }, None
        stats["llm_cache_hits"] = stats.get("llm_cache_hits", 0) + 1
        state["repair_result" if state.get("repair_result") else "initial_result"] = existing
        save_state()
        cache.set("advertisers:" + key, existing, days=relation_retention_days(record))
        return existing, None
    dispatches = ledger.dispatches(key)
    purpose = "repair" if state.get("repair_pending") else "initial"
    staged = cache.get("llm-outcome:" + key)
    if staged and staged.get("purpose") != purpose:
        staged = None
    if state.get("batch_pending") and not staged:
        raise LLMError("llm_batch_pending")
    if not staged and (state.get("terminal_reason") or dispatches >= MAX_DISPATCHES):
        state.update(
            terminal_reason=state.get("terminal_reason") or "llm_attempt_limit",
            repair_pending=False,
            dispatch_attempts=dispatches,
        )
        value = existing or {
            "advertisers": [],
            "diagnostics": {"rejected_count": 1, "rejected_reasons": [state["terminal_reason"]]},
        }
        stats["analysis_limited"] = stats.get("analysis_limited", 0) + 1
        save_state()
        return value, None
    context = {
        "fingerprint": key,
        "purpose": purpose,
        "attempt": dispatches + 1,
        "job_id": getattr(llm, "job_id", None),
    }
    if staged:
        context.update(staged["context"])
    state["repair_attempted"] = purpose == "repair" or state.get("repair_attempted", False)
    save_state()
    feedback = page.get("validation_feedback") or {
        "rejected_reasons": (existing or {}).get("diagnostics", {}).get("rejected_reasons", []),
        "instruction": "이전 판정의 잘못된 이름·별칭·상품·링크 선택을 현재 원문 구간에서 다시 선택한다. 확인할 수 없으면 빈 값으로 둔다.",
    }
    try:
        value = yield {
            "record": copy.deepcopy(record),
            "feedback": feedback if purpose == "repair" else None,
            "context": context,
        }
    except LLMError as exc:
        if str(exc) == "llm_output_incomplete":
            state["repair_pending"] = True
            page["validation_feedback"] = {**feedback, **exc.feedback}
        state["dispatch_attempts"] = ledger.dispatches(key)
        if not exc.provider_limited:
            state["failure_attempts"] = state.get("failure_attempts", 0) + 1
        terminal = (
            str(exc) in {"llm_input_too_large", "llm_attempt_limit", "llm_outcome_unknown"}
            or state.get("failure_attempts", 0) >= 3
            or state["dispatch_attempts"] >= MAX_DISPATCHES
            or state.get("legacy_attempts_unknown")
            and state["dispatch_attempts"] > dispatches
        )
        if terminal and str(exc) not in {
            "llm_auth_failed",
            "llm_model_unavailable",
            "llm_not_configured",
        }:
            state.update(terminal_reason=str(exc), repair_pending=False)
        save_state()
        if terminal and not exc.provider_limited and state.get("terminal_reason"):
            return existing or {
                "advertisers": [],
                "diagnostics": {"rejected_count": 1, "rejected_reasons": [str(exc)]},
            }, None
        raise
    # 실패한 보정에서 정상 관계가 사라지지 않도록 검증된 첫 결과를 합친다.
    if relation_retention_days(record) <= 0:
        raise LLMError("expired_source")
    if purpose == "repair" and existing:
        value = copy.deepcopy(value)

        # 기존에 검증한 관계를 우선 보존한다. 같은 출처·이름·링크 범위는 중복하지 않는다.
        def identity(item):
            return fingerprint(
                [item.get("name"), item.get("source_field"), item.get("link_indexes", [])]
            )

        merged = {identity(a): a for a in existing["advertisers"]}
        for item in value["advertisers"]:
            merged.setdefault(identity(item), item)
        value["advertisers"] = list(merged.values())[:50]
        if len(merged) > 50:
            value["diagnostics"] = {
                "rejected_count": 1,
                "rejected_reasons": ["too_many_advertisers"],
            }
    state[purpose + "_result"] = value
    state[purpose + "_completed"] = True
    reasons = set(value.get("diagnostics", {}).get("rejected_reasons", []))
    rejected = value.get("diagnostics", {}).get("rejected_count", 0)
    state["repair_pending"] = bool(
        purpose == "initial"
        and (
            rejected
            and (not reasons or reasons - MINOR_REJECTIONS)
            or not value["advertisers"]
            and ledger.dispatches(key) > 0
            and (PAID_DISCLOSURE.search(record.get("description", "")) or title_evidence(record))
        )
    )
    if state["repair_pending"] and not value["advertisers"]:
        state["recovery_attempted"] = True
    state["dispatch_attempts"] = ledger.dispatches(key)
    save_state()
    cache.set("advertisers:" + key, value, days=relation_retention_days(record))
    return value, (utcnow() + timedelta(minutes=5)).isoformat() if state["repair_pending"] else None
