"""Source identity and coverage checks; semantic interpretation belongs to the model."""

import re

from .errors import ReviewError


def source_units(text):
    units = []
    for line in text.splitlines():
        for fragment in re.split(r"(?<!\d\.)(?<=[.!?。])\s+", line):
            fragment = fragment.strip()
            if fragment:
                units.append({"id": f"S{len(units) + 1}", "text": fragment})
    if not units:
        raise ReviewError("DOCUMENT_TEXT_REQUIRED")
    # Keep the return contract for saved evaluation tools; no text is quarantined by keywords.
    return units, []


def check_coverage(requirements, text, contexts=()):
    units, _ = source_units(text)
    by_id = {u["id"]: u for u in units}
    context_ids = set()
    for context in contexts:
        unit = by_id.get(context.get("id"))
        if not unit or unit["text"] != context.get("text") or not context.get("reason", "").strip():
            raise ReviewError("UNGROUNDED_GUIDELINE")
        context_ids.add(unit["id"])
    quotes = [row["quote"] for row in requirements]
    for unit in units:
        if unit["id"] in context_ids:
            continue
        covered = [False] * len(unit["text"])
        for quote in quotes:
            offset = 0
            while (index := unit["text"].find(quote, offset)) >= 0:
                covered[index : index + len(quote)] = [True] * len(quote)
                offset = index + len(quote)
        if any(unit["text"] in quote for quote in quotes):
            continue
        if any(not char.isspace() and not covered[i] for i, char in enumerate(unit["text"])):
            raise ReviewError("INCOMPLETE_GUIDELINE")
    return {"source_units": len(units), "context_units": len(context_ids), "quarantined_lines": 0}


def materialize_requirements(rows, text):
    units, _ = source_units(text)
    sources = {unit["id"]: unit["text"] for unit in units}
    if any(row.get("source_id") not in sources for row in rows):
        raise ReviewError("UNGROUNDED_GUIDELINE")
    return [{**row, "quote": sources[row["source_id"]]} for row in rows]


def materialize_audit(groups, text, *, with_context=False):
    units, _ = source_units(text)
    if set(groups) != {unit["id"] for unit in units}:
        raise ReviewError("INCOMPLETE_GUIDELINE")
    rows, contexts = [], []
    for unit in units:
        group = groups[unit["id"]]
        if not group["requirements"] and not group["context"].strip():
            raise ReviewError("INCOMPLETE_GUIDELINE")
        if group["context"].strip():
            contexts.append({**unit, "reason": group["context"]})
        for item in group["requirements"]:
            if not item["requirement"].strip() or not item["applicability_reason"].strip():
                raise ReviewError("INCOMPLETE_GUIDELINE")
            rows.append({**item, "id": f"R{len(rows) + 1}", "source_id": unit["id"]})
    result = materialize_requirements(rows, text)
    check_coverage(result, text, contexts)
    return (result, contexts) if with_context else result
