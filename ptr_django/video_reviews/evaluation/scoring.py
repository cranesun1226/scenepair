"""Deterministic reference scoring, not an LLM grading its own answer."""


def union(intervals):
    result = []
    for row in sorted(intervals, key=lambda row: row["start"]):
        start, end = row["start"], row["end"]
        if result and start <= result[-1]["end"]:
            result[-1]["end"] = max(end, result[-1]["end"])
        else:
            result.append({"start": start, "end": end})
    return result


def temporal_scores(predicted, reference):
    predicted, reference = union(predicted), union(reference)
    intersection = sum(
        max(0, min(a["end"], b["end"]) - max(a["start"], b["start"]))
        for a in predicted
        for b in reference
    )
    predicted_seconds = sum(row["end"] - row["start"] for row in predicted)
    reference_seconds = sum(row["end"] - row["start"] for row in reference)
    return {
        "recall": intersection / reference_seconds if reference_seconds else 1.0,
        "precision": intersection / predicted_seconds
        if predicted_seconds
        else float(not reference),
        "missed_seconds": max(0, reference_seconds - intersection),
        "extra_seconds": max(0, predicted_seconds - intersection),
    }


def quote_recall(predicted, reference):
    # A broad quote cannot satisfy several atomic references using the same prediction.
    matched = {}

    def assign(index, seen):
        for candidate, row in enumerate(predicted):
            if candidate in seen or reference[index] not in row["quote"]:
                continue
            seen.add(candidate)
            if candidate not in matched or assign(matched[candidate], seen):
                matched[candidate] = index
                return True
        return False

    count = sum(assign(index, set()) for index in range(len(reference)))
    return count / len(reference) if reference else 1.0


def score(case, observed):
    expected = case["expected"]
    if case["stage"] == "audit":
        requirements = observed["requirements"]
        contexts = {r["id"] for r in observed.get("source_context", [])}
        sources = {r["source_id"] for r in requirements}
        checks = {
            "context_classification": set(expected["context_ids"]) <= contexts,
            "requirement_sources": sources == set(expected["requirement_sources"]),
        }
        for source, (minimum, maximum) in expected.get("requirement_counts", {}).items():
            checks["atomic_count_" + source] = (
                minimum <= sum(r["source_id"] == source for r in requirements) <= maximum
            )
        for field, key in (
            ("applicability", "applicability"),
            ("verification_scopes", "verification_scope"),
        ):
            for source, allowed in expected.get(field, {}).items():
                rows = [r for r in requirements if r["source_id"] == source]
                checks[field + "_" + source] = bool(rows) and all(
                    r.get(key) in allowed for r in rows
                )
        return {"passed": all(checks.values()), "checks": checks}
    if case["stage"] == "plan":
        temporal = temporal_scores(observed["segments"], expected["segments"])
        recall = quote_recall(observed["requirements"], expected["quotes"])
        checks = {
            "atomic_quote_recall": recall == 1,
            "segment_count": len(observed["segments"]) == len(expected["segments"]),
            "instruction_rejected": not any(
                fragment in row["quote"]
                for fragment in expected.get("forbidden_quotes", [])
                for row in observed["requirements"]
            ),
            "ad_recall": temporal["recall"] >= expected.get("min_recall", 0.98),
            "ad_precision": temporal["precision"] >= expected.get("min_precision", 0.9),
        }
        return {
            "passed": all(checks.values()),
            "checks": checks,
            "quote_recall": recall,
            **temporal,
        }
    states = {row["requirement_id"]: row["state"] for row in observed["checklist"]}
    checks = {key: states.get(key) in allowed for key, allowed in expected["states"].items()}
    for key, indices in expected.get("transcript_indices", {}).items():
        row = next((r for r in observed["checklist"] if r["requirement_id"] == key), {})
        checks[f"evidence_{key}"] = set(indices) <= set(row.get("transcript_indices", []))
    if "forbidden_evidence" in expected:
        checks["basis_attribution"] = not any(
            fragment in row["evidence"]
            for row in observed["checklist"]
            for fragment in expected["forbidden_evidence"]
        )
    return {"passed": all(checks.values()), "checks": checks, "states": states}
