"""엄격한 유료 PPL 고지 판정. 외부 연결·브랜드 추론 없이 원문만 검사한다.

원본은 ptr_django/advertiser_research/ppl_policy.py. scripts/sync-ppl-policy로 수집기에 복사한다.
"""

import re

POLICY_VERSION = 2
REASONS = ("no_disclosure", "affiliate", "product_gift", "self_promotion", "negated", "unavailable")
PAID = r"유료\s*(?:광고|협찬)|paid\s+(?:advertisement|promotion|partnership|sponsorship)"
MARKER = re.compile(
    r"(?:[#＃]\s*유료\s*(?:광고|협찬)(?![가-힣A-Za-z])|[\[【(]\s*(?:" + PAID + r")\s*[\]】)])", re.I
)
NEGATIVE = re.compile(
    r"(?:유료\s*(?:광고|협찬)|광고비|제작비).{0,45}(?:아니|아닙|아님|없|않|받지|받은\s*것이\s*아|목적.{0,15}아니)"
    r"|(?:not|no|without).{0,25}(?:paid\s+(?:promotion|partnership|sponsorship|advertisement)|sponsored)"
    r"|(?:paid\s+(?:promotion|sponsorship)).{0,20}(?:not|never)",
    re.I,
)
REFERENCE = re.compile(
    r"(?:유료\s*(?:광고|협찬)).{0,30}(?:사례\s*분석|논란|사건|뉴스|의미|뜻|표시\s*(?:방법|설정)|고지\s*방법)"
    r"|(?:유료\s*(?:광고|협찬)).{0,20}(?:라고|라는).{0,10}(?:표현|문구|단어)"
    r"|(?:paid\s+(?:promotion|sponsorship|advertisement)).{0,20}(?:controversy|news|means|definition)",
    re.I,
)
AFFILIATE = re.compile(
    r"쿠팡\s*파트너스|쇼핑\s*커넥트|제휴\s*링크|수수료|affiliate|commission|coupa\.ng|파트너스\s*활동",
    re.I,
)
GIFT = re.compile(
    r"(?:제품|상품|서비스).{0,15}(?:무상|무료|제공받|제공\s*받|제공)|gifted|free\s+(?:product|service)",
    re.I,
)
SELF = re.compile(
    r"자체\s*광고|자사\s*(?:제품|광고|브랜드)|(?:제가|저희가|직접|본인이).{0,20}(?:운영|만든|제작한).{0,15}(?:브랜드|제품|쇼핑몰)|(?:제|저희)\s*브랜드|my\s+own\s+brand|our\s+own\s+(?:brand|product)",
    re.I,
)
# 고지에 직접 연결된 단일 브랜드만 추출한다. 제품명/해시태그는 기업 근거가 아니다.
BRAND = r"(?P<brand>[가-힣A-Za-z0-9][가-힣A-Za-z0-9&·._-]{0,79}?)"
NAMED = [
    re.compile(
        BRAND
        + r"(?:의|와의|과의)\s*유료\s*(?:광고|협찬)(?:가|를|을)?\s*(?:포함|진행|제작|입니다|임|영상|$)",
        re.I,
    ),
    re.compile(
        BRAND
        + r"(?:으로부터|로부터|에서)\s*(?:광고비|제작비|금전적\s*대가)(?:를|을)?\s*(?:받|지원|제공)",
        re.I,
    ),
    re.compile(
        r"paid\s+(?:partnership|sponsorship|advertisement)\s+(?:with|by|from)\s+"
        + BRAND
        + r"(?=$|[\s,.;!?])",
        re.I,
    ),
]
GENERIC = re.compile(
    r"^\s*유료\s*(?:광고|협찬)(?:배너)?(?:가|를|을|이)?\s*(?:포함|받아|받았|진행|입니다|임|영상)"
    r"|(?:영상|동영상|콘텐츠).{0,45}유료\s*(?:광고|협찬).{0,20}(?:제작|포함)"
    r"|(?:this\s+(?:video|content)|video).{0,35}(?:contains?|includes?).{0,20}(?:" + PAID + r")",
    re.I,
)


def classify(record):
    """{allowed, reason, disclosures}를 반환한다. API 표시·검색 경로는 입장 조건이 아니다."""
    if record.get("available", True) is not True:
        return {"allowed": False, "reason": "unavailable", "disclosures": []}
    title, description = record.get("title", ""), record.get("description", "")
    title = title if isinstance(title, str) else ""
    description = description if isinstance(description, str) else ""
    text = title + "\n" + description
    affiliate, gift, own = (
        bool(AFFILIATE.search(text)),
        bool(GIFT.search(text)),
        bool(SELF.search(text)),
    )
    proofs, negated = [], False
    for field, value in (("title", title), ("description", description)):
        offset = 0
        for line in value.splitlines(keepends=True):
            # 문장 단위로 부정을 적용하여 서로 다른 광고주 고지를 섞지 않는다.
            for sentence in re.finditer(r"[^\n.!?。]+(?:[.!?。]|$)", line):
                unit = sentence.group().strip()
                start = (
                    offset
                    + sentence.start()
                    + len(sentence.group())
                    - len(sentence.group().lstrip())
                )
                if NEGATIVE.search(unit):
                    negated = True
                    continue
                named = []
                for pattern in NAMED:
                    named.extend(match.group("brand") for match in pattern.finditer(unit))
                explicit = bool(named or MARKER.search(unit) or GENERIC.search(unit))
                if not explicit or SELF.search(unit) or REFERENCE.search(unit):
                    continue
                # 수수료/제품 제공이 있으면 독립된 브랜드의 유료 관계 고지가 필요하다.
                if (affiliate or gift or own) and (
                    not named or AFFILIATE.search(unit) or GIFT.search(unit)
                ):
                    continue
                for brand in dict.fromkeys(named or [""]):
                    proofs.append(
                        {
                            "source_field": field,
                            "excerpt": unit[:1000],
                            "offset": start,
                            "brand": brand,
                        }
                    )
            offset += len(line)
    if proofs:
        # 광고 없음 고지와 일반 #유료광고가 충돌하면 모호한 후보를 등록하지 않는다.
        if negated:
            proofs = [proof for proof in proofs if proof["brand"]]
        if proofs:
            return {"allowed": True, "reason": "", "disclosures": proofs}
    reason = (
        "negated"
        if negated
        else "self_promotion"
        if own
        else "affiliate"
        if affiliate
        else "product_gift"
        if gift
        else "no_disclosure"
    )
    return {"allowed": False, "reason": reason, "disclosures": []}
