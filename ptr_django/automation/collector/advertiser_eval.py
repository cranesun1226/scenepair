"""Source-only advertiser judgement eval. Grade frozen outputs offline by default.

Annotations are supplied independently from model predictions. Nothing is published.
"""

import argparse
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from automation.automatic_contract import MAX_CREATOR_SOURCES, canonical
from automation.collector.automatic_llm import LLMError
from automation.youtube_advertiser_contract import (
    PUBLIC_KINDS,
    URL_PATTERN,
    extract_source_links,
    name_in_text,
    safe_source_url,
    validate_video_advertisers,
    youtube_source,
)

PROVIDER_STOPS = {
    "llm_auth_failed",
    "llm_model_unavailable",
    "llm_not_configured",
    "llm_rate_limited",
    "llm_quota_exceeded",
}
MAX_INPUT_BYTES = 8 * 1024 * 1024


def _name(value):
    return isinstance(value, str) and 0 < len(value.strip()) <= 120


def _record_sources(record):
    if (
        not isinstance(record, dict)
        or not isinstance(record.get("video_id"), str)
        or not re.fullmatch(r"[A-Za-z0-9_-]{11}", record["video_id"])
        or not _name(record.get("channel_id"))
        or not isinstance(record.get("description", ""), str)
        or len(record.get("description", "")) > 5000
        or not isinstance(record.get("title", ""), str)
    ):
        raise ValueError("invalid_eval_record")
    try:
        fetched = datetime.fromisoformat(record["fetched_at"])
        now = datetime.now(timezone.utc)
        if fetched.tzinfo is None or not now - timedelta(days=30) < fetched <= now + timedelta(
            minutes=5
        ):
            raise ValueError
    except (KeyError, TypeError, ValueError):
        raise ValueError("invalid_eval_record_time") from None
    supplemental = record.get("supplemental_sources", [])
    if not isinstance(supplemental, list) or len(supplemental) > MAX_CREATOR_SOURCES:
        raise ValueError("invalid_eval_record_sources")
    fields = ["description"]
    for index, source in enumerate(supplemental):
        field = f"creator_comment:{index}"
        if (
            not isinstance(source, dict)
            or source.get("kind") != "creator_comment"
            or not youtube_source(record, field)
        ):
            raise ValueError("invalid_eval_record_sources")
        fields.append(field)
    sources = [youtube_source(record, field) or "" for field in fields]
    if not any(text.strip() for text in sources):
        raise ValueError("invalid_eval_record_sources")
    return [URL_PATTERN.sub("", text) for text in sources]


def validate_cases(cases):
    """Reject malformed labels and ungrounded records before any provider call."""
    if not isinstance(cases, list) or not cases:
        raise ValueError("invalid_eval_cases")
    seen = set()
    for case in cases:
        if not isinstance(case, dict) or not _name(case.get("id")):
            raise ValueError("invalid_eval_case")
        if case["id"] in seen:
            raise ValueError("duplicate_eval_case")
        seen.add(case["id"])
        if "category" in case and not _name(case["category"]):
            raise ValueError("invalid_eval_annotations")
        sources = _record_sources(case.get("record"))

        def grounded(name):
            return _name(name) and any(name_in_text(name, source) for source in sources)

        expected = case.get("expected_public")
        if (
            not isinstance(expected, list)
            or any(not grounded(name) for name in expected)
            or len({canonical(name) for name in expected}) != len(expected)
        ):
            raise ValueError("invalid_eval_annotations")
        for field in ("expected_aliases", "forbidden_aliases", "expected_links", "forbidden_links"):
            values = case.get(field, [])
            if not isinstance(values, list):
                raise ValueError("invalid_eval_annotations")
            for pair in values:
                if (
                    not isinstance(pair, list)
                    or len(pair) != 2
                    or not grounded(pair[0])
                    or field.startswith("expected_")
                    and canonical(pair[0]) not in {canonical(name) for name in expected}
                ):
                    raise ValueError("invalid_eval_annotations")
                if field.endswith("aliases"):
                    if not grounded(pair[1]):
                        raise ValueError("invalid_eval_annotations")
                else:
                    source_urls = {link["url"] for link in extract_source_links(case["record"])}
                    url = safe_source_url(pair[1])
                    if not url or url not in source_urls:
                        raise ValueError("invalid_eval_annotations")


def _artifact_root():
    source = Path(__file__).resolve()
    for parent in source.parents:
        if (parent / ".git").exists():
            # worktree의 .git 파일과 일반 checkout의 .git 디렉터리를 모두 보호한다.
            return parent
    if source.parent.name == "collector" and source.parent.parent.name == "automation":
        # 이미지에서는 /app/automation/collector에 설치되므로 /app만 실행 소스 범위다.
        return source.parent.parent.parent
    raise ValueError("eval_runtime_root_unavailable")


def _output_path(value):
    path = Path(value).expanduser().resolve()
    repository = _artifact_root()
    if path.is_relative_to(repository) or any(
        (parent / ".git").exists() for parent in path.parents
    ):
        raise ValueError("artifact_inside_repository")
    # lexists also rejects a broken symlink; it must never become a report destination.
    if os.path.lexists(Path(value).expanduser()):
        raise ValueError("artifact_exists")
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def _read_json(value):
    with Path(value).open("rb") as file:
        content = file.read(MAX_INPUT_BYTES + 1)
    if len(content) > MAX_INPUT_BYTES:
        raise ValueError("eval_input_too_large")
    try:
        return json.loads(content)
    except (ValueError, UnicodeError):
        raise ValueError("invalid_eval_json") from None


def grade(cases, predictions):
    """Measure advertiser recall, precision, affiliation, links, and unresolved cases separately."""
    validate_cases(cases)
    if not isinstance(predictions, dict):
        raise ValueError("invalid_eval_predictions")
    totals = {"expected": 0, "matched": 0, "predicted": 0, "cases": 0, "unresolved": 0}
    rows = []
    for case in cases:
        key = case["id"]
        expected = {canonical(name) for name in case["expected_public"]}
        response = predictions.get(key)
        error, items, normalization_reasons = "", [], []
        if not isinstance(response, dict) or response.get("error"):
            reason = response.get("error") if isinstance(response, dict) else None
            error = (
                reason
                if isinstance(reason, str) and reason in PROVIDER_STOPS
                else "model_unresolved"
            )
        else:
            try:
                items = validate_video_advertisers(
                    case["record"], response["advertisers"], diagnostics=normalization_reasons
                )
            except (ValueError, TypeError, KeyError, AttributeError):
                error = "invalid_source_grounding"
        public = [item for item in items if item["kind"] in PUBLIC_KINDS]
        predicted = {canonical(item["name"]) for item in public}
        aliases = {
            (canonical(item["name"]), canonical(alias["name"]))
            for item in public
            for alias in item["aliases"]
        }
        required = {(canonical(a), canonical(b)) for a, b in case.get("expected_aliases", [])}
        forbidden = {(canonical(a), canonical(b)) for a, b in case.get("forbidden_aliases", [])}
        actual_links = {
            (canonical(item["name"]), link["url"]) for item in public for link in item["links"]
        }
        expected_links = {
            (canonical(name), safe_source_url(url)) for name, url in case.get("expected_links", [])
        }
        forbidden_links = {
            (canonical(name), safe_source_url(url)) for name, url in case.get("forbidden_links", [])
        }
        missing = sorted(expected - predicted)
        extra = sorted(predicted - expected)
        missing_aliases = sorted(required - aliases)
        wrong_aliases = sorted(aliases & forbidden)
        missing_links = sorted(expected_links - actual_links)
        # Providing expected_links means a complete mapping, including an explicit empty mapping.
        wrong_links = sorted(
            (actual_links & forbidden_links)
            | (actual_links - expected_links if "expected_links" in case else set())
        )
        diagnostics = response.get("diagnostics", {}) if isinstance(response, dict) else {}
        if not isinstance(diagnostics, dict):
            error, diagnostics = "invalid_model_diagnostics", {}
        unresolved = bool(error or diagnostics.get("rejected_count") or normalization_reasons)
        rows.append(
            {
                "id": key,
                "category": case.get("category", "unspecified"),
                "error": error,
                "missing": missing,
                "extra": extra,
                "missing_aliases": missing_aliases,
                "wrong_aliases": wrong_aliases,
                "missing_links": missing_links,
                "wrong_links": wrong_links,
                "unresolved": unresolved,
                "passed": not any(
                    (
                        error,
                        missing,
                        extra,
                        missing_aliases,
                        wrong_aliases,
                        missing_links,
                        wrong_links,
                        unresolved,
                    )
                ),
            }
        )
        totals["cases"] += 1
        totals["expected"] += len(expected)
        totals["predicted"] += len(predicted)
        totals["matched"] += len(expected & predicted)
        totals["unresolved"] += unresolved
    return {
        "version": 2,
        "publish": False,
        **totals,
        "precision": totals["matched"] / totals["predicted"] if totals["predicted"] else None,
        "recall": totals["matched"] / totals["expected"] if totals["expected"] else None,
        "passed": sum(row["passed"] for row in rows),
        "results": rows,
    }


def run_model(cases, llm):
    """Use the production judge without YouTube discovery, company search, or service writes."""
    validate_cases(cases)
    predictions = {}
    stopped = ""
    for case in cases:
        if stopped:
            predictions[case["id"]] = {"error": stopped}
            continue
        try:
            predictions[case["id"]] = llm.advertisers(case["record"])
        except LLMError as exc:
            reason = str(exc)
            if reason in PROVIDER_STOPS:
                stopped = reason
            predictions[case["id"]] = {"error": stopped or "model_unresolved"}
        except Exception:
            # Provider bodies, URLs, auth, and source text never become eval error logs.
            predictions[case["id"]] = {"error": "model_unresolved"}
    return predictions


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", required=True, help="Independent annotated JSON case array")
    parser.add_argument("--predictions", help="Frozen judgement map; offline mode")
    parser.add_argument(
        "--output", required=True, help="New private artifact outside the repository"
    )
    parser.add_argument(
        "--execute", action="store_true", help="Explicitly call the configured GPT API"
    )
    args = parser.parse_args()
    if args.execute == bool(args.predictions):
        raise SystemExit("choose_frozen_predictions_or_execute")
    try:
        cases = _read_json(args.cases)
        validate_cases(cases)
        path = _output_path(args.output)
        if args.execute:
            key = os.environ.get("RESEARCH_OPENAI_API_KEY", "")
            if not key or os.environ.get("RESEARCH_LLM_APPROVED", "false").lower() != "true":
                raise SystemExit("configured_llm_required")
        else:
            predictions = _read_json(args.predictions)
            if not isinstance(predictions, dict):
                raise ValueError("invalid_eval_predictions")
        # Reserve a new private artifact before spending money. Exclusive creation prevents races.
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        with os.fdopen(os.open(path, flags, 0o600), "w") as output:
            calls = []
            if args.execute:
                from automation.collector.automatic_llm import ResearchLLM

                llm = ResearchLLM(key, lambda search: None)
                try:
                    predictions = run_model(cases, llm)
                    calls = llm.calls
                finally:
                    llm.client.close()
            report = grade(cases, predictions)
            report["execution"] = "GPT_API" if args.execute else "FROZEN_OUTPUTS"
            report["llm_calls"] = len(calls)
            report["llm_seconds"] = round(sum(call.get("seconds", 0) for call in calls), 3)
            report["input_tokens"] = sum(
                (call.get("usage") or {}).get("input_tokens", 0) for call in calls
            )
            report["output_tokens"] = sum(
                (call.get("usage") or {}).get("output_tokens", 0) for call in calls
            )
            json.dump(report, output, ensure_ascii=False, indent=2)
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    except OSError:
        raise SystemExit("eval_artifact_unavailable") from None
    print(json.dumps({k: v for k, v in report.items() if k != "results"}))
    if report["passed"] != report["cases"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
