"""After a review, measure on-screen text duration for open clauses that require it, then re-judge them."""

import logging

from . import exposure, media, provider, spend
from .errors import ReviewError
from .provider import NUMBER, TEXT, obj
from .revision import label
from .storage import directory

logger = logging.getLogger(__name__)
OPEN = {"issue", "uncertain"}
MAX_CHECKS = 3
BOOLEAN = {"type": "boolean"}
STATE = {"type": "string", "enum": ["met", "issue", "uncertain", "not_applicable"]}
PLAN_PROMPT = (
    "각 요구사항이 화면 문구나 표시를 최소 몇 초 이상 보이게 하라는 지속시간 조건을 포함하는지 판단하라. "
    "포함하면 measure=true와 함께 화면에 표시되어야 할 정확한 문구(text), 표시 위치(region: top·bottom·left·right·center·full), "
    "최소 초(min_seconds), 원본 기준으로 문구가 나와야 할 구간(start·end, 15초 이내)을 반환하라. "
    "지속시간 조건이 없거나 문구를 특정할 수 없으면 measure=false다. reason에 근거를 한 줄로 쓴다."
)
JUDGE_PROMPT = (
    "요구사항별로 노출 측정 결과를 반영해 다시 판정하라. 측정은 초당 10장 샘플의 화면 변화 구간별 판정이며 ±0.1초 오차가 있다. "
    "지속시간 외의 조건(시작 시점, 위치, 문구 내용 등)은 이전 판단과 측정 구간을 근거로 따로 판단하고, 확인할 수 없으면 uncertain으로 둔다. "
    "측정값이 기준보다 짧으면 met으로 판정하지 마라. issue와 uncertain에는 suggestion을 반드시 쓴다. "
    "법적 적합성이나 게시 승인을 선언하지 마라. 모든 설명은 한국어로 쓴다."
)


def window(plan, duration, minimum):
    """Always the widest allowed window: a narrow guess would cut off a longer exposure."""
    start = min(max(0.0, float(plan["start"]) - 1), max(0.0, duration - 0.1))
    return start, min(duration, start + exposure.MAX_SECONDS)


def check(review, result):
    """Never fails the review: on any provider or media error the earlier verdicts stay."""
    try:
        return run(review, result)
    except (ReviewError, ValueError, OSError) as exc:
        logger.warning(
            "Video review %s duration check skipped: %s",
            review.pk,
            getattr(exc, "code", type(exc).__name__),
        )
        return result


def run(review, result):
    requirements = {row["id"]: row for row in review.requirements}
    rows = {
        row["requirement_id"]: row
        for row in result.get("checklist", [])
        if row["state"] in OPEN and not row.get("carried") and row["requirement_id"] in requirements
    }
    if not rows:
        return result
    scope = str(review.pk)
    plan_schema = obj(
        requirements=obj(
            **{
                key: obj(
                    measure=BOOLEAN,
                    text=TEXT,
                    region={"type": "string", "enum": list(media.REGIONS)},
                    min_seconds=NUMBER,
                    start=NUMBER,
                    end=NUMBER,
                    reason=TEXT,
                )
                for key in rows
            }
        )
    )
    plan, _ = spend.structured(
        review,
        "measure",
        PLAN_PROMPT,
        {
            "duration": review.duration,
            "ad_segments": review.segments,
            "requirements": [
                {
                    **{
                        k: requirements[key].get(k, "")
                        for k in ("id", "requirement", "quote", "condition")
                    },
                    "state": row["state"],
                    "judgement": row["evidence"].split("\n")[0][:300],
                    "start": row["start"],
                    "end": row["end"],
                }
                for key, row in rows.items()
            ],
        },
        plan_schema,
        scope=scope,
        max_output=1500,
    )
    provider.validate(plan, plan_schema)
    measured = {}
    for key, value in plan["requirements"].items():
        text, minimum = value["text"].strip()[:80], float(value["min_seconds"])
        if not value["measure"] or not text or not 0 < minimum <= exposure.MAX_SECONDS:
            continue
        if len(measured) >= MAX_CHECKS:
            break
        start, end = window(value, review.duration, minimum)
        try:
            found = exposure.measure(
                review,
                directory(review.pk) / "measure" / key,
                start,
                end,
                text,
                value["region"],
                feature="measure",
                scope=scope,
            )
        except (ReviewError, ValueError) as exc:
            logger.warning("Video review %s measurement failed: %s", review.pk, type(exc).__name__)
            continue
        measured[key] = {**found, "min_seconds": minimum}
    if not measured:
        return result
    judge_schema = obj(
        requirements=obj(
            **{key: obj(state=STATE, assessment=TEXT, suggestion=TEXT) for key in measured}
        )
    )
    judged, _ = spend.structured(
        review,
        "measure",
        JUDGE_PROMPT,
        {
            "requirements": [
                {
                    **{
                        k: requirements[key].get(k, "")
                        for k in ("id", "requirement", "quote", "condition")
                    },
                    "previous_state": rows[key]["state"],
                    "previous_judgement": rows[key]["evidence"][:600],
                    "previous_suggestion": rows[key]["suggestion"][:300],
                    "measurement": {
                        k: measured[key][k]
                        for k in (
                            "text",
                            "region",
                            "start",
                            "end",
                            "visible_seconds",
                            "first_visible",
                            "last_visible",
                            "min_seconds",
                        )
                    },
                }
                for key in measured
            ]
        },
        judge_schema,
        scope=scope,
        max_output=2000,
    )
    provider.validate(judged, judge_schema)
    for key, found in measured.items():
        row, value = rows[key], judged["requirements"][key]
        state = value["state"]
        if state == "met" and found["visible_seconds"] < found["min_seconds"]:
            state = "issue"
        suggestion = value["suggestion"].strip()
        if state not in {"met", "not_applicable"} and not suggestion:
            suggestion = (
                row["suggestion"]
                or f"'{found['text']}' 문구를 {found['min_seconds']:g}초 이상 표시하세요."
            )
        shown = (
            f"{found['first_visible']:.1f}~{found['last_visible']:.1f}초"
            if found["first_visible"] is not None
            else "보이지 않음"
        )
        line = (
            f"노출 측정: '{found['text']}' {found['visible_seconds']:.1f}초"
            f"{' 이상' if found.get('until_end') else ''}({shown}, "
            f"기준 {found['min_seconds']:g}초, {found['method']})"
        )
        rest = row["evidence"].split("\n")[1:]
        row.update(
            state=state,
            evidence="\n".join([value["assessment"].strip() or line, line, *rest]),
            suggestion=suggestion
            if state not in {"met", "not_applicable"}
            else value["suggestion"].strip(),
            measurement={k: v for k, v in found.items() if k != "usd"},
            start=min(row["start"], found["start"]),
            end=min(review.duration, max(row["end"], found["end"])),
        )
        if "previous_state" in row:
            row["comparison"] = label(row["previous_state"], state)
    result["duration_checks"] = [
        {
            "requirement_id": key,
            "visible_seconds": m["visible_seconds"],
            "min_seconds": m["min_seconds"],
        }
        for key, m in measured.items()
    ]
    return result
