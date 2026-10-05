"""제목+설명란 텍스트에서 유료광고 여부를 판별하고 광고주 후보를 추출한다.

기존 시트 모드는 크리에이터가 기재한 고지 문구를 사용한다.
research 모드는 별도로 paidProductPlacementDetails와 추출 정책 설정을 확인한다.
"""

from __future__ import annotations

import re

# 부정 표현을 제외한 뒤 명시적 고지를 확인한다.
STRONG_KEYWORDS = [
    "유료광고",
    "유료 광고",
    "paid promotion",
    "includes paid promotion",
    "#광고",
    "#협찬",
    "#유료광고",
    "#유료광고포함",
    "#광고포함",
    "#협찬포함",
    "#제공",
    "제공받아",
    "제공 받아",
    "sponsored by",
]

# 약한 신호: 같은 문장의 내돈내산 표식이 있으면 제외한다.
WEAK_KEYWORDS = ["협찬", "제공", "PPL", "제휴", "sponsored", "브랜디드"]

# 브랜드 후보에서 제외할 일반 해시태그 (소문자 비교)
GENERIC_HASHTAGS = {
    "광고",
    "협찬",
    "유료광고",
    "유료광고포함",
    "광고포함",
    "협찬포함",
    "제공",
    "체험단",
    "ppl",
    "제휴",
    "sponsored",
    "브랜디드",
    "ad",
    "내돈내산",
    "브이로그",
    "vlog",
    "일상",
    "쇼핑",
    "리뷰",
    "review",
    "언박싱",
    "unboxing",
    "먹방",
    "mukbang",
    "shorts",
    "쇼츠",
    "운동",
    "다이어트",
    "헬스",
    "건강",
    "루틴",
    "여행",
    "캠핑",
    "음식",
    "뷰티",
    "패션",
}

_HASHTAG_RE = re.compile(r"#([가-힣A-Za-z0-9_]+)")
_DISCLOSURE_HASHTAGS = {k.lower() for k in STRONG_KEYWORDS if k.startswith("#")} | {
    "#ppl",
    "#sponsored",
    "#브랜디드",
    "#제휴",
}
_RETAINED_HASHTAGS = _DISCLOSURE_HASHTAGS | {"#내돈내산"}
_DISCLOSURE = r"(?:유료\s*광고|광고|협찬|제공|(?<![A-Za-z0-9_])PPL(?![A-Za-z0-9_]))"
_NEGATIVE_END = (
    r"(?:아니|아님|아닙|아닌|없|안\s*(?:받|하)|"
    r"(?:포함(?:하|되)?|제공받|받|진행하)(?:고\s*있|어\s*있)?지\s*않)"
)
_NEGATED_DISCLOSURE_RE = re.compile(
    rf"#?{_DISCLOSURE}(?:[이가은는을를도])?\s*"
    rf"(?:(?:[,/]|및|와|과)?\s*{_DISCLOSURE}(?:[이가은는을를도])?\s*)*"
    rf"{_NEGATIVE_END}",
    re.IGNORECASE,
)
_PREFIX_NEGATION_RE = re.compile(rf"(?:노|무|비)\s*{_DISCLOSURE}", re.IGNORECASE)
_EN_NEGATION_RE = re.compile(
    r"\b(?:not|no|without|never)\s+"
    r"(?:(?:a|any|includes?|including|contains?|containing|have|has)\s+)*"
    r"(?:paid\s+promotion|sponsored(?:\s+by)?|sponsorship|PPL)\b",
    re.IGNORECASE,
)
_CONTACT_SIGNAL = rf"(?:{_DISCLOSURE}|제휴|브랜디드)"
_AD_CONTACT_RE = re.compile(
    rf"{_CONTACT_SIGNAL}(?:\s*(?:[/·,&]|및|와|과)?\s*{_CONTACT_SIGNAL})*"
    r"\s*(?:관련\s*)?(?:문의|제안|연락|요청|제의)",
    re.IGNORECASE,
)
_SELF_PURCHASE_RE = re.compile(r"내\s*돈\s*내\s*산")
_NEGATED_SELF_PURCHASE_RE = re.compile(
    r"내\s*돈\s*내\s*산(?:[이가은는])?\s*(?:아님|아니|아닙|아닌)"
)
_CLAUSE_SPLIT_RE = re.compile(r"[.!?;,\n]+|하지만|그러나|다만|\bbut\b", re.IGNORECASE)
_BRAND_TOKEN = r"[가-힣A-Za-z0-9][가-힣A-Za-z0-9&·._-]{1,39}?"
_AD_SIGNAL = (
    r"(?:유료\s*광고|광고|협찬|제공|"
    r"(?<![A-Za-z0-9_])(?:PPL|paid\s+promotion)(?![A-Za-z0-9_]))"
)
_BRACKET_AD_RE = re.compile(
    r"[【\[\(](?P<brand>[가-힣A-Za-z0-9&·. -]{2,40})[】\]\)]\s*"
    rf"(?P<signal>{_AD_SIGNAL})",
    re.IGNORECASE,
)
_PREFIX_AD_RE = re.compile(
    rf"(?<![가-힣A-Za-z0-9_#])(?P<brand>{_BRAND_TOKEN})"
    rf"(?:으로부터|로부터|에서|의)?[^\S\r\n]*{_AD_SIGNAL}",
    re.IGNORECASE,
)
_COLLABORATION_RE = re.compile(
    rf"(?<![가-힣A-Za-z0-9_#])(?P<brand>{_BRAND_TOKEN})(?:와|과)\s*함께"
    rf"[^.!?\n]{{0,40}}?{_AD_SIGNAL}",
    re.IGNORECASE,
)
_SPONSORED_BY_RE = re.compile(
    r"\bsponsored\s+by\s+(?P<brand>[A-Za-z0-9][A-Za-z0-9&·._-]+)",
    re.IGNORECASE,
)
_GENERIC_CANDIDATES = GENERIC_HASHTAGS | {
    "본",
    "영상",
    "영상은",
    "이영상은",
    "제품",
    "제품을",
    "제품은",
    "상품",
    "상품을",
    "정보",
    "정보를",
    "서비스",
    "서비스를",
    "브랜드",
    "업체",
    "유료",
    "무상",
    "무상으로",
    "무료로",
    "제작한",
    "포함",
    "포함한",
    "포함하는",
    "진행한",
}


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


def _mask(match: re.Match) -> str:
    # 줄 경계를 유지해 한 문장의 부정이 다른 고지까지 지우지 않게 한다.
    return re.sub(r"[^\n]", " ", match.group())


def _positive_text(text: str) -> str:
    text = _HASHTAG_RE.sub(
        lambda m: m.group() if m.group().lower() in _RETAINED_HASHTAGS else _mask(m),
        text or "",
    )
    for pattern in (
        _NEGATED_DISCLOSURE_RE,
        _PREFIX_NEGATION_RE,
        _EN_NEGATION_RE,
        _NEGATED_SELF_PURCHASE_RE,
        _AD_CONTACT_RE,
    ):
        text = pattern.sub(_mask, text)
    return text


def _keyword_pattern(keyword: str) -> re.Pattern:
    pattern = re.escape(keyword).replace(r"\ ", r"\s+")
    if keyword.startswith("#"):
        pattern += r"(?![가-힣A-Za-z0-9_])"
    else:
        # 영문 토큰 경계로 Apple/unsponsored 등의 부분 문자열을 제외한다.
        pattern = rf"(?<![A-Za-z0-9_]){pattern}(?![A-Za-z0-9_])"
    return re.compile(pattern, re.IGNORECASE)


_KEYWORD_PATTERNS = {k: _keyword_pattern(k) for k in STRONG_KEYWORDS + WEAK_KEYWORDS}


def _matched_keywords(text: str, keywords: list[str]) -> list[str]:
    return [k for k in keywords if _KEYWORD_PATTERNS[k].search(text)]


def detect(text: str) -> tuple[bool, list[str]]:
    """유료광고 여부와 매칭된 키워드를 반환한다."""
    positive = _positive_text(text)
    matched_strong = _matched_keywords(_normalize(positive), STRONG_KEYWORDS)
    for match in _BRACKET_AD_RE.finditer(positive):
        if "광고" in match.group("signal"):
            matched_strong.append("광고")
    if matched_strong:
        return True, sorted(set(matched_strong))
    matched_weak: list[str] = []
    for clause in _CLAUSE_SPLIT_RE.split(positive):
        if _SELF_PURCHASE_RE.search(clause):
            continue
        keywords = _matched_keywords(_normalize(clause), WEAK_KEYWORDS)
        # '제공'만 있으면 일상적인 정보/서비스 제공일 수 있으므로 제외한다.
        if keywords != ["제공"]:
            matched_weak.extend(keywords)
    if matched_weak:
        return True, sorted(set(matched_weak))
    return False, []


def is_paid_ad(title: str, description: str) -> tuple[bool, list[str]]:
    return detect(f"{title or ''}\n{description or ''}")


def extract_advertisers(title: str, description: str, limit: int = 5) -> list[str]:
    """광고·협찬 관계가 명시된 문구에서만 광고주 후보를 반환한다.

    해시태그는 게임명, 채널명, 리뷰 대상일 수 있으므로 고지와 같은 줄에
    있어도 광고주의 근거로 사용하지 않는다. 근거가 없으면 빈 목록을 반환한다.
    """
    if limit <= 0:
        return []
    text = f"{title or ''}\n{description or ''}"
    candidates: list[str] = []
    seen: set[str] = set()

    def add(brand: str) -> None:
        brand = _normalize(brand).strip(" .·_-")
        key = brand.casefold()
        if (
            len(brand) >= 2
            and not brand.isdigit()
            and key not in seen
            and key not in _GENERIC_CANDIDATES
            and not _SELF_PURCHASE_RE.search(brand)
            and not _NEGATED_DISCLOSURE_RE.search(brand)
            and not _PREFIX_NEGATION_RE.search(brand)
        ):
            seen.add(key)
            candidates.append(brand)

    positive = _positive_text(text)
    for pattern in (_BRACKET_AD_RE, _COLLABORATION_RE, _SPONSORED_BY_RE, _PREFIX_AD_RE):
        for match in pattern.finditer(positive):
            add(match.group("brand"))

    return candidates[:limit]


def evidence_excerpt(title: str, description: str, keywords: list[str], limit: int = 500) -> str:
    """고지 문구가 들어간 줄만 발췌한다."""
    patterns = [_keyword_pattern(k) for k in keywords or ["광고", "협찬"]]
    lines: list[str] = []
    for line in f"{title or ''}\n{description or ''}".splitlines():
        clean = line.strip()
        if (
            clean
            and detect(clean)[0]
            and any(pattern.search(_normalize(_positive_text(clean))) for pattern in patterns)
        ):
            lines.append(clean)
    if not lines:
        first = _normalize(description) or _normalize(title)
        return first[:limit]
    return " / ".join(lines)[:limit]
