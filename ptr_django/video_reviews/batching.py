"""Bounded image requests, complete coverage, and conservative cross-batch findings."""

import copy
import hashlib
import json
from types import SimpleNamespace

from django.conf import settings

from . import provider
from .errors import ReviewError
from .prompts import BATCH_PROMPT, REPORT_PROMPT, REPORT_PROMPT_WITHOUT_DURATION, SYNTHESIS_PROMPT
from .storage import directory

IMAGE_BATCH_SIZE = 48


def image_batches(frames):
    frames = sorted(frames, key=lambda f: (f["time"], f["id"]))
    # One neighboring observation on each side retains boundary context. Never thin images.
    return [
        frames[max(0, i - 1) : i + IMAGE_BATCH_SIZE + 1]
        for i in range(0, len(frames), IMAGE_BATCH_SIZE)
    ]


def fingerprint(review, prompt, payload, frames, schema=None):
    value = {
        "model": settings.VIDEO_REVIEW_MODEL,
        "prompt": prompt,
        "payload": payload,
        "frames": [
            {
                "id": f["id"],
                "time": f["time"],
                "scope": f["scope"],
                "sha256": hashlib.sha256(
                    (directory(review.id) / f["file"]).read_bytes()
                ).hexdigest(),
            }
            for f in frames
        ],
    }
    options = provider.request_options()
    if options:
        value["request_options"] = options
    if schema is not None:
        value["schema"] = schema
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def call_batches(review, stage, prompt, payload, frames, schema_for, save):
    batches = image_batches(frames)
    results, receipts = [], []
    for index, group in enumerate(batches):
        data = {**payload, "batch_index": index + 1, "batch_count": len(batches)}
        instructions = prompt + BATCH_PROMPT
        schema = schema_for(group)
        key = stage + ":" + fingerprint(review, instructions, data, group, schema)
        cached = review.proposal.get("batch_cache", {}).get(key)
        if cached is None and stage == "review":
            # The duration evidence extension accepts unchanged older observations.
            # Reuse their receipts after validation; never invent new metadata citations.
            previous_schema = copy.deepcopy(schema)
            for category in ("checklist", "checks"):
                for finding in previous_schema["properties"][category]["properties"].values():
                    kind = finding["properties"]["evidence_kind"]
                    kind["enum"] = [value for value in kind["enum"] if value != "duration"]
                    kind.pop("description", None)
            previous_prompts = [instructions]
            if prompt == REPORT_PROMPT:
                previous_prompts.append(REPORT_PROMPT_WITHOUT_DURATION + BATCH_PROMPT)
            previous = next(
                (
                    item
                    for previous_prompt in previous_prompts
                    if (
                        item := review.proposal.get("batch_cache", {}).get(
                            stage
                            + ":"
                            + fingerprint(review, previous_prompt, data, group, previous_schema)
                        )
                    )
                ),
                None,
            )
            if previous is not None:
                provider.validate(previous["raw"], schema)
                cached = {
                    "raw": previous["raw"],
                    "receipt": {**previous["receipt"], "schema_migrated": True},
                }
                save(key, cached["raw"], cached["receipt"])
        if cached is None:
            legacy_key = stage + ":" + fingerprint(review, instructions, data, group)
            legacy = review.proposal.get("batch_cache", {}).get(legacy_key)
            if legacy:
                migrated = copy.deepcopy(legacy["raw"])
                try:
                    if (
                        stage == "plan"
                        and schema["properties"]["visual_observations"]["type"] == "object"
                    ):
                        observations = migrated["visual_observations"]
                        if isinstance(observations, list):
                            ids = [r["frame_id"] for r in observations]
                            if len(ids) != len(group) or set(ids) != {f["id"] for f in group}:
                                raise ReviewError("INCOMPLETE_AI_RESULT")
                            migrated["visual_observations"] = {
                                f"F{r['frame_id']}": r["related"] for r in observations
                            }
                    provider.validate(migrated, schema)
                except ReviewError:
                    pass  # An incomplete legacy result is never converted into complete coverage.
                else:
                    cached = {
                        "raw": migrated,
                        "receipt": {**legacy["receipt"], "schema_migrated": True},
                    }
                    save(key, cached["raw"], cached["receipt"])
        if cached is None:
            raw, record = provider.structured(
                instructions, data, schema, review=review, frames=group
            )
            # Persist receipt and raw result together before semantic validation. No automatic retries.
            save(key, raw, record)
        else:
            raw, record = cached["raw"], cached["receipt"]
        provider.validate(raw, schema)
        results.append((raw, group))
        receipts.append(record)
    return results, {"batches": receipts, "image_count": len(frames), "batch_count": len(batches)}


def combine_plans(results):
    by_frame, indices, segments = {}, set(), []
    for raw, group in results:
        observations = raw["visual_observations"]
        if isinstance(observations, dict):
            observations = [
                {"frame_id": int(key[1:]), "related": related}
                for key, related in observations.items()
            ]
        ids = [r["frame_id"] for r in observations]
        if len(ids) != len(group) or set(ids) != {f["id"] for f in group}:
            raise ReviewError("INCOMPLETE_AI_RESULT")
        for row in observations:
            by_frame[row["frame_id"]] = by_frame.get(row["frame_id"], False) or row["related"]
        indices.update(raw["transcript_ad_indices"])
        segments.extend(raw["segments"])
    return {
        "requirements": results[0][0]["requirements"],
        "segments": segments,
        "reason": "전체 화면 변화 이미지를 분할 분석한 광고 후보입니다. 원본에서 경계를 확인하세요.",
        "transcript_ad_indices": sorted(indices),
        "visual_observations": [
            {"frame_id": i, "related": related} for i, related in sorted(by_frame.items())
        ],
    }


def combine_reports(results, review, decide, payload):
    """Models reconcile meaning; the server only checks coverage and provenance."""
    observations = {("checklist", r["id"]): [] for r in review.requirements}
    observations.update({("checks", k): [] for k in results[0][0]["checks"]})
    shot_candidates = {}
    for batch_index, (raw, group) in enumerate(results):
        local = SimpleNamespace(
            frames=group,
            transcript=review.transcript,
            segments=review.segments,
            duration=review.duration,
        )
        normalized = provider.normalize_report(raw, local)
        provider.validate(
            raw,
            provider.report_schema(
                SimpleNamespace(
                    frames=group, transcript=review.transcript, requirements=review.requirements
                )
            ),
        )
        for category in ("checklist", "checks"):
            normalized_by_key = {
                r["requirement_id" if category == "checklist" else "category"]: r
                for r in normalized[category]
            }
            for key, finding in raw[category].items():
                item = normalized_by_key[key]
                observations[(category, key)].append(
                    {
                        **finding,
                        "state": item["state"],
                        "evidence_kind": item["evidence_kind"],
                        "suggestion": item["suggestion"],
                        "id": f"B{batch_index + 1}:{key}",
                    }
                )
        # Choose a primary shot from the middle of its image group, preserving every
        # alternate observation rather than inventing a semantic severity ranking.
        for position, frame in enumerate(group):
            candidate = {"batch": batch_index + 1, **raw["shots"][f"F{frame['id']}"]}
            candidate["distance"] = min(position, len(group) - position - 1)
            shot_candidates.setdefault(frame["id"], []).append(candidate)

    def schema_for(items):
        base = provider.report_schema(review)["properties"]

        def evidence_schema(rows, field):
            ids = sorted({i for row in rows for i in row[field]})
            return provider.array({"type": "integer", **({"enum": ids} if ids else {})}, len(ids))

        return provider.obj(
            findings=provider.obj(
                **{
                    key: provider.obj(
                        **{
                            **base[category]["properties"][key]["properties"],
                            "frame_ids": evidence_schema(rows, "frame_ids"),
                            "transcript_indices": evidence_schema(rows, "transcript_indices"),
                        },
                        observation_ids=provider.obj(
                            **{
                                r["id"]: {
                                    "type": "boolean",
                                    **(
                                        {"enum": [True]}
                                        if r["state"] == "issue"
                                        and r["evidence_kind"] in {"observed", "duration"}
                                        else {}
                                    ),
                                }
                                for r in rows
                            }
                        ),
                    )
                    for (category, key), rows in items
                }
            )
        )

    common = {
        **payload,
        "frames": [
            {k: f[k] for k in ("id", "time", "scope")}
            for f in sorted(review.frames, key=lambda f: (f["time"], f["id"]))
        ],
    }
    items = list(observations.items())
    decisions, receipts = {}, []
    while items:
        group = []
        while items and len(group) < 8:
            candidate = group + [items[0]]
            data = {**common, "observations": {key: rows for (_, key), rows in candidate}}
            schema = schema_for(candidate)
            size = len(json.dumps([data, schema, SYNTHESIS_PROMPT], ensure_ascii=False).encode())
            if size > 700000:
                if not group:
                    raise ReviewError("SYNTHESIS_COVERAGE_LIMIT")
                break
            group.append(items.pop(0))
        data = {**common, "observations": {key: rows for (_, key), rows in group}}
        raw, receipt = decide(SYNTHESIS_PROMPT, data, schema_for(group))
        provider.validate(raw, schema_for(group))
        receipts.append(receipt)
        for (category, key), rows in group:
            value = raw["findings"][key]
            selected = {key for key, used in value["observation_ids"].items() if used}
            by_id = {r["id"]: r for r in rows}
            mandatory = {
                r["id"]
                for r in rows
                if r["state"] == "issue" and r["evidence_kind"] in {"observed", "duration"}
            }
            if not selected or not selected <= set(by_id) or not mandatory <= selected:
                raise ReviewError("INCOMPLETE_AI_RESULT")
            for field in ("frame_ids", "transcript_indices"):
                allowed = {i for ident in selected for i in by_id[ident][field]}
                if not set(value[field]) <= allowed:
                    raise ReviewError("INVALID_EVIDENCE_REFERENCE")
            decisions[(category, key)] = {
                **value,
                "observation_ids": sorted(selected),
                "observations": rows,
            }
    shots = {}
    for ident, candidates in shot_candidates.items():
        primary = max(candidates, key=lambda r: r["distance"])
        shots[f"F{ident}"] = {k: v for k, v in primary.items() if k not in {"batch", "distance"}}
        shots[f"F{ident}"]["alternatives"] = [
            {k: v for k, v in r.items() if k != "distance"} for r in candidates if r is not primary
        ]
    checklist = {r["id"]: decisions[("checklist", r["id"])] for r in review.requirements}
    counts = {
        state: sum(r["state"] == state for r in checklist.values())
        for state in ("issue", "uncertain", "not_applicable")
    }
    summary = (
        f"이미지 {len(review.frames)}개를 검토했습니다. 수정 필요 {counts['issue']}개, "
        f"추가 확인 {counts['uncertain']}개, 해당 없음 {counts['not_applicable']}개입니다."
    )
    return {
        "summary": summary,
        "checklist": checklist,
        "shots": shots,
        "checks": {key: decisions[("checks", key)] for key in results[0][0]["checks"]},
    }, receipts
