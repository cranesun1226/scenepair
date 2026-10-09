"""멀리 떨어진 고지·대상·연결 문맥을 출처별로 검수한다."""

from automation.collector.automatic_llm import TEXT, LLMError, grounded_relation, object_schema
from automation.collector.video_evidence import ground_review

LINK_SCHEMA = object_schema(
    {
        "findings": {
            "type": "array",
            "maxItems": 6,
            "items": object_schema(
                {
                    key: TEXT
                    for key in (
                        "brand",
                        "source_id",
                        "relation",
                        "reason",
                        "target_excerpt",
                        "disclosure_source_id",
                        "disclosure_excerpt",
                        "bridge_source_id",
                        "bridge_excerpt",
                        "link_basis",
                    )
                }
            ),
        }
    }
)
CHECK_SCHEMA = object_schema(
    {
        "checks": {
            "type": "array",
            "maxItems": 6,
            "items": object_schema(
                {
                    "index": {"type": "integer"},
                    "verdict": TEXT,
                    "reason": TEXT,
                }
            ),
        }
    }
)
GUIDANCE = (
    "동일 영상의 광고 관계 검수다. 대상 근거, 광고 고지, 두 근거를 연결하는 문맥을 별도로 찾는다. "
    "대상의 소개와 제작 협업 설명은 앞에, 이 영상의 유료 홍보 고지는 뒤에 있을 수 있다. "
    "시간 차이 자체로 연결을 거부하지도, 같은 영상이라는 이유만으로 연결하지도 않는다. "
    "경품·비교 제품·장비·출연자·일반 광고 산업 이야기와 실제 홍보 대상을 구분한다. "
    "공동 협찬이면 각 주체를 빠짐없이 검토한다. 지원이라는 단어만 보지 말고 같은 유료 광고 제작 문장에 연결된 주체인지 판단한다. candidate_brands는 확인할 후보 목록이며 광고주 정답 목록이 아니다. 법인명은 추정하지 말고 대상의 원문 명칭을 쓴다. "
    "관계는 ADVERTISEMENT/SUPPORT/AFFILIATE/COMMERCIAL_SEGMENT/UNRESOLVED 중 하나다. "
    "광고는 #광고 또는 유료 광고/홍보 고지가 있어야 하며 광고심의필만으로는 부족하다. "
    "link_basis는 직접 연결 DIRECT, 영상의 명시적 홍보 범위와 협업 문맥 연결 EXPLICIT_SCOPE, "
    "그 외 NONE이다. 범위가 모호하거나 여러 제품 중 광고 대상이 불명확하면 광고로 확정하지 않는다. "
    "세 역할별 source id와 120자 이하의 짧은 정확한 발췌를 반환한다. 말줄임표나 문장 재작성 없이 원문을 복사한다. 같은 구간이 역할을 함께 맡아도 된다. "
    "광고 고지가 없는 비광고 관계는 관련 원문을 disclosure_excerpt에 두고 NONE으로 둔다. "
    "source_id는 대상 구간, disclosure_source_id는 고지 구간, bridge_source_id는 연결 문맥이다. "
    "자동 자막 오인식·출처 부족은 미확정이다. 현금 지급은 추정하지 않는다."
)


def review_links(llm, bundle):
    proposed, _ = llm.ask(GUIDANCE, bundle, LINK_SCHEMA)
    result = ground_review(bundle, {"findings": []})
    valid, rejected = [], []
    invalid = []
    findings = proposed.get("findings")
    if not isinstance(findings, list) or len(findings) > 6:
        raise ValueError("invalid_link_proposals")
    for index, item in enumerate(findings):
        try:
            checked = ground_review(bundle, {"findings": [item]})
        except ValueError:
            rejected.append({"index": index, "status": "INVALID_SOURCE_PROOF"})
            invalid.append(item)
            continue
        valid.append(item)
        result["findings"].extend(checked["findings"])
    # 잘못 베낀 인용만 한 번 보완하고 실제 원문 검증은 다시 수행한다.
    invalid = [
        item
        for item in invalid
        if not any(
            item.get("brand") == existing.get("brand")
            and item.get("relation") == existing.get("relation")
            for existing in valid
        )
    ]
    if invalid:
        try:
            repaired, _ = llm.ask(
                "인용 보완이다. 아래 제안 중 원문으로 확인 가능한 것만 반환한다. "
                "대상과 관계를 새로 추정하지 말고 각 source id와 정확한 짧은 발췌를 복사한다. "
                "문장 재작성·말줄임표·인용 창작을 하지 않는다. 원문에 근거가 없으면 제외한다.",
                {"bundle": bundle, "invalid_proposals": invalid},
                LINK_SCHEMA,
            )
            for item in repaired.get("findings", [])[:6]:
                if not any(
                    item.get("brand") == old.get("brand")
                    and item.get("relation") == old.get("relation")
                    for old in invalid
                ):
                    continue
                try:
                    checked = ground_review(bundle, {"findings": [item]})
                except ValueError:
                    continue
                if any(item["brand"].casefold() == old["brand"].casefold() for old in valid):
                    continue
                valid.append(item)
                result["findings"].extend(checked["findings"])
        except LLMError as exc:
            if isinstance(exc, LLMError) and exc.provider_limited:
                raise
            result["quote_repair_failed"] = True
    # 같은 명시적 유료 광고 제작 문장의 공동 지원 주체도 함께 검증한다.
    for index, item in enumerate(valid):
        if item["relation"] not in {"SUPPORT", "UNRESOLVED"}:
            continue
        source = result["findings"][index]["evidence"]
        candidate = {
            "brand": item["brand"],
            "product": "",
            "kind": "UNKNOWN",
            "source_field": "description",
            "excerpt": item["target_excerpt"],
        }
        try:
            direct = grounded_relation({"description": source["text"]}, candidate)
        except ValueError:
            continue
        if direct["kind"] != "PAID":
            continue
        upgraded = {
            **item,
            "relation": "ADVERTISEMENT",
            "link_basis": "DIRECT",
            "disclosure_source_id": item["source_id"],
            "bridge_source_id": item["source_id"],
            "disclosure_excerpt": direct["excerpt"],
            "bridge_excerpt": direct["excerpt"],
        }
        try:
            checked = ground_review(bundle, {"findings": [upgraded]})
        except ValueError:
            continue
        valid[index] = upgraded
        result["findings"][index] = checked["findings"][0]
    result.update(review_version=3, rejected_links=rejected)
    if not result["findings"]:
        return result
    try:
        checks, _ = llm.ask(
            "광고 관계 제안의 반증 검수다. 원문에서 대상/고지/연결문맥을 확인한다. "
            "서로 다른 구간이어도 홍보 범위가 명시적으로 연결되면 SUPPORTED, 다른 주체는 DIFFERENT_TARGET, "
            "누락·오인식·범위 모호함은 AMBIGUOUS다. 단순 공존·경품·심의필은 광고 관계 근거가 아니다. "
            "모든 finding index를 한 번씩 검토하고 원문으로 이유를 설명한다. 이전 제안은 정답이 아니다.",
            {"bundle": bundle, "proposals": valid},
            CHECK_SCHEMA,
        )
        rows = checks.get("checks", [])
        if not isinstance(rows, list) or len(rows) != len(result["findings"]):
            raise ValueError("incomplete_link_verification")
        indexed = {}
        for check in rows:
            index = check.get("index")
            if type(index) is not int or not 0 <= index < len(rows) or index in indexed:
                raise ValueError("invalid_link_verification_index")
            if check.get("verdict") not in {"SUPPORTED", "DIFFERENT_TARGET", "AMBIGUOUS"}:
                raise ValueError("invalid_link_verification_verdict")
            indexed[index] = check
    except (LLMError, ValueError) as exc:
        if isinstance(exc, LLMError) and exc.provider_limited:
            raise
        result.update(
            unresolved_links=result["findings"],
            findings=[],
            status="UNRESOLVED",
            verification_failed=True,
        )
        return result
    accepted, unresolved = [], []
    for index, item in enumerate(result["findings"]):
        item["verification"] = indexed[index]
        (
            accepted
            if indexed[index]["verdict"] == "SUPPORTED" and item["relation"] != "UNRESOLVED"
            else unresolved
        ).append(item)
    result.update(
        findings=accepted,
        unresolved_links=unresolved,
        status="REVIEW_PROPOSAL" if accepted else "UNRESOLVED",
        review_version=3,
    )
    return result
