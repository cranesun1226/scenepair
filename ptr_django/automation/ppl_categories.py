"""Grounded product fields; no external calls or inferred company industries.

Callers must supply only current, visible relations. Unknown is an empty tuple,
not a catch-all category. The same function drives counts, filters and offline QA.
"""

import json
import re
from pathlib import Path

from .automatic_contract import canonical, keyword_key

TAXONOMY = json.loads(Path(__file__).with_name("ppl_taxonomy.json").read_text())
CATEGORIES = tuple(TAXONOMY["categories"])
CATEGORY_IDS = frozenset(row["id"] for row in CATEGORIES)
PREFIX = "category:"
# Bump when classification rules change and rebuild the stored projection.
CLASSIFICATION_VERSION = 1
_TERMS = {}
for _row in CATEGORIES:
    for _term in _row["terms"]:
        _TERMS.setdefault(keyword_key(_term), set()).add(_row["id"])
_LONG_TERMS = re.compile(
    "|".join(
        re.escape(term)
        for term in sorted(_TERMS, key=lambda term: (-len(term), term))
        if len(term) > 1
    )
)
_SHORT_TERMS = {
    term: re.compile(r"(?<![\w])" + re.escape(term) + r"(?:[은는을를이가의과와로]|\b)")
    for term in _TERMS
    if len(term) == 1
}


def _hits(text):
    compact = keyword_key(text)
    # Longest phrase wins at each position: 김치냉장고 is not a 김치 ad.
    found = [
        (category, match.group())
        for match in _LONG_TERMS.finditer(compact)
        for category in _TERMS[match.group()]
    ]
    normalized = canonical(text)
    for term, pattern in _SHORT_TERMS.items():
        if pattern.search(normalized):
            found.extend((category, term) for category in _TERMS[term])
    return found


def _resolve(hits):
    fields = {category for category, _ in hits}
    # A product-specific service takes precedence over its subject/material.
    if "insurance" in fields:
        fields -= {"finance", "interiors", "electronics", "automotive", "healthcare", "travel"}
    if "telecom" in fields:
        fields -= {"electronics", "travel"}
    if "automotive" in fields:
        fields -= {"camping", "travel"}
    if "travel" in fields:
        fields.discard("sports")
    if (
        "beauty" in fields
        and "supplements" in fields
        and not any(
            category == "supplements" and term in {"영양제", "보충제", "건강기능식품", "건강식품"}
            for category, term in hits
        )
    ):
        fields.discard("supplements")
    if "pets" in fields:
        fields -= {"food", "supplements"}
    if "camping" in fields:
        fields -= {"household", "beverages"}
    if fields & {"games", "content"}:
        fields.discard("software")
    if len(fields) > 1:
        fields.discard("shopping")
    return tuple(row["id"] for row in CATEGORIES if row["id"] in fields)


def classify_relation(*, product="", keywords=(), excerpt="", brand="", promoted_names=()):
    """Only literal product evidence or keyword evidence scoped to its target.

    Keyword labels alone are insufficient. Whole video descriptions, channel
    titles and advertiser names are never used as a bag of category words.
    """
    if not excerpt:
        return ()
    source = canonical(excerpt)
    product = canonical(product)
    product_hits = _hits(product) if product and product in source else []
    hints = {category for word in keywords if isinstance(word, str) for category, _ in _hits(word)}
    ambiguous_title = any(
        category in {"finance", "shopping", "education"} for category, _ in product_hits
    )
    explicit_course = any(
        category == "education"
        and ("강의" in term or "클래스" in term or "강연" in term or "수강" in term)
        for category, term in product_hits
    )
    if product_hits and (
        explicit_course or not ambiguous_title or not hints & {"books", "content"}
    ):
        return _resolve(product_hits)
    anchors = [
        canonical(value)
        for value in (product, brand, *promoted_names)
        if isinstance(value, str) and len(value.strip()) >= 3
    ]
    lines = [canonical(line) for line in excerpt.splitlines()]
    scoped = []
    for index, line in enumerate(lines):
        for anchor in anchors:
            at = line.find(anchor)
            if at < 0:
                continue
            scoped.append(line[max(0, at - 45) : at + len(anchor) + 90])
            if line.strip() == anchor and index + 1 < len(lines):
                scoped.append(lines[index + 1][:120])
    # Book/film titles can themselves contain industry nouns (주식, 쇼핑몰).
    # Require an explicit medium in the target's own source, not only its keyword.
    for medium in ("books", "content"):
        if medium in hints and any(
            category == medium for text in scoped for category, _ in _hits(text)
        ):
            return (medium,)
    if product and product in source:
        if product_hits:
            return _resolve(product_hits)
    if not hints:
        return ()
    return _resolve(
        [(category, term) for text in scoped for category, term in _hits(text) if category in hints]
    )
