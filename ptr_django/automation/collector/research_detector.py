"""명시적인 유료 PPL 고지만 검수 후보로 만든다."""

import uuid

from automation.collector import advertiser_policy
from automation.ppl_policy import POLICY_VERSION, classify


def suggestions(record, enabled=False):
    if not enabled:
        return []
    advertiser_policy.require_server_approval()
    decision = classify(record)
    result = []
    seen = set()
    for proof in decision["disclosures"]:
        brand = proof["brand"]
        if brand.casefold() in seen:
            continue
        seen.add(brand.casefold())
        result.append(
            {
                "id": str(
                    uuid.uuid5(uuid.NAMESPACE_URL, record["video_id"] + ":" + brand.casefold())
                ),
                "video_id": record["video_id"],
                "brand": brand,
                "kind": "PAID",
                "status": "NEW" if brand else "NEEDS_VIDEO",
                "company": {},
                "sources": [],
                "evidence": {
                    "url": record["url"],
                    "excerpt": proof["excerpt"],
                    "offset": proof["offset"],
                    "source_field": proof["source_field"],
                    "policy_version": POLICY_VERSION,
                    "checked_at": record["fetched_at"],
                    "timestamp_seconds": None,
                },
            }
        )
    return result
