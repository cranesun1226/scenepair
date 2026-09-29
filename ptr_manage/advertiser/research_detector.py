"""직접 표기된 광고주만 후보로 만든다. API 자동 추출은 명시적으로 활성화한다."""

import re
import uuid

from ad_detector import _positive_text, extract_advertisers, is_paid_ad


def suggestions(record, enabled=False):
    description = record.get("description", "")
    positive_description = _positive_text(description) if enabled else ""
    provided = re.compile(
        r"(?P<brand>[가-힣A-Za-z0-9][가-힣A-Za-z0-9&·._-]{1,39}?)(?:으로부터|로부터)\s*(?:제품|상품)(?:을|를)?\s*(?:무상으로\s*)?제공받(?:아|았|음)",
        re.I,
    )
    disclosed = enabled and (
        is_paid_ad("", description)[0] or bool(provided.search(positive_description))
    )
    discovered_by_search = any(
        value.startswith("search:") for value in record.get("discovery", [])
    )
    if (
        not disclosed
        and record.get("paid_promotion") is not True
        and not record.get("metadata_incomplete")
        and not (not enabled and discovered_by_search)
    ):
        return []
    brands = extract_advertisers("", description, limit=1000) if enabled else []
    if enabled:
        brands = list(
            dict.fromkeys(
                brands
                + [
                    match.group("brand")
                    for match in provided.finditer(positive_description)
                ]
            )
        )
    result = []
    for brand in brands or [""]:
        start, excerpt, offset = 0, "", 0
        if enabled:
            for line in description.splitlines(keepends=True):
                line_brands = extract_advertisers("", line, limit=1000) + [
                    match.group("brand")
                    for match in provided.finditer(_positive_text(line))
                ]
                relevant = (
                    brand.casefold() in {name.casefold() for name in line_brands}
                    if brand
                    else is_paid_ad("", line)[0]
                )
                if relevant:
                    start, excerpt = offset, line.rstrip("\r\n")[:1000]
                    break
                offset += len(line)
        positive = _positive_text(excerpt)
        kind = "UNKNOWN"
        if re.search(r"제휴\s*링크|수수료|affiliate", positive, re.I):
            kind = "AFFILIATE"
        elif re.search(r"제품.{0,12}제공|제공받|gifted", positive, re.I):
            kind = "PRODUCT_GIFT"
        elif re.search(r"유료\s*광고|sponsored by|paid promotion", positive, re.I):
            kind = "PAID"
        result.append(
            {
                "id": str(
                    uuid.uuid5(
                        uuid.NAMESPACE_URL, record["video_id"] + ":" + brand.casefold()
                    )
                ),
                "video_id": record["video_id"],
                "brand": brand,
                "kind": kind,
                "status": "NEW" if brand else "NEEDS_VIDEO",
                "company": {},
                "sources": [],
                "evidence": {
                    "url": record["url"],
                    "excerpt": excerpt,
                    "offset": start if enabled else None,
                    "checked_at": record["fetched_at"],
                    "timestamp_seconds": None,
                },
            }
        )
    return result
