"""영상 원문에서 회사·브랜드·상품을 구분한다. 공식 법인 확정과 별개인 조사 후보."""

from automation.automatic_contract import canonical
from automation.collector.automatic_llm import TEXT, LLMError, object_schema
from automation.video_evidence import resolve_excerpt

KINDS = {"COMPANY", "BRAND", "PRODUCT", "PERSON", "PLACE", "UNKNOWN"}

IDENTITIES = object_schema(
    {
        "identities": {
            "type": "array",
            "maxItems": 12,
            "items": object_schema(
                {
                    "index": {"type": "integer"},
                    "kind": {"type": "string", "enum": sorted(KINDS)},
                    **{key: TEXT for key in ("entity_name", "source_id", "excerpt")},
                }
            ),
        }
    }
)


def organize_targets(llm, bundle, result):
    findings = list(result.get("findings", []))
    findings.extend((result.get("fallback_review") or {}).get("findings", []))
    findings = [f for f in findings if f.get("relation") == "ADVERTISEMENT"]
    # 중복 관계는 원문을 보존하고 같은 이름만 한 번 분류한다.
    unique = {}
    for item in findings:
        unique.setdefault(item["brand"], item)
    findings = list(unique.values())[:12]
    if not findings:
        return {**result, "target_groups": [], "target_identity_status": "NOT_NEEDED"}
    chunks = {c["id"]: c for c in bundle["chunks"]}
    # Decisions의 전체 원문 창에서 추출한 근거도 동일 영상 원문으로 포함한다.
    for finding in findings:
        for proof in finding.get("link_evidence", {}).values():
            chunk = proof["source"]
            if chunk.get("video_id") == bundle["video_id"]:
                chunks.setdefault(chunk["id"], chunk)
    compact = [
        {
            "index": index,
            **{
                key: finding[key]
                for key in (
                    "brand",
                    "relation",
                    "source_id",
                    "target_excerpt",
                    "disclosure_source_id",
                    "disclosure_excerpt",
                    "bridge_source_id",
                    "bridge_excerpt",
                    "link_basis",
                )
                if key in finding
            },
        }
        for index, finding in enumerate(findings)
    ]
    relevant = {
        proof["source"]["id"]
        for finding in findings
        for proof in finding.get("link_evidence", {}).values()
    }
    selected, size = [], 0
    for chunk in sorted(chunks.values(), key=lambda c: c["id"] not in relevant):
        if size + len(chunk["text"]) <= 40000:
            selected.append(chunk)
            size += len(chunk["text"])
    data = {"video_id": bundle["video_id"], "findings": compact, "chunks": selected}
    try:
        proposed, _ = llm.ask(
            "광고 관계는 바꾸지 않고 원문 명칭의 종류를 구분한다. 입력에 명시된 0부터 시작하는 index를 그대로 한 번씩 분류한다. "
            "kind는 COMPANY/BRAND/PRODUCT/PERSON/PLACE/UNKNOWN이다. 상품·카드 요금제·쇼핑몰 이름을 새 기업으로 세지 않는다. "
            "entity_name은 조사할 브랜드 또는 운영 기업의 실제 원문 명칭이다. 별칭이나 상품의 소속은 "
            "원문에 관계가 명시된 경우만 묶는다. 운영 회사가 명시된 상품·쇼핑몰은 entity_name을 해당 운영 회사명으로 둔다. 예를 들어 '회사 공식 온라인 숍'은 운영 관계지만 "
            "비교 제품·같은 목록·공동 광고만으로 소속을 추정하지 않는다. 국문/영문 이름도 관계 원문이 필요하다. "
            "확인 안 된 상품/출연자이면 entity_name을 빈 문자열로 남긴다. 회사 법인명은 추정하지 않는다. "
            "source_id와 160자 이하 발췌에 원래 이름 및 묶을 이름이 모두 존재해야 한다.",
            data,
            IDENTITIES,
        )
        rows = proposed.get("identities", [])
        if not isinstance(rows, list) or len(rows) != len(findings):
            raise LLMError("invalid_target_identities")
        accepted, seen, failed = [], set(), []
        for item in rows:
            index = item.get("index")
            if type(index) is not int or not 0 <= index < len(findings) or index in seen:
                raise LLMError("invalid_target_identities")
            seen.add(index)
            try:
                name, kind = item.get("entity_name"), item.get("kind")
                if kind not in KINDS or not isinstance(name, str) or len(name) > 200:
                    raise LLMError("invalid_target_identities")
                chunk = chunks.get(item.get("source_id"))
                if chunk is None or chunk.get("video_id") != bundle["video_id"]:
                    raise LLMError("invalid_target_identity_source")
                excerpt = item.get("excerpt")
                if not isinstance(excerpt, str) or not 1 <= len(excerpt) <= 160:
                    raise LLMError("invalid_target_identity_source")
                try:
                    excerpt = resolve_excerpt(chunk["text"], excerpt)
                except ValueError:
                    raise LLMError("invalid_target_identity_source") from None
                original = findings[index]["brand"]
                if original.casefold() not in excerpt.casefold() or (
                    name and name.casefold() not in excerpt.casefold()
                ):
                    raise LLMError("invalid_target_identity_source")
                if kind in {"PERSON", "UNKNOWN"} and name:
                    raise LLMError("invalid_target_identities")
                accepted.append({**item, "brand": original, "excerpt": excerpt})
            except LLMError as exc:
                failed.append(
                    {"index": index, "brand": findings[index]["brand"], "source_failure": str(exc)}
                )
        if not accepted:
            return {
                **result,
                "target_groups": [],
                "target_identity_status": "UNRESOLVED",
                "target_identity_failed": True,
                "target_identity_failures": failed,
                "unassigned_targets": [f["brand"] for f in findings],
            }
        # 두 이름의 단순 공존은 소속 증명이 아니므로 별도로 반증한다.
        check_schema = object_schema(
            {
                "checks": {
                    "type": "array",
                    "maxItems": 12,
                    "items": object_schema(
                        {"index": {"type": "integer"}, "verdict": TEXT, "reason": TEXT}
                    ),
                }
            }
        )

        checks, _ = llm.ask(
            "명칭 구분의 반증 검수다. 각 identity index를 한 번 검토한다. 원문에서 종류 및 entity_name과 "
            "원래 이름의 소속/별칭 관계가 명시되면 SUPPORTED, 다른 주체이면 DIFFERENT_TARGET, "
            "공존·비교 목록·추측·원문 부족이면 AMBIGUOUS다. 운영 회사가 명시된 상품·쇼핑몰을 자기 이름의 별도 기업처럼 두는 제안은 AMBIGUOUS다. 법인 확인과 광고 관계 판단은 하지 않는다.",
            {**data, "identities": accepted},
            check_schema,
        )
        checks = checks.get("checks", [])
        indices = [c.get("index") for c in checks if isinstance(c, dict)]
        if (
            len(checks) != len(accepted)
            or any(type(i) is not int for i in indices)
            or sorted(indices) != sorted(item["index"] for item in accepted)
        ):
            raise LLMError("invalid_target_identity_verification")
        groups, unassigned = {}, list(failed)
        for item in accepted:
            check = next(c for c in checks if c["index"] == item["index"])
            if check.get("verdict") not in {"SUPPORTED", "DIFFERENT_TARGET", "AMBIGUOUS"}:
                raise LLMError("invalid_target_identity_verification")
            if (
                check["verdict"] != "SUPPORTED"
                or not item["entity_name"]
                or (
                    item["kind"] == "PRODUCT"
                    and canonical(item["entity_name"]) == canonical(item["brand"])
                )
            ):
                unassigned.append(
                    {**item, "verification": check, "entity_status": "OPERATOR_UNCONFIRMED"}
                )
                continue
            key = canonical(item["entity_name"])
            group = groups.setdefault(
                key,
                {
                    "entity_name": item["entity_name"],
                    "observed_names": [],
                    "proofs": [],
                    "official_company_verified": False,
                },
            )
            group["observed_names"].append(item["brand"])
            group["proofs"].append({**item, "verification": check})
        return {
            **result,
            "target_groups": list(groups.values()),
            "unassigned_targets": unassigned,
            "target_identity_status": "PARTIAL" if failed else "REVIEW_PROPOSAL",
            "target_identity_failed": bool(failed),
            "target_identity_failures": failed,
            "entity_count_is_not_company_verification": True,
        }
    except (LLMError, ValueError, KeyError, TypeError) as exc:
        return {
            **result,
            "target_groups": [],
            "target_identity_status": "UNRESOLVED",
            "target_identity_failed": True,
            "target_identity_failure": str(exc)
            if isinstance(exc, LLMError)
            else "invalid_target_identities",
            "unassigned_targets": [f["brand"] for f in findings],
        }
