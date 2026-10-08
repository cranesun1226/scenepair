"""유료 표시와 브랜드 홍보·관련 링크로 광고주 후보를 찾는다. 지급은 별도다."""

import re
from copy import deepcopy
from urllib.parse import urlsplit

from automation.automatic_contract import canonical, relation_source
from automation.collector.automatic_llm import TEXT, LLMError, object_schema
from automation.promotion_contract import (
    BASIS,
    URL,
    brand_matches_excerpt,
    checked_promotion,
    external_url,
    promotion_links,
)
from automation.promotion_identity import consolidate_promotions, context_segments, selected_proofs
from automation.video_evidence import CONTACT

SCHEMA = object_schema(
    {
        "candidates": {
            "type": "array",
            "maxItems": 6,
            "items": object_schema(
                {
                    "brand": TEXT,
                    "source_field": TEXT,
                    "link_index": {"type": "integer"},
                    "kind": {
                        "type": "string",
                        "enum": ["PROMOTION", "SELF_PROMO", "AFFILIATE", "MENTION", "UNRESOLVED"],
                    },
                }
            ),
        },
    }
)
CHECKS = object_schema(
    {
        "checks": {
            "type": "array",
            "maxItems": 6,
            "items": object_schema(
                {
                    "index": {"type": "integer"},
                    "verdict": TEXT,
                    "reason": TEXT,
                    "creator_relation": {
                        "type": "string",
                        "enum": ["OWNED", "EXTERNAL", "UNKNOWN"],
                    },
                    "ownership_segments": {
                        "type": "array",
                        "maxItems": 6,
                        "items": {"type": "integer"},
                    },
                    "same_advertiser_as": {"type": "integer"},
                    "identity_kind": {
                        "type": "string",
                        "enum": ["NONE", "SERVICE_ALIAS", "BRAND_PRODUCT", "SAME_ENTITY"],
                    },
                    "identity_segments": {
                        "type": "array",
                        "maxItems": 6,
                        "items": {"type": "integer"},
                    },
                    "role": {
                        "type": "string",
                        "enum": [
                            "PROMOTED_TARGET",
                            "SALES_CHANNEL",
                            "DISTRIBUTION_CHANNEL",
                            "COMPONENT",
                            "SELF_PROMO",
                            "AFFILIATE",
                            "MENTION",
                            "UNRESOLVED",
                        ],
                    },
                }
            ),
        },
    }
)
GUIDANCE = (
    "YouTube API의 영상 유료광고 표시가 true인 영상이다. 설명과 검증된 제작자 댓글에서 "
    "실제로 홍보·추천·구매 안내하는 브랜드와 그 브랜드의 구매·서비스·행사 링크를 연결한다. "
    "브랜드를 광고 고지 문구와 직접 연결할 필요가 없고 별도의 유료광고 문구도 필수가 아니다. "
    "유료 표시와 구체적인 브랜드 홍보 및 관련 링크가 일관되면 PROMOTION 후보로 반환한다. "
    "할인·구매 혜택도 홍보 맥락이 될 수 있다. 링크 하나나 브랜드 일반 언급만으로는 부족하다. "
    "실제로 홍보하는 상품·브랜드·서비스와 판매처·배포 경로의 역할을 먼저 구분한다. "
    "책이나 상품의 구매처 목록은 그 상품의 판매 경로이며 판매처 각각의 광고를 의미하지 않는다. "
    "상품을 쇼핑몰에서 구매하도록 안내하는 경우 홍보 대상은 상품·브랜드이고 단순 쇼핑몰 표시는 SALES_CHANNEL이다. "
    "판매처 서비스 자체를 홍보하는 맥락이면 PROMOTION일 수 있으므로 특정 플랫폼 이름으로 일괄 제외하지 않는다. "
    "자사 콘텐츠의 전체 영상·다시보기 연결은 DISTRIBUTION_CHANNEL, 제품의 구성품·캐릭터·라이선스 표시는 COMPONENT로 구분한다. "
    "협업 상품이라는 이유만으로 구성 브랜드 각각을 별도 광고주로 늘리지 않는다. "
    "브랜드가 여러 개면 각 주체가 독립적인 홍보 대상인지 판단하고 링크의 상품과 실제 홍보 대상을 대조한다. "
    "관련 없는 SNS·연락처·영상 자료 링크, 경품만 언급된 주체, 비교 제품은 제외한다. "
    "SELF_PROMO/AFFILIATE/MENTION/UNRESOLVED도 구분하며 영상 표시를 이들 모두의 광고 확정으로 옮기지 않는다. "
    "자체 상품은 영상 제작자와 사업 주체가 같다는 근거가 있을 때 SELF_PROMO다. 인용문의 1인칭만으로 판단하지 않는다. "
    "홍보 대상으로 소개된 기업·브랜드명과 공식 온라인몰·서비스명·상품명은 같은 사업체처럼 보여도 실제 표기를 각각 관측한다. 이름 통합은 후단 검수에서 판단한다. "
    "기업·법인명으로 바꾸지 말고 실제 원문에 등장하는 brand 표기를 선택한다. "
    "source_field는 브랜드 홍보가 존재하는 원문 필드다. 링크는 다른 설명·제작자 댓글에 있어도 된다. link_index는 제공된 목록에서 선택한다. "
    "현금 지급·지급 금액·법인 정보는 추정하지 않는다."
)


def model_text(text):
    text = CONTACT.sub("[연락처 생략]", text)
    return re.sub(r"(?<!\w)(?:\d[ -]?){9,18}(?!\w)", "[연락·후원번호 생략]", text)


def model_source(record, field, links, *, excerpt=None):
    def label(match):
        try:
            url = external_url(match[0])
        except ValueError:
            return "[링크 생략]"
        for i, link in enumerate(links):
            if link == {"source_field": field, "url": url}:
                return f"[링크:{i}]"
        return "[링크 생략]"

    return model_text(
        URL.sub(label, relation_source(record, field) if excerpt is None else excerpt)
    )[:16000]


def source_excerpt(record, field, brand):
    if not isinstance(field, str) or not isinstance(brand, str) or not brand:
        raise ValueError("invalid_promotion_target")
    text = relation_source(record, field)
    if not isinstance(text, str):
        raise ValueError("invalid_promotion_source")
    for match in re.finditer(re.escape(brand), text, re.I):
        if any(url.start() <= match.start() < url.end() for url in URL.finditer(text)):
            continue
        start = text.rfind("\n", 0, match.start()) + 1
        end = text.find("\n", match.end())
        if end < 0:
            end = len(text)
        else:
            second = text.find("\n", end + 1)
            end = second if second >= 0 else len(text)
        following_url = next((url for url in URL.finditer(text, match.end(), end)), None)
        if following_url is not None:
            end = following_url.start()
        start = max(start, match.start() - 80)
        end = min(end, max(match.end(), start + 500))
        return text[start:end].strip()
    raise ValueError("ungrounded_promotion_brand")


def review_promotions(llm, record):
    links = promotion_links(record)
    result = {
        "video_id": record["video_id"],
        "findings": [],
        "unresolved_links": [],
        "rejected_links": [],
        "status": "UNRESOLVED",
        "human_qa": "UNREVIEWED",
    }
    if record.get("paid_promotion") is not True or not links:
        return result
    fields = ["title", "description"] + [
        f"creator_comment:{i}"
        for i, source in enumerate(record.get("supplemental_sources", [])[:4])
        if isinstance(source, dict)
        and source.get("kind") == "creator_comment"
        and relation_source(record, f"creator_comment:{i}") is not None
    ]
    segments = context_segments(record, fields)
    data = {
        "video_id": record["video_id"],
        "paid_promotion": True,
        "title": CONTACT.sub("[링크 생략]", record.get("title", ""))[:1000],
        "channel_name": record.get("channel_name", "")[:200],
        "documents": {field: model_source(record, field, links) for field in fields},
        "links": [
            {
                "index": i,
                "source_field": link["source_field"],
                "host": urlsplit(link["url"]).hostname,
                "path": urlsplit(link["url"]).path[:500],
            }
            for i, link in enumerate(links)
        ],
    }
    extraction_schema = deepcopy(SCHEMA)
    extraction_schema["properties"]["candidates"]["items"]["properties"]["source_field"] = {
        "type": "string",
        "enum": fields,
    }
    proposed, _ = llm.ask(GUIDANCE, data, extraction_schema)
    candidates = proposed.get("candidates")
    if not isinstance(candidates, list) or len(candidates) > 6:
        raise LLMError("invalid_promotion_candidates")
    valid, names = [], set()
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        try:
            index = candidate["link_index"]
            if type(index) is not int or not 0 <= index < len(links):
                raise ValueError("invalid_promotion_link_index")
            finding = {
                "brand": candidate["brand"],
                "relation": "ADVERTISEMENT",
                "link_basis": BASIS,
                "promotion_proof": {
                    "source_field": candidate["source_field"],
                    "link_source_field": links[index]["source_field"],
                    "excerpt": source_excerpt(
                        record, candidate["source_field"], candidate["brand"]
                    ),
                    "url": links[index]["url"],
                },
            }
            finding, _ = checked_promotion(record, finding, verified=False)
            if candidate.get("kind") not in {"PROMOTION", "SELF_PROMO"}:
                result["unresolved_links"].append(
                    {**finding, "reason": candidate.get("kind", "UNRESOLVED")}
                )
                continue
            key = canonical(finding["brand"])
            if key not in names:
                valid.append((finding, candidate))
                names.add(key)
        except (KeyError, TypeError, ValueError) as exc:
            result["rejected_links"].append(
                {
                    "status": "INVALID_PROMOTION_PROOF",
                    "reason": str(exc) if isinstance(exc, ValueError) else "invalid_candidate",
                    "candidate": candidate,
                }
            )
    if not valid:
        return result
    check_schema = deepcopy(CHECKS)
    check_properties = check_schema["properties"]["checks"]["items"]["properties"]
    check_properties["index"] = {"type": "integer", "enum": list(range(len(valid)))}
    check_properties["verdict"] = {
        "type": "string",
        "enum": ["SUPPORTED", "DIFFERENT_TARGET", "SELF_PROMO", "AFFILIATE", "UNRESOLVED"],
    }
    check_properties["same_advertiser_as"] = {"type": "integer", "enum": [-1, *range(len(valid))]}
    for name in ("ownership_segments", "identity_segments"):
        check_properties[name]["items"] = {"type": "integer", "enum": list(range(len(segments)))}
    data = {key: value for key, value in data.items() if key != "documents"}
    data["identity_context"] = [
        {
            "id": part["id"],
            "source_field": part["source_field"],
            "text": model_source(record, part["source_field"], links, excerpt=part["excerpt"]),
        }
        for part in segments
    ]
    response, _ = llm.ask(
        "광고주 추정의 독립 반증 검수다. 영상 유료광고 표시가 true이며 별도 고지 문구는 필수가 아니다. "
        "실제 원문의 브랜드 홍보와 선택된 링크가 같은 상품·사업 주체를 향하면 SUPPORTED다. "
        "role은 후보 brand의 역할이며 링크 사이트의 역할이 아니다. 홍보 대상인 책·상품·브랜드 후보는 판매처 링크를 사용해도 PROMOTED_TARGET이다. "
        "판매처를 경유한다는 이유만으로 실제 홍보 대상까지 DIFFERENT_TARGET이나 SALES_CHANNEL로 바꾸지 않는다. "
        "먼저 후보의 역할 role을 구분한다. 실제 홍보 대상은 PROMOTED_TARGET, 상품 구매처 나열의 판매처 후보는 SALES_CHANNEL, "
        "자사 전체 영상·다시보기·시청 링크는 DISTRIBUTION_CHANNEL, 구성품·캐릭터·라이선스 표시는 COMPONENT다. "
        "링크가 있다는 사실을 후보가 홍보 대상이라는 사실로 바꾸지 않는다. 후보 이름이 판매처일 뿐이고 다른 상품을 홍보하면 채택하지 않는다. "
        "서비스 자체의 장점·이용을 홍보할 때는 판매처도 PROMOTED_TARGET일 수 있으므로 업체 이름으로 판정하지 않는다. "
        "다른 상품의 판매 경로·배포 경로·구성품이면 role에 그대로 기록하고 UNRESOLVED로 둔다. "
        "할인·서비스 가입·구매 안내도 홍보다. 단순 링크나 일반 언급뿐이면 UNRESOLVED, "
        "다른 대상의 링크면 DIFFERENT_TARGET, 자체 홍보면 SELF_PROMO, 판매 수수료 안내만이면 AFFILIATE다. "
        "identity_context의 id를 선택하며 인용문을 재작성하지 않는다. creator_relation은 제작자의 직접 판매·운영·제작·출간·회원권인지 OWNED/EXTERNAL/UNKNOWN으로 판단한다. "
        "채널의 카페·자체 방송 시청권·제작자 출간물·자체 서비스 및 그 혜택은 소유 맥락을 함께 본다. 운영·판매·출간 주체의 실제 문맥을 ownership_segments로 선택한다. "
        "내·우리 같은 인용문의 1인칭, 링크가 카페라는 사실, 앰버서더라는 이유만으로 OWNED라고 하지 않는다. 채널 별칭은 제목과 설명의 실제 표기에서 확인한다. "
        "OWNED를 입증할 원문이 없으면 UNKNOWN이고 외부 광고 후보를 유지한다. EXTERNAL의 별도 확인이나 법인 조사 완료는 광고 후보 회수의 필수 조건이 아니다. "
        "같은 광고주의 브랜드·상품·공식 온라인몰·서비스 별칭이면 same_advertiser_as에 실제 대표 후보 index를 선택한다. 대표는 -1이고 원문 표기인 운영 브랜드를 우선한다. "
        "identity_kind는 SERVICE_ALIAS/BRAND_PRODUCT/SAME_ENTITY 중 관계를 선택하고 두 이름의 소속 관계를 보여주는 identity_segments를 선택한다. "
        "서로 다른 협업 기업, 리셀러·판매처, 같은 링크를 사용한다는 이유만으로는 통합하지 않는다. "
        "쇼핑몰 앰버서더 소개 뒤 다른 상품을 추천했다는 공존은 상품의 소속 증거가 아니다. 두 이름을 함께 적고 운영·브랜드·공식서비스·상품 관계를 밝히는 실제 구간을 선택한다. "
        "같은 회사의 공식 온라인몰이라는 소개는 소속 관계이지만 구매처와 판매 상품을 함께 언급한 목록은 아니다. 이름의 접두사가 같아도 임의 별칭으로 합치지 않는다. "
        "현재 소속 관계가 불명확하면 -1/NONE으로 각 후보를 유지하고 후속 공식 기업 검증에서 같은 법인이 확인되면 기업 객체를 재사용한다. "
        "기업 법인 확정과 이름 통합 제안은 별개다. 현금 지급은 판단하지 않는다. 모든 index를 한 번씩 검토한다.",
        {
            "evidence": data,
            "candidates": [dict(candidate, index=i) for i, (_, candidate) in enumerate(valid)],
        },
        check_schema,
    )
    checks = response.get("checks")
    if (
        not isinstance(checks, list)
        or len(checks) != len(valid)
        or any(not isinstance(c, dict) or type(c.get("index")) is not int for c in checks)
        or sorted(c["index"] for c in checks) != list(range(len(valid)))
        or any(
            c.get("verdict")
            not in {"SUPPORTED", "DIFFERENT_TARGET", "SELF_PROMO", "AFFILIATE", "UNRESOLVED"}
            for c in checks
        )
        or any(
            c.get("role")
            not in {
                "PROMOTED_TARGET",
                "SALES_CHANNEL",
                "DISTRIBUTION_CHANNEL",
                "COMPONENT",
                "SELF_PROMO",
                "AFFILIATE",
                "MENTION",
                "UNRESOLVED",
            }
            for c in checks
        )
    ):
        raise LLMError("invalid_promotion_verification")
    for i, (finding, _) in enumerate(valid):
        check = next(c for c in checks if c["index"] == i)
        finding["verification"] = check
        proofs = selected_proofs(segments, check.get("ownership_segments"))
        if not any(brand_matches_excerpt(finding["brand"], proof["excerpt"]) for proof in proofs):
            proofs = []
        ownership = check.get("creator_relation", "UNKNOWN")
        if ownership not in {"OWNED", "EXTERNAL", "UNKNOWN"}:
            ownership = "UNKNOWN"
        finding["creator_ownership"] = {
            "status": ownership if ownership != "OWNED" or proofs else "UNKNOWN",
            "evidence": proofs,
        }
        if ownership == "OWNED" and proofs:
            finding["verification"] = {**check, "verdict": "SELF_PROMO", "role": "SELF_PROMO"}
        elif (
            check.get("verdict") == "SELF_PROMO"
            and check.get("role") in {"SELF_PROMO", "PROMOTED_TARGET"}
        ) or (
            check.get("role") == "SELF_PROMO"
            and check.get("verdict") in {"SELF_PROMO", "SUPPORTED"}
        ):
            # 자체 홍보라는 추측만으로 원문에 존재하는 홍보 후보를 버리지 않는다.
            finding["ownership_review"] = check
            finding["verification"] = {**check, "verdict": "SUPPORTED", "role": "PROMOTED_TARGET"}
        if (
            finding["verification"]["verdict"] == "SUPPORTED"
            and finding["verification"].get("role") == "PROMOTED_TARGET"
        ):
            result["findings"].append(checked_promotion(record, finding)[0])
        else:
            result["unresolved_links"].append(finding)
    result["findings"] = consolidate_promotions(record, result["findings"], segments)
    result["status"] = "REVIEW_PROPOSAL" if result["findings"] else "UNRESOLVED"
    if (
        not result["findings"]
        and result["unresolved_links"]
        and not result["rejected_links"]
        and all(
            f.get("creator_ownership", {}).get("status") == "OWNED"
            for f in result["unresolved_links"]
        )
    ):
        result["status"] = "SELF_PROMO_ONLY"
    return result
