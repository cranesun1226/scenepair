"""수집기와 Django가 공유하는 자동 조사 계약. 외부 연결 없이 검증한다."""

import hashlib
import json
import re
import unicodedata
from urllib.parse import urlsplit

VERSION = 1
MODEL = "gpt-6-luna"


def canonical(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def fingerprint(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def official_host_matches(url, website):
    """공식 사이트의 동일 호스트와 하위 도메인만 허용한다."""
    host = (urlsplit(url).hostname or "").lower().removeprefix("www.")
    root = (urlsplit(website).hostname or "").lower().removeprefix("www.")
    return bool(root and "." in root and (host == root or host.endswith("." + root)))


def identity(legal_name, website):
    host = (urlsplit(website).hostname or "").lower().removeprefix("www.")
    return fingerprint([canonical(legal_name), host])


def validate_relations(record, relations):
    if not isinstance(relations, list) or len(relations) > 10:
        raise ValueError("invalid_relations")
    seen = set()
    for item in relations:
        if not isinstance(item, dict) or set(item) != {
            "brand",
            "product",
            "kind",
            "source_field",
            "excerpt",
        }:
            raise ValueError("invalid_relation")
        if any(not isinstance(v, str) for v in item.values()):
            raise ValueError("invalid_relation")
        brand = item["brand"].strip()
        if not brand or len(brand) > 120 or len(item["product"]) > 300:
            raise ValueError("invalid_relation")
        key = canonical(brand)
        if key in seen:
            raise ValueError("duplicate_brand")
        seen.add(key)
        if item["kind"] not in {"PAID", "PRODUCT_GIFT", "AFFILIATE", "UNKNOWN"}:
            raise ValueError("invalid_kind")
        field, excerpt = item["source_field"], item["excerpt"]
        if field not in {"title", "description"} or not excerpt or len(excerpt) > 1000:
            raise ValueError("invalid_proof")
        if excerpt not in record.get(field, "") or brand.casefold() not in excerpt.casefold():
            raise ValueError("ungrounded_relation")
        # API의 유료 표시만으로 제품 제공/언급을 유료 협찬으로 승격하지 않는다.
        if item["kind"] == "PAID":
            from automation.ppl_policy import classify

            decision = classify({field: excerpt})
            named_support = re.search(
                r"(?m)^\s*(?:제작비|광고비)\s*(?:지원|제공)\s*[:：]\s*"
                + re.escape(brand)
                + r"\s*$",
                excerpt,
                re.I,
            )
            if not decision["allowed"] and not named_support:
                raise ValueError("missing_paid_proof")
    return relations


def valid_video(record):
    return (
        isinstance(record, dict)
        and isinstance(record.get("video_id"), str)
        and bool(re.fullmatch(r"[A-Za-z0-9_-]{11}", record["video_id"]))
        and record.get("url") == "https://www.youtube.com/watch?v=" + record["video_id"]
        and record.get("available") is True
        and record.get("paid_promotion") is True
        and type(record.get("views")) is int
        and record["views"] >= 0
    )
