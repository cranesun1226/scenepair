"""호출별 비밀값 없는 비용 원장. 요청 전에 기록하고 usage 미확인을 0으로 바꾸지 않는다."""

import json
import re
from decimal import Decimal

from automation.collector.automatic_llm import LLMError
from automation.collector.research_store import stamp

MAX_DISPATCHES = 3
TOKEN_FIELDS = {
    "input_tokens": "llm_input_tokens",
    "output_tokens": "llm_output_tokens",
    "cached_tokens": "llm_cached_tokens",
    "cache_write_tokens": "llm_cache_write_tokens",
    "reasoning_tokens": "llm_reasoning_tokens",
}


def identifier(value):
    return (
        value
        if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_.:/-]{1,240}", value)
        else None
    )


def clean_measurement(value):
    cleaned = {
        name: identifier(value.get(name))
        for name in (
            "call_id",
            "fingerprint",
            "model",
            "returned_model",
            "purpose",
            "status",
            "response_id",
            "request_id",
            "response_status",
            "incomplete_reason",
            "service_tier",
            "job_id",
            "processing_mode",
            "reasoning_effort",
            "source_format",
        )
    }
    cleaned["executed"] = value.get("executed") if type(value.get("executed")) is bool else None
    for name in ("attempt", "http_status", "requested_output_tokens"):
        number = value.get(name)
        cleaned[name] = number if type(number) is int and number >= 0 else None
    seconds = value.get("seconds")
    cleaned["seconds"] = seconds if type(seconds) in (float, int) and 0 <= seconds < 86400 else None
    cleaned["rate_limits"] = (
        {
            name: number
            for name, number in (value.get("rate_limits") or {}).items()
            if name
            in {
                "limit-requests",
                "remaining-requests",
                "limit-tokens",
                "remaining-tokens",
                "reset-requests",
                "reset-tokens",
            }
            and type(number) in (int, float)
            and 0 <= number <= 10**12
        }
        if isinstance(value.get("rate_limits"), dict)
        else {}
    )
    usage = value.get("usage")
    usage = usage if isinstance(usage, dict) else {}
    details = usage.get("input_tokens_details")
    details = details if isinstance(details, dict) else {}
    output = usage.get("output_tokens_details")
    output = output if isinstance(output, dict) else {}
    for field in TOKEN_FIELDS:
        number = (
            details
            if field in {"cached_tokens", "cache_write_tokens"}
            else output
            if field == "reasoning_tokens"
            else usage
        ).get(field)
        cleaned[field] = number if type(number) is int and number >= 0 else None
    cleaned["usage_known"] = all(cleaned[k] is not None for k in ("input_tokens", "output_tokens"))
    return cleaned


class CallLedger:
    def __init__(self, store):
        self.db = store.connection

    def dispatches(self, fingerprint):
        row = self.db.execute(
            "SELECT dispatches FROM analysis_limits WHERE fingerprint=?", (fingerprint,)
        ).fetchone()
        if row:
            return row[0]
        return self.db.execute(
            "SELECT count(*) FROM llm_calls WHERE fingerprint=?", (fingerprint,)
        ).fetchone()[0]

    def state(self, fingerprint):
        row = self.db.execute(
            "SELECT payload FROM analysis_limits WHERE fingerprint=?", (fingerprint,)
        ).fetchone()
        return json.loads(row[0]) if row else {}

    def save_state(self, fingerprint, state):
        # 원문/판정 결과는 30일 캐시에만 둔다. 횟수와 종료 표식에는 원문이 없다.
        allowed = {
            "repair_attempted",
            "repair_pending",
            "terminal_reason",
            "legacy_attempts_unknown",
            "failure_attempts",
            "initial_completed",
            "repair_completed",
            "batch_pending",
            "recovery_attempted",
        }
        clean = {k: v for k, v in state.items() if k in allowed}
        count = self.dispatches(fingerprint)
        self.db.execute(
            "INSERT INTO analysis_limits VALUES (?,?,?) ON CONFLICT(fingerprint) DO UPDATE SET payload=excluded.payload",
            (fingerprint, count, json.dumps(clean)),
        )
        self.db.commit()

    def recover_started(self):
        """단일 저장소 잠금을 얻은 뒤만 호출한다. 응답 유실은 새 과금으로 재시도하지 않는다."""
        count = 0
        rows = self.db.execute(
            "SELECT payload FROM llm_calls WHERE json_extract(payload,'$.status')='STARTED'"
        ).fetchall()
        for (payload,) in rows:
            value = json.loads(payload)
            if (
                self.db.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='llm_batch_items'"
                ).fetchone()
                and self.db.execute(
                    "SELECT 1 FROM llm_batch_items WHERE id=?", (value["call_id"],)
                ).fetchone()
            ):
                continue
            staged = (
                self.db.execute(
                    "SELECT payload FROM automatic_cache WHERE key=? AND expires>?",
                    ("llm-outcome:" + value["fingerprint"], stamp()),
                ).fetchone()
                if self.db.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='automatic_cache'"
                ).fetchone()
                else None
            )
            if staged and json.loads(staged[0]).get("call_id") == value["call_id"]:
                continue
            value.update(status="UNKNOWN")
            self.finish(value)
            state = self.state(value["fingerprint"])
            state.update(terminal_reason="llm_outcome_unknown", repair_pending=False)
            self.save_state(value["fingerprint"], state)
            count += 1
        return count

    def start(self, measurement):
        value = clean_measurement(measurement)
        key = value["fingerprint"]
        if not key or not value["call_id"]:
            raise LLMError("invalid_call_context")
        with self.db:
            # 같은 call_id의 재관측은 이중 요청으로 집계하지 않는다.
            existing = self.db.execute(
                "SELECT 1 FROM llm_calls WHERE id=?", (value["call_id"],)
            ).fetchone()
            if existing:
                return
            if self.dispatches(key) >= MAX_DISPATCHES:
                raise LLMError("llm_attempt_limit")
            count = self.dispatches(key)
            self.db.execute(
                "INSERT INTO analysis_limits VALUES (?,?,?) ON CONFLICT(fingerprint) DO UPDATE SET dispatches=excluded.dispatches",
                (key, count + 1, "{}"),
            )
            value.update(status="STARTED", started_at=stamp(), usage_known=False)
            self.db.execute(
                "INSERT INTO llm_calls VALUES (?,?,?,?)",
                (value["call_id"], key, json.dumps(value), value["started_at"]),
            )

    def finish(self, measurement):
        value = clean_measurement(measurement)
        row = self.db.execute(
            "SELECT payload FROM llm_calls WHERE id=?", (value["call_id"],)
        ).fetchone()
        if not row:
            return False
        previous = json.loads(row[0])
        if previous.get("finished_at"):
            return False
        value.update(started_at=previous["started_at"], finished_at=stamp())
        value["pricing_context"] = (
            ("short" if value["input_tokens"] <= 272000 else "long")
            if value["input_tokens"] is not None
            else None
        )
        value["estimated_cost"] = estimated_cost(value, PRICE_BOOK)
        with self.db:
            self.db.execute(
                "UPDATE llm_calls SET payload=? WHERE id=?", (json.dumps(value), value["call_id"])
            )
            if value["executed"] is False:
                # 명시적으로 실행 전 거부된 요청은 유료 분석 재시도 기회를 소모하지 않는다.
                self.db.execute(
                    "UPDATE analysis_limits SET dispatches=max(0,dispatches-1) WHERE fingerprint=?",
                    (value["fingerprint"],),
                )
        return True

    def totals(self, *, since="", fingerprint=None):
        query = "SELECT payload FROM llm_calls WHERE started_at>=?"
        params = [since]
        if fingerprint is not None:
            query += " AND fingerprint=?"
            params.append(fingerprint)
        result = {
            "llm_calls": 0,
            "llm_failed_calls": 0,
            "llm_usage_unknown": 0,
            "llm_initial_calls": 0,
            "llm_repair_calls": 0,
        }
        for (payload,) in self.db.execute(query, params):
            value = json.loads(payload)
            result["llm_calls"] += 1
            result["llm_failed_calls"] += value["status"] not in {"COMPLETE", "STARTED"}
            result["llm_usage_unknown"] += not value["usage_known"]
            if value["purpose"] in {"initial", "repair"}:
                result["llm_" + value["purpose"] + "_calls"] += 1
            for field, counter in TOKEN_FIELDS.items():
                if value.get(field) is not None:
                    result[counter] = result.get(counter, 0) + value[field]
        return result

    def report(self, supply, *, since=""):
        """supply는 Django가 집계한 영수증 counts. 확인된 비용과 미확인 호출을 분리한다."""
        result = self.totals(since=since)
        by_purpose = {
            p: {"known_usd": Decimal(0), "cost_unknown_calls": 0} for p in ("initial", "repair")
        }
        for (payload,) in self.db.execute(
            "SELECT payload FROM llm_calls WHERE started_at>=?", (since,)
        ):
            value = json.loads(payload)
            group = by_purpose.get(value.get("purpose"))
            if group is None:
                continue
            cost = value.get("estimated_cost")
            if cost:
                group["known_usd"] += Decimal(cost["usd"])
            else:
                group["cost_unknown_calls"] += 1
        result["cost_by_purpose"] = {
            p: {**v, "known_usd": str(v["known_usd"])} for p, v in by_purpose.items()
        }
        denominator = supply.get("newly_public_videos", 0)
        result["supply"] = supply
        result["calls_per_new_public_video"] = (
            result["llm_calls"] / denominator if denominator else None
        )
        result["tokens_per_new_public_video"] = (
            (result.get("llm_input_tokens", 0) + result.get("llm_output_tokens", 0)) / denominator
            if denominator and not result["llm_usage_unknown"]
            else None
        )
        return result


def estimated_cost(measurement, prices):
    """명시한 모델·tier·context·기준일의 단가만 적용한다. 추론 토큰은 출력에 포함된다."""
    key = (
        measurement.get("returned_model"),
        measurement.get("service_tier"),
        measurement.get("pricing_context"),
    )
    rates = prices.get(key)
    fields = ("input_tokens", "output_tokens", "cached_tokens", "cache_write_tokens")
    if (
        not rates
        or not rates.get("as_of")
        or any(type(measurement.get(k)) is not int or measurement[k] < 0 for k in fields)
    ):
        return None
    ordinary = (
        measurement["input_tokens"]
        - measurement["cached_tokens"]
        - measurement["cache_write_tokens"]
    )
    if ordinary < 0:
        return None
    cost = sum(
        Decimal(str(rates[k])) * n
        for k, n in (
            ("input", ordinary),
            ("cached_input", measurement["cached_tokens"]),
            ("cache_write", measurement["cache_write_tokens"]),
            ("output", measurement["output_tokens"]),
        )
    ) / Decimal(1000000)
    factor = Decimal("0.5") if measurement.get("processing_mode") == "batch" else Decimal(1)
    return {"usd": str(cost * factor), "price_as_of": rates["as_of"], "multiplier": str(factor)}


# Official model prices verified 2026-10-10. Unknown snapshots/tiers are not guessed.
# https://developers.openai.com/api/docs/models/gpt-6-luna
PRICE_BOOK = {
    ("gpt-6-luna", tier, context): {
        "as_of": "2026-10-10",
        "input": Decimal("0.10") * input_factor * tier_factor,
        "cached_input": Decimal("0.01") * input_factor * tier_factor,
        "cache_write": Decimal("0.125") * input_factor * tier_factor,
        "output": Decimal("0.50") * output_factor * tier_factor,
    }
    for tier, tier_factor in (("default", 1), ("standard", 1), ("fast", 2))
    for context, input_factor, output_factor in (("short", 1, 1), ("long", 2, Decimal("1.5")))
}
