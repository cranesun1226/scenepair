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


def brand_spelling(value, *, read_acronym=False):
    """띄어쓰기·구분 기호와 제한된 대문자 약칭/코스메틱 표기만 비교한다."""
    value = unicodedata.normalize("NFKC", value).strip()
    value = re.sub(r"[\s._·-]+", "", value)
    value = re.sub(r"(?:cosmetics?|코스메틱)$", "코스메틱", value, flags=re.I)
    # 단어 전체를 번역하지 않는다. 대문자 2~6자 약칭만 고정된 글자 이름으로 읽는다.
    acronym = re.fullmatch(r"([A-Z]{2,6})(코스메틱)?", value)
    if read_acronym and acronym:
        letters = dict(
            zip(
                "ABCDEFGHIJKLMNOPQRSTUVWXYZ",
                (
                    "에이",
                    "비",
                    "씨",
                    "디",
                    "이",
                    "에프",
                    "지",
                    "에이치",
                    "아이",
                    "제이",
                    "케이",
                    "엘",
                    "엠",
                    "엔",
                    "오",
                    "피",
                    "큐",
                    "알",
                    "에스",
                    "티",
                    "유",
                    "브이",
                    "더블유",
                    "엑스",
                    "와이",
                    "제트",
                ),
            )
        )
        value = "".join(letters[c] for c in acronym[1]) + (acronym[2] or "")
    return value.casefold()


def brand_identity_matches(brand, result):
    """공식 원문 표기와 영상 표기를 연결한다. 임의 별칭·유사도는 인정하지 않는다."""
    excerpt = result.get("brand_excerpt", "")
    if not isinstance(excerpt, str) or not isinstance(brand, str):
        return False
    # 이전 조사 결과는 기존의 원문 표기 일치 규칙을 유지한다.
    if "official_brand" not in result:
        return canonical(brand) in canonical(excerpt)
    official = result["official_brand"]
    return (
        isinstance(official, str)
        and 0 < len(official.strip()) <= 120
        and bool(brand.strip())
        and bool(
            re.search(r"(?<!\w)" + re.escape(canonical(official)) + r"(?!\w)", canonical(excerpt))
        )
        and (
            brand_spelling(brand) == brand_spelling(official)
            or brand_spelling(brand, read_acronym=True)
            == brand_spelling(official, read_acronym=True)
        )
    )


def source_brand_spellings(brand, text):
    """실제 본문에서 검증 규칙에 맞는 독립 표기만 원문 그대로 추린다."""
    spellings = []
    for words in range(1, 4):
        pattern = r"(?<!\w)[A-Za-z가-힣]+(?:[ .·-]+[A-Za-z가-힣]+){" + str(words - 1) + r"}(?!\w)"
        for match in re.finditer(pattern, text):
            value = match[0]
            if value not in spellings and brand_identity_matches(
                brand, {"official_brand": value, "brand_excerpt": value}
            ):
                spellings.append(value)
                if len(spellings) == 10:
                    return spellings
    return spellings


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
