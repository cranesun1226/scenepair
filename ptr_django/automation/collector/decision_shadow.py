"""같은 원문으로 기존 방식과 Decisions를 비교하는 독립 CLI. 서비스 DB·공개 접근 없음."""

import argparse
import hashlib
import json
import os
import re
from datetime import datetime, timedelta
from pathlib import Path

from automation.automatic_contract import MODEL, fingerprint
from automation.collector.automatic_llm import LLMError, ResearchLLM
from automation.collector.automatic_worker import AutomaticCache
from automation.collector.decision_llm import MODEL as DECISION_MODEL
from automation.collector.decision_llm import DecisionLLM
from automation.collector.decision_review import review_decisions
from automation.collector.research_store import Store, utcnow
from automation.collector.transcript_source import (
    CachedTranscript,
    TranscriptUnavailable,
    fetch_free_transcript,
)
from automation.collector.video_evidence_link import review_links
from automation.video_evidence import retrieve_evidence

VERSION = 1


def algorithm_fingerprint():
    import automation.automatic_contract
    import automation.collector.automatic_llm
    import automation.collector.decision_llm
    import automation.collector.decision_review
    import automation.collector.target_identity
    import automation.collector.video_evidence_link
    import automation.ppl_policy
    import automation.video_evidence

    modules = [
        automation.automatic_contract,
        automation.ppl_policy,
        automation.video_evidence,
        automation.collector.decision_review,
        automation.collector.target_identity,
        automation.collector.decision_llm,
        automation.collector.automatic_llm,
        automation.collector.video_evidence_link,
    ]
    return fingerprint(
        [
            VERSION,
            MODEL,
            DECISION_MODEL,
            hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            *[hashlib.sha256(Path(module.__file__).read_bytes()).hexdigest() for module in modules],
        ]
    )


def private_write(path, value):
    descriptor = os.open(
        str(path) + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600
    )
    with os.fdopen(descriptor, "w") as output:
        os.fchmod(output.fileno(), 0o600)
        json.dump(value, output, ensure_ascii=False, indent=2, allow_nan=False)
        output.flush()
        os.fsync(output.fileno())
    os.replace(str(path) + ".tmp", path)


def output_directory(path):
    path = path.resolve()
    if any((parent / ".git").exists() for parent in (path, *path.parents)):
        raise ValueError("output_must_be_outside_repository")
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(path, 0o700)
    return path


def load_records(path):
    if path.stat().st_size > 5000000:
        raise ValueError("sample_too_large")
    data = json.loads(path.read_text())
    rows = data.get("records") if isinstance(data, dict) else data
    if not isinstance(rows, list) or not 1 <= len(rows) <= 100:
        raise ValueError("invalid_sample_size")
    seen = set()
    for row in rows:
        video_id = row.get("video_id")
        if (
            not isinstance(video_id, str)
            or not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id)
            or video_id in seen
        ):
            raise ValueError("invalid_sample_video")
        seen.add(video_id)
        for field, size in (("title", 1000), ("description", 16000)):
            if not isinstance(row.get(field, ""), str) or len(row.get(field, "")) > size:
                raise ValueError("invalid_sample_text")
        fetched = datetime.fromisoformat(row["fetched_at"])
        if fetched.tzinfo is None or not utcnow() - timedelta(
            days=30
        ) < fetched <= utcnow() + timedelta(minutes=5):
            raise ValueError("expired_sample_source")
    return rows


def incomplete(result):
    return bool(
        result.get("error")
        or result.get("classification_failed")
        or result.get("verification_failed")
        or (result.get("fallback_review") or {}).get("verification_failed")
    )


def advertising_names(result):
    if not result or incomplete(result):
        return None
    findings = list(result.get("findings", []))
    if result.get("fallback_review"):
        findings.extend(result["fallback_review"].get("findings", []))
    return sorted({item["brand"] for item in findings if item.get("relation") == "ADVERTISEMENT"})


def summarize(rows):
    summary = {
        "videos": len(rows),
        "both_complete": 0,
        "disagreements": 0,
        "stage_failures": 0,
        "transcript_success": 0,
        "transcript_missing": 0,
        "baseline_advertiser_links": 0,
        "decisions_advertiser_links": 0,
        "human_qa": "UNREVIEWED",
        "accuracy": "NOT_MEASURED",
        "target_identity_failures": 0,
        "baseline_entity_links": 0,
        "decisions_entity_links": 0,
        "usage": {},
    }
    for row in rows:
        summary[
            "transcript_success"
            if row["collection"]["state"] == "SUCCESS"
            else "transcript_missing"
        ] += 1
        names = [
            advertising_names(row.get(stage, {}).get("result"))
            for stage in ("baseline", "decisions")
        ]
        if all(value is not None for value in names):
            summary["both_complete"] += 1
            summary["disagreements"] += names[0] != names[1]
            summary["baseline_advertiser_links"] += len(names[0])
            summary["decisions_advertiser_links"] += len(names[1])
        for stage in ("baseline", "decisions"):
            item = row.get(stage, {})
            identity_result = item.get("result", {})
            summary["target_identity_failures"] += bool(
                identity_result.get("target_identity_failed")
            )
            summary[stage + "_entity_links"] += len(identity_result.get("target_groups", []))
            summary["stage_failures"] += item.get("state") != "COMPLETE" or bool(
                item.get("result", {}).get("classification_failed")
            )
            for call in item.get("calls", []):
                label = stage + ":" + call["api"]
                usage = summary["usage"].setdefault(
                    label,
                    {
                        "requests": 0,
                        "input_tokens": 0,
                        "output_tokens": 0,
                        "estimated_base_cost_usd": 0,
                        "seconds": 0,
                        "failed_requests": 0,
                    },
                )
                usage["requests"] += 1
                usage["failed_requests"] += call["status"] != "COMPLETE"
                for key in ("input_tokens", "output_tokens"):
                    usage[key] += call.get("usage", {}).get(key, 0)
                token_usage = call.get("usage", {})
                input_tokens = token_usage.get("input_tokens", 0)
                output_tokens = token_usage.get("output_tokens", 0)
                if call["api"] == "decisions":
                    cost = input_tokens * 0.1 / 1000000
                else:
                    cached = token_usage.get("input_tokens_details", {}).get("cached_tokens", 0)
                    cost = (
                        (input_tokens - cached) * 0.1 + cached * 0.01 + output_tokens * 0.5
                    ) / 1000000
                usage["estimated_base_cost_usd"] = round(
                    usage.get("estimated_base_cost_usd", 0) + cost, 6
                )
                usage["seconds"] = round(usage["seconds"] + call.get("seconds", 0), 3)
    decision_tokens = summary["usage"].get("decisions:decisions", {}).get("input_tokens", 0)
    summary["decisions_base_cost_usd"] = round(decision_tokens * 0.1 / 1000000, 6)
    summary["cost_note"] = (
        "GPT-6 Luna standard base token estimate (2026-10-08): Responses input .10/cached .01/output .50 per 1M; Decisions input .10 only. Unknown/failed usage, cache writes, regional and long-context premiums excluded. Not billed total."
    )
    return summary


def evaluate(
    rows,
    directory,
    responses,
    decisions,
    cache,
    transcript_fetch=None,
    transcript_directory=None,
    retry_failed=False,
    on_progress=None,
    organize=False,
):
    results = []
    algorithm = (
        fingerprint([algorithm_fingerprint(), "target_identity_v1"])
        if organize
        else algorithm_fingerprint()
    )
    export_expiry = min(
        datetime.fromisoformat(row["fetched_at"]) + timedelta(days=30) for row in rows
    )
    for record in rows:
        source = None
        collection = {"state": "NOT_REQUESTED"}
        if transcript_directory:
            path = transcript_directory / (record["video_id"] + ".json")
            if path.exists():
                if path.stat().st_size > 1000000:
                    raise ValueError("transcript_too_large")
                source = json.loads(path.read_text())
                collection = {"state": "SUCCESS", "cache_hit": True}
        if source is None and transcript_fetch:
            try:
                source = transcript_fetch(record)
            except TranscriptUnavailable:
                collection = transcript_fetch.last_status
            else:
                collection = transcript_fetch.last_status
        transcript = ""
        if source is not None:
            if source.get("video_id") != record["video_id"] or source.get("provider") not in {
                "youtube_native",
                "supadata_native",
                "native_export",
            }:
                raise ValueError("invalid_transcript_source")
            checked = datetime.fromisoformat(source["checked_at"])
            if checked.tzinfo is None or not utcnow() - timedelta(
                days=30
            ) < checked <= utcnow() + timedelta(minutes=5):
                raise ValueError("expired_transcript_source")
            transcript = source["text"]
        bundle = retrieve_evidence(record, transcript)
        identity = fingerprint([algorithm, record, transcript])
        retention = max(
            0,
            min(
                30,
                (
                    datetime.fromisoformat(record["fetched_at"]) + timedelta(days=30) - utcnow()
                ).total_seconds()
                / 86400,
            ),
        )
        row = {
            "video_id": record["video_id"],
            "input_fingerprint": identity,
            "collection": collection,
            "human_qa": "UNREVIEWED",
            "shadow_only": True,
        }
        snapshot = directory / (record["video_id"] + "-input.json")
        private_write(
            snapshot, {"input_fingerprint": identity, "record": record, "transcript_source": source}
        )
        cache.store.register_export(snapshot, (utcnow() + timedelta(days=retention)).isoformat())
        for stage in ("baseline", "decisions"):
            key = "decision-shadow:" + identity + ":" + stage
            saved = cache.get(key)
            if saved and (saved["state"] == "COMPLETE" or not retry_failed):
                row[stage] = saved
                continue
            previous_calls = saved.get("calls", []) if saved else []
            previous_attempts = saved.get("attempts", []) if saved else []
            if saved and not previous_attempts:
                previous_attempts = [{"state": saved["state"], "calls": previous_calls}]
            cache.set(
                key,
                {
                    "state": "IN_FLIGHT",
                    "result": {"error": "interrupted_request_unknown"},
                    "calls": previous_calls,
                    "attempts": previous_attempts,
                },
                days=retention,
            )
            start_responses, start_decisions = len(responses.calls), len(decisions.calls)
            try:
                result = (
                    review_links(responses, bundle)
                    if stage == "baseline"
                    else review_decisions(responses, decisions, record, transcript)
                )
                if organize and not incomplete(result):
                    from automation.collector.target_identity import organize_targets

                    result = organize_targets(responses, bundle, result)
                saved = {
                    "state": "FAILED" if incomplete(result) else "COMPLETE",
                    "result": result,
                }
            except LLMError as exc:
                saved = {"state": "FAILED", "result": {"error": str(exc)}}
            except (ValueError, KeyError, TypeError):
                saved = {"state": "FAILED", "result": {"error": "invalid_source_or_result"}}
            new_calls = responses.calls[start_responses:] + decisions.calls[start_decisions:]
            saved["calls"] = previous_calls + new_calls
            saved["attempts"] = previous_attempts + [{"state": saved["state"], "calls": new_calls}]
            cache.set(key, saved, days=retention)
            row[stage] = saved
        names = [advertising_names(row[stage]["result"]) for stage in ("baseline", "decisions")]
        row["comparison"] = {
            "baseline_brands": names[0],
            "decisions_brands": names[1],
            "disagreement": names[0] != names[1] if all(n is not None for n in names) else None,
        }
        results.append(row)
        output = directory / "comparison.json"
        private_write(
            output,
            {"algorithm_fingerprint": algorithm, "results": results, "summary": summarize(results)},
        )
        cache.store.register_export(output, export_expiry.isoformat())
        if on_progress:
            on_progress(len(results), row)
    return results


def main():
    parser = argparse.ArgumentParser(
        description="Same-input Decisions shadow comparison; no company publication"
    )
    parser.add_argument("sample", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--transcripts", type=Path)
    parser.add_argument("--collect-transcripts", action="store_true")
    parser.add_argument("--organize-targets", action="store_true")
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Make real paid LLM calls; default only prepares a plan",
    )
    parser.add_argument(
        "--retry-failed",
        action="store_true",
        help="Explicitly retry failed/unknown stages; may repeat charges",
    )
    parser.add_argument("--max-llm-calls", type=int, default=1000)
    parser.add_argument("--max-transcript-calls", type=int, default=100)
    args = parser.parse_args()
    if not 1 <= args.max_llm_calls <= 2000 or not 0 <= args.max_transcript_calls <= 100:
        parser.error("invalid_call_limits")
    rows = load_records(args.sample)
    directory = output_directory(args.output)
    private_write(
        directory / "plan.json",
        {
            "sample_fingerprint": fingerprint(rows),
            "algorithm_fingerprint": fingerprint([algorithm_fingerprint(), "target_identity_v1"])
            if args.organize_targets
            else algorithm_fingerprint(),
            "organize_targets": args.organize_targets,
            "videos": len(rows),
            "execute": args.execute,
            "shadow_only": True,
            "max_llm_calls": args.max_llm_calls,
            "max_transcript_calls": args.max_transcript_calls,
            "models": {"responses": MODEL, "decisions": DECISION_MODEL},
            "human_qa": "UNREVIEWED",
        },
    )
    if not args.execute:
        print("PLAN_READY", len(rows))
        return
    if os.getenv("RESEARCH_LLM_APPROVED", "false").lower() != "true":
        raise ValueError("llm_policy_not_approved")
    key = os.getenv("RESEARCH_OPENAI_API_KEY", "")
    if not key:
        raise ValueError("llm_not_configured")
    with Store(directory) as store, store.locked():
        cache = AutomaticCache(store)
        budget_key = "shadow-budget:" + fingerprint(rows)
        budget = cache.get(budget_key) or {"llm": 0, "transcripts": 0}

        def reserve(search=False):
            if search or budget["llm"] >= args.max_llm_calls:
                raise LLMError("shadow_budget_exceeded")
            budget["llm"] += 1
            cache.set(budget_key, budget, days=30)

        def reserve_transcript():
            if budget["transcripts"] >= args.max_transcript_calls:
                raise TranscriptUnavailable("transcript_budget_exceeded")
            budget["transcripts"] += 1
            cache.set(budget_key, budget, days=30)

        responses, decisions = ResearchLLM(key, reserve), DecisionLLM(key, reserve)
        fetch = (
            CachedTranscript(cache, lambda row: fetch_free_transcript(row, reserve_transcript))
            if args.collect_transcripts
            else None
        )
        try:
            results = evaluate(
                rows,
                directory,
                responses,
                decisions,
                cache,
                fetch,
                args.transcripts,
                args.retry_failed,
                lambda count, row: print(
                    "PROGRESS",
                    count,
                    row["baseline"]["state"],
                    row["decisions"]["state"],
                    flush=True,
                ),
                organize=args.organize_targets,
            )
            print("COMPARISON_SAVED", len(results))
        finally:
            responses.client.close()
            decisions.client.close()


if __name__ == "__main__":
    main()
