"""Revision re-review: reuse the earlier review and check only what the new cut changed."""

import time
from types import SimpleNamespace

from . import alignment, provider
from .batching import IMAGE_BATCH_SIZE
from .errors import ReviewError
from .models import VideoReview
from .policy import LIMITATIONS, POLICY_VERSION, SOURCES
from .prompts import REPORT_PROMPT
from .storage import directory

OPEN = {"issue", "uncertain"}
ALWAYS = {"flow", "disclosure"}
CATEGORIES = ["flow", "disclosure", "claims", "rights", "safety", "sector"]
NEAR = 1.5
MIN_FRAMES = 8
CARRIED = (
    "원본 검수의 판정을 수정본의 같은 장면으로 옮겼습니다. 이 부분은 다시 판단하지 않았습니다."
)
PROMPT = REPORT_PROMPT + (
    "이번 검수는 수정본 재검수다. checklist와 checks에는 요청한 항목만 반환하라. "
    "revision_context의 이전 판정과 수정 제안은 무엇이 바뀌었는지 확인할 관점일 뿐 결론이 아니다. "
    "이번 자막과 이미지로 독립적으로 판단하고, 고쳐졌다고 짐작하지 마라. changed_ranges는 수정본에서 바뀐 구간이다. "
)
PARENT_FIELDS = {"overview", "overview_version", "batch_cache", "segments", "reason"}


def parent_of(review):
    if not review.parent_id:
        return None
    parent = VideoReview.objects.filter(pk=review.parent_id, status="COMPLETED").first()
    if parent is None or not (directory(parent.pk) / ("video" + parent.video_suffix)).is_file():
        return None
    return parent


def label(before, after):
    was, now = before in OPEN, after in OPEN
    if was and not now:
        return "resolved"
    if was and now:
        return "unresolved"
    if now:
        return "new_issue"
    return "unchanged"


def prepare(review, output):
    """Align the cuts and propose the earlier ad segments; no paid call. None means full review."""
    parent = parent_of(review)
    if parent is None:
        return None
    started = time.monotonic()
    comparison = alignment.align(
        directory(parent.pk) / ("video" + parent.video_suffix),
        directory(review.pk) / ("video" + review.video_suffix),
        output,
        parent.duration,
        review.duration,
        parent.transcript,
        review.transcript,
    )
    segments = []
    for segment in parent.segments:
        mapped = alignment.to_new(comparison, segment["start"], segment["end"])
        if mapped and mapped["end"] > mapped["start"]:
            if segments and mapped["start"] < segments[-1]["end"]:
                segments[-1]["end"] = max(segments[-1]["end"], mapped["end"])
            else:
                segments.append(mapped)
    segments = [
        {"start": s["start"], "end": min(s["end"] + alignment.STEP, review.duration)}
        for s in segments
    ]
    if not segments:
        return None
    comparison.update(
        parent=str(parent.pk),
        parent_title=parent.title,
        align_seconds=round(time.monotonic() - started, 1),
    )
    proposal = {k: v for k, v in parent.proposal.items() if k not in PARENT_FIELDS}
    return comparison, segments, parent.requirements, proposal


def select(review, targets, ranges):
    frames = sorted(review.frames, key=lambda f: (f["time"], f["id"]))
    near = [f for f in frames if alignment.overlaps(ranges, f["time"] - NEAR, f["time"] + NEAR)]
    chosen = {f["id"]: f for f in near}
    ads = [f for f in frames if f["scope"] == "ad"] or frames
    step = max(1, len(ads) // MIN_FRAMES)
    for f in ads[::step]:
        if len(chosen) >= MIN_FRAMES:
            break
        chosen.setdefault(f["id"], f)
    picked = sorted(chosen.values(), key=lambda f: (f["time"], f["id"]))
    if len(picked) > IMAGE_BATCH_SIZE:
        stride = len(picked) / IMAGE_BATCH_SIZE
        picked = [picked[int(i * stride)] for i in range(IMAGE_BATCH_SIZE)]
    return picked


def inspect(review):
    """Partial review of the confirmed cut. Returns None when the earlier review is gone."""
    from .pipeline import hold_external, report_payload

    parent = VideoReview.objects.filter(pk=review.parent_id, status="COMPLETED").first()
    if parent is None:
        return None
    comparison = review.comparison
    changed = comparison["changed"]
    before = {row["requirement_id"]: row for row in parent.result.get("checklist", [])}
    before_checks = {row["category"]: row for row in parent.result.get("checks", [])}

    def carry(row):
        if row is None or row["state"] in OPEN:
            return None
        mapped = alignment.to_new(comparison, row["start"], row["end"])
        if mapped is None or alignment.overlaps(changed, mapped["start"], mapped["end"]):
            return None
        return mapped

    carried = {key: carry(row) for key, row in before.items()}
    targets = [r for r in review.requirements if carried.get(r["id"]) is None]
    carried_checks = {
        key: (None if key in ALWAYS else carry(before_checks.get(key))) for key in CATEGORIES
    }
    rerun_checks = [key for key in CATEGORIES if carried_checks[key] is None]
    focus = list(changed)
    for row in [before.get(r["id"]) for r in targets] + [
        before_checks.get(k) for k in rerun_checks
    ]:
        if row:
            mapped = alignment.to_new(comparison, row["start"], row["end"])
            if mapped:
                focus.append(mapped)
    frames = select(review, targets, focus)
    subset = SimpleNamespace(
        frames=frames,
        requirements=targets,
        transcript=review.transcript,
        duration=review.duration,
        segments=review.segments,
    )
    base = provider.report_schema(subset)
    checks = base["properties"]["checks"]["properties"]
    schema = provider.obj(
        summary=base["properties"]["summary"],
        checklist=base["properties"]["checklist"],
        shots=base["properties"]["shots"],
        checks=provider.obj(**{key: checks[key] for key in rerun_checks}),
    )
    payload = {
        **report_payload(review),
        "requirements": targets,
        "revision_context": {
            "changed_ranges": changed,
            "previous": [
                {
                    "id": key,
                    "state": row["state"],
                    "suggestion": row.get("suggestion", ""),
                }
                for key, row in [(r["id"], before.get(r["id"])) for r in targets]
                + [(k, before_checks.get(k)) for k in rerun_checks]
                if row
            ],
        },
    }
    raw, record = provider.structured(PROMPT, payload, schema, review=review, frames=frames)
    report = provider.normalize_report(raw, subset)
    found = {row["requirement_id"]: row for row in report["checklist"]}
    found_checks = {row["category"]: row for row in report["checks"]}
    if set(found) != {r["id"] for r in targets} or set(found_checks) != set(rerun_checks):
        raise ReviewError("INCOMPLETE_AI_RESULT")
    for row in report["checklist"] + report["checks"]:
        if not 0 <= row["start"] <= row["end"] <= review.duration or not row["evidence"].strip():
            raise ReviewError("INVALID_AI_RESULT")
        if row["state"] not in {"met", "not_applicable"} and not row["suggestion"].strip():
            raise ReviewError("INVALID_AI_RESULT")
    hold_external(report["checks"])

    def carried_row(row, mapped, key, value):
        return {
            **row,
            key: value,
            "start": mapped["start"],
            "end": mapped["end"],
            "frame_ids": [],
            "transcript_indices": [],
            "observed_evidence": [],
            "evidence": CARRIED + "\n" + row["evidence"],
            "comparison": "unchanged",
            "carried": True,
        }

    checklist = []
    for requirement in review.requirements:
        key = requirement["id"]
        if key in found:
            previous, state = before.get(key), found[key]["state"]
            if previous:
                comparison = label(previous["state"], state)
            else:
                comparison = "new_issue" if state in OPEN else "unchanged"
            checklist.append(
                {
                    **found[key],
                    "comparison": comparison,
                    "previous_state": previous["state"] if previous else None,
                }
            )
        else:
            checklist.append(carried_row(before[key], carried[key], "requirement_id", key))
    all_checks = []
    for key in CATEGORIES:
        if key in found_checks:
            previous = before_checks.get(key)
            all_checks.append(
                {
                    **found_checks[key],
                    "comparison": label(previous["state"], found_checks[key]["state"])
                    if previous
                    else "unchanged",
                }
            )
        else:
            all_checks.append(carried_row(before_checks[key], carried_checks[key], "category", key))
    result = {
        "summary": report["summary"],
        "checklist": checklist,
        "checks": all_checks,
        "shots": report["shots"],
        "human_review_required": True,
        "policy_version": POLICY_VERSION,
        "sources": SOURCES,
        "limitations": LIMITATIONS,
        "revision": {
            "parent": str(parent.pk),
            "changed": changed,
            "rerun_requirements": [r["id"] for r in targets],
            "rerun_checks": rerun_checks,
            "carried_requirements": len(review.requirements) - len(targets),
            "frames_sent": len(frames),
            "frames_total": len(review.frames),
        },
    }
    return result, record
