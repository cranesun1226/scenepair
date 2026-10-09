"""수집기와 Django가 공유하는 자동 조사 계약. 외부 연결 없이 검증한다."""

import hashlib
import json
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

VERSION = 1
MODEL = "gpt-6-luna"


def canonical(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


KEYWORD_LIMIT = 5


def keyword_key(value):
    """띄어쓰기·대소문자만 다른 키워드("선 크림"·"선크림")를 같은 값으로 본다."""
    return "".join(canonical(value).split())


def clean_keywords(values, brand=""):
    """홍보 대상을 설명하는 자유 키워드. 정해진 분류 없이 짧은 일반 명사만 남긴다."""
    if not isinstance(values, list):
        return []
    cleaned, seen = [], set()
    brand_key = keyword_key(brand) if brand else ""
    for value in values:
        if not isinstance(value, str):
            continue
        value = " ".join(unicodedata.normalize("NFKC", value).split())
        key = keyword_key(value)
        if (
            not key
            or len(value) > 20
            or key in seen
            or (brand_key and key == brand_key)
            or re.search(r"https?:|www\.|[@#<>{}]", value)
            or not re.search(r"[^\W\d_]", value)
        ):
            continue
        seen.add(key)
        cleaned.append(value)
        if len(cleaned) == KEYWORD_LIMIT:
            break
    return cleaned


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


def brand_boundary(brand):
    """독립 표기와 한국어 조사를 허용하되 다른 이름의 접두사는 제외한다."""
    suffix = r"(?!\w)"
    if re.search(r"[가-힣]$", brand):
        suffix = r"(?=(?:으로부터|로부터|에서는|에서|에게|으로|부터|까지|은|는|이|가|을|를|의|와|과|로|도|만)?(?:$|[^\w]))"
    return r"(?<!\w)" + re.escape(canonical(brand)) + suffix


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
        and bool(re.search(brand_boundary(official), canonical(excerpt)))
        and (
            brand_spelling(brand) == brand_spelling(official)
            or brand_spelling(brand, read_acronym=True)
            == brand_spelling(official, read_acronym=True)
        )
    )


def source_brand_spellings(brand, text):
    """실제 본문에서 검증 규칙에 맞는 독립 표기만 원문 그대로 추린다."""
    spellings = []
    for match in re.finditer(brand_boundary(brand), text, re.I):
        value = match[0]
        if value not in spellings:
            spellings.append(value)
            if len(spellings) == 10:
                return spellings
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


def legal_name_variants(value):
    """공식 법인명 표시를 보존하면서 주식회사 표기 차이만 비교한다."""
    value = unicodedata.normalize("NFKC", value).strip()
    name = re.sub(r"^(?:주식회사|\(주\))\s*|\s*(?:주식회사|\(주\))$", "", value).strip()
    if not name:
        return [value]
    return sorted(
        {value, name}
        | {prefix + gap + name for prefix in ("주식회사", "(주)", "㈜") for gap in ("", " ")}
        | {name + gap + suffix for suffix in ("주식회사", "(주)", "㈜") for gap in ("", " ")}
    )


def legal_name_identity(value):
    name = unicodedata.normalize("NFKC", value).strip()
    plain = re.sub(r"^(?:주식회사|\(주\))\s*|\s*(?:주식회사|\(주\))$", "", name).strip()
    return canonical(plain or name)


def identity(legal_name, website):
    parsed = urlsplit(website)
    host = (parsed.hostname or "").lower().removeprefix("www.")
    # 경로는 공유 호스팅의 입점자 식별일 수 있다. 회사명·host만으로 버리지 않는다.
    scope = parsed.path.rstrip("/") + ("?" + parsed.query if parsed.query else "")
    values = [legal_name_identity(legal_name), host]
    if scope:
        values.append(scope)
    return fingerprint(values)


def company_source_identity(result):
    """서로 다른 홈페이지 경로를 연결할 때 이미 검증된 운영 법인 출처를 재사용한다."""
    if not isinstance(result, dict) or not all(
        isinstance(result.get(k), str) and result[k]
        for k in ("legal_name", "website", "source_url", "legal_excerpt")
    ):
        return None
    site, source = urlsplit(result["website"]), urlsplit(result["source_url"])
    site_host = (site.hostname or "").lower().removeprefix("www.")
    source_host = (source.hostname or "").lower().removeprefix("www.")
    return fingerprint(
        [
            legal_name_identity(result["legal_name"]),
            site_host,
            source_host,
            source.path.rstrip("/"),
            source.query,
            canonical(result["legal_excerpt"]),
        ]
    )


def relation_source(record, field):
    if field in {"title", "description"}:
        return record.get(field, "")
    link = re.fullmatch(r"video_link:(\d+)", field)
    if link:
        from automation.video_link_contract import checked_link

        try:
            return checked_link(record, int(link[1]))[1]
        except (ValueError, KeyError, TypeError, AttributeError):
            return None
    match = re.fullmatch(r"(creator_comment|linked_page):(\d+)", field)
    if not match:
        return None
    sources = record.get("supplemental_sources", [])
    index = int(match[2])
    if not isinstance(sources, list) or len(sources) > 4 or index >= len(sources):
        return None
    source = sources[index]
    if not isinstance(source, dict) or source.get("kind") != match[1]:
        return None
    try:
        checked = datetime.fromisoformat(source["checked_at"])
        now = datetime.now(timezone.utc)
        if checked.tzinfo is None or not now - timedelta(days=30) < checked <= now + timedelta(
            minutes=5
        ):
            return None
    except (KeyError, TypeError, ValueError):
        return None
    text = source.get("text")
    if not isinstance(text, str) or len(text) > 2000:
        return None
    if match[1] == "creator_comment":
        if not record.get("channel_id") or source.get("author_channel_id") != record["channel_id"]:
            return None
        if source.get("video_id") != record.get("video_id"):
            return None
    return text


def relationship_attributes(kind):
    return {
        "PAID": {"relation": "ADVERTISEMENT", "compensation": "UNSPECIFIED"},
        "AD_LINK": {"relation": "ADVERTISEMENT", "compensation": "UNSPECIFIED"},
        "PRODUCT_GIFT": {"relation": "SUPPORT", "compensation": "PRODUCT"},
        "VENUE_GIFT": {"relation": "SUPPORT", "compensation": "SERVICE_OR_VENUE"},
        "SUPPORT": {"relation": "SUPPORT", "compensation": "UNSPECIFIED"},
        "AFFILIATE": {"relation": "AFFILIATE", "compensation": "COMMISSION"},
        "SELF_PROMO": {"relation": "SELF_PROMO", "compensation": "UNSPECIFIED"},
        "UNKNOWN": {"relation": "UNCONFIRMED", "compensation": "UNSPECIFIED"},
    }[kind]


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
        if item["kind"] not in {
            "PAID",
            "AD_LINK",
            "PRODUCT_GIFT",
            "AFFILIATE",
            "SUPPORT",
            "VENUE_GIFT",
            "SELF_PROMO",
            "UNKNOWN",
        }:
            raise ValueError("invalid_kind")
        field, excerpt = item["source_field"], item["excerpt"]
        source = relation_source(record, field)
        if source is None or not excerpt or len(excerpt) > 1000:
            raise ValueError("invalid_proof")
        if excerpt not in source or brand.casefold() not in excerpt.casefold():
            raise ValueError("ungrounded_relation")
        if item["kind"] == "AD_LINK":
            from automation.video_link_contract import checked_link

            if not re.fullmatch(r"video_link:\d+", field):
                raise ValueError("missing_video_link")
            linked, exact = checked_link(record, int(field.split(":")[1]))
            if linked["brand"].casefold() != brand.casefold() or excerpt != exact:
                raise ValueError("ungrounded_video_link")
        elif field.startswith("video_link:"):
            raise ValueError("video_link_is_review_only")
        # 구매 링크·할인만으로 판매 수수료 지급 관계를 만들지 않는다.
        if item["kind"] == "AFFILIATE":
            # 임의 문장을 건너뛰지 않고 표준 제휴 고지 연결어만 허용한다.
            affiliate = re.compile(
                re.escape(brand)
                + r"(?:(?:의|에서|를|으로|로|이|가|활동|파트너스|큐레이터|링크|구매|하면|시|발생|일환|아래|통해|통한|통하여|해당|일정액|일정|일부|소정|따른|따라|판매|및|참여|에|는|한|된|하는)|[\s,·:：])*"
                + r"(?:수수료|커미션|commission)[^\n.!?。]{0,50}(?:받|지급|제공|발생|earn|receive)",
                re.I,
            )
            offset = source.find(excerpt)
            start = source.rfind("\n", 0, offset) + 1
            end = source.find("\n", offset + len(excerpt))
            context = source[start : end if end >= 0 else len(source)]
            denial = re.compile(
                r"(?:수수료|커미션|commission).{0,100}(?:않|못|없|아니|아닙|아닌|not|never)",
                re.I,
            )
            if not affiliate.search(excerpt) or denial.search(context):
                raise ValueError("missing_affiliate_proof")
        # API의 유료 표시만으로 제품 제공/언급을 유료 협찬으로 승격하지 않는다.
        if item["kind"] == "PAID":
            if field.startswith("linked_page:"):
                raise ValueError("link_is_not_payment_proof")
            from automation.ppl_policy import NEGATIVE, REFERENCE, SELF

            target = re.escape(brand)
            reference = (
                r"(?<![\w])(?:[\[【(‘\'\"“]\s*)?" + target + r"(?:\s*[\]】)’\'\"”])?(?:\s*브랜드)?"
            )
            # 직접 고지 형식 PAID로 제출한 관계의 원문을 검증한다.
            # 고지 없는 광고주 후보는 별도 AD_LINK 계약에서 검증한다.
            # 인접한 다른 브랜드의 구매·제품 제공 문장을 광고주로 승격하지 않는다.
            linked = re.compile(
                reference
                + r"(?:의|와의|과의)?\s*(?:부분\s*)?유료\s*(?:광고|협찬|프로모션)"
                + r"|"
                + reference
                + r"(?:으로부터|로부터|에서|에게)\s*(?:제품\s*(?:및|과|와)\s*)?(?:광고비|제작비|(?:금전적|경제적)\s*대가)(?:를|을)?\s*(?:받|지원|제공)"
                + r"|"
                + reference
                + r"(?:의\s*)?(?:협찬과\s*)?지원을\s*받아\s*제작(?:된|되었으며|되었고|되어)\s*유료\s*광고"
                + r"|"
                + reference
                + r"의\s*협찬과\s*[^\n.!?]{1,100}의\s*지원을\s*받아\s*제작된\s*유료\s*광고"
                + r"|#광고\s+#"
                + target
                + r"(?=$|[\s#])"
                + r"|#"
                + target
                + r"\s+#광고(?=$|[\s#])"
                + r"|paid\s+(?:partnership|sponsorship|advertisement)\s+(?:with|by|from)\s+"
                + target
                + r"(?=$|[\s,.;!?])"
                + r"|^\s*(?:제작비|광고비)\s*(?:지원|제공)\s*[:：]\s*"
                + target
                + r"\s*$",
                re.I,
            )
            denial = re.compile(
                r"유료\s*(?:광고|협찬|프로모션)(?:이|가|은|는)?\s*(?:아니|아닙|아닌|없|포함하지)|(?:대가|제작비|광고비).{0,40}(?:받은\s*(?:적\s*없|(?:것|게)(?:은|이)?\s*(?:아니|아닙|아닌))|받지\s*(?:않|못)|지급되지|지원되지|제공되지|없이|(?:받|지원|제공|지급)(?:을|할|받을)\s*(?:예정|계획))"
            )
            offset = source.find(excerpt)
            beginning = source.rfind("\n", 0, offset) + 1
            ending = source.find("\n", offset + len(excerpt))
            context = source[beginning : ending if ending >= 0 else len(source)]
            units = re.finditer(r"[^\n!?。]+(?:[!?。]|$)", context)
            if not any(
                linked.search(unit.group())
                and not any(
                    pattern.search(unit.group()) for pattern in (NEGATIVE, REFERENCE, SELF, denial)
                )
                for unit in units
            ):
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


def korean_video(record):
    """선언된 음성 언어를 우선하고 없으면 제목·설명의 한글 비중을 확인한다."""
    language = record.get("default_audio_language") or record.get("default_language")
    if language:
        return isinstance(language, str) and language.lower().split("-")[0] == "ko"
    title = record.get("title", "")
    description = record.get("description", "")
    return bool(re.search(r"[가-힣]", title)) or len(re.findall(r"[가-힣]", description)) >= 30
