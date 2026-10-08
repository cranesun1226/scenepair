"""선택적인 제작자 소유·홍보명 통합. 불명확하면 원래 후보를 보존한다."""

from copy import deepcopy

from automation.automatic_contract import canonical, relation_source
from automation.video_evidence import resolve_excerpt

IDENTITY_KINDS = {"SERVICE_ALIAS", "BRAND_PRODUCT", "SAME_ENTITY"}


def context_segments(record, fields):
    segments = []
    for field in fields:
        source = relation_source(record, field) or ""
        for paragraph in source[:16000].splitlines(keepends=True):
            # 길이가 긴 원문은 문장 경계 근처에서 자른다. 전체 원문만 사용한다.
            for start in range(0, len(paragraph), 900):
                text = paragraph[start : start + 900].strip()
                if text:
                    segments.append({"id": len(segments), "source_field": field, "excerpt": text})
            if len(segments) >= 160:
                return segments[:160]
    return segments


def selected_proofs(segments, indexes):
    if not isinstance(indexes, list) or not 1 <= len(indexes) <= 6:
        return []
    if any(type(i) is not int or not 0 <= i < len(segments) for i in indexes):
        return []
    return [
        {"source_field": segments[i]["source_field"], "excerpt": segments[i]["excerpt"]}
        for i in dict.fromkeys(indexes)
    ]


def checked_identity_proofs(record, proofs):
    if not isinstance(proofs, list) or not 1 <= len(proofs) <= 6:
        raise ValueError("invalid_identity_proofs")
    checked = []
    for proof in proofs:
        if not isinstance(proof, dict) or set(proof) != {"source_field", "excerpt"}:
            raise ValueError("invalid_identity_proof")
        field, excerpt = proof["source_field"], proof["excerpt"]
        if not isinstance(field, str) or field.startswith("video_link:"):
            raise ValueError("invalid_identity_source")
        source = relation_source(record, field)
        if (
            not isinstance(source, str)
            or not isinstance(excerpt, str)
            or not 0 < len(excerpt) <= 1000
        ):
            raise ValueError("invalid_identity_excerpt")
        checked.append({"source_field": field, "excerpt": resolve_excerpt(source, excerpt)})
    return checked


def names_linked_in_proof(proofs, left, right):
    from automation.promotion_contract import brand_matches_excerpt

    # 분산된 이름의 공존이나 접두사만으로 같은 운영 주체를 만들지 않는다.
    return any(
        brand_matches_excerpt(left, proof["excerpt"])
        and brand_matches_excerpt(right, proof["excerpt"])
        for proof in proofs
    )


def consolidate_promotions(record, findings, segments):
    """같은 영상의 조사 단위를 합친다. 공식 법인 별칭을 자동 승인하지 않는다."""
    by_index = {f["verification"]["index"]: f for f in findings}
    groups = {}
    for finding in findings:
        check = finding["verification"]
        target = check.get("same_advertiser_as", -1)
        representative = by_index.get(target) if type(target) is int else None
        if representative is None or representative is finding:
            continue
        # 모델의 순환·연쇄 통합을 따라가지 않는다. 잘못된 통합은 원래 후보로 남긴다.
        if representative["verification"].get("same_advertiser_as", -1) not in {-1, target}:
            continue
        kind = check.get("identity_kind")
        proofs = selected_proofs(segments, check.get("identity_segments"))
        if kind not in IDENTITY_KINDS or not names_linked_in_proof(
            proofs, finding["brand"], representative["brand"]
        ):
            continue
        groups.setdefault(target, []).append((finding, kind, proofs))
    merged_indexes = {
        f["verification"]["index"] for members in groups.values() for f, _, _ in members
    }
    result = []
    for finding in findings:
        index = finding["verification"]["index"]
        if index in merged_indexes:
            continue
        members = groups.get(index, [])
        if members:
            finding = deepcopy(finding)
            finding["related_promotions"] = [
                {
                    **deepcopy(member),
                    "identity_to_representative": {"kind": kind, "evidence": proofs},
                }
                for member, kind, proofs in members
            ]
        result.append(finding)
    return result


def checked_related_promotions(record, finding):
    from automation.promotion_contract import checked_promotion

    members = finding.get("related_promotions", [])
    if not isinstance(members, list) or len(members) > 5:
        raise ValueError("invalid_related_promotions")
    names = {canonical(finding["brand"])}
    for member in members:
        if not isinstance(member, dict) or "related_promotions" in member:
            raise ValueError("nested_related_promotions")
        checked_promotion(record, member)
        name = canonical(member["brand"])
        if name in names:
            raise ValueError("duplicate_related_promotion")
        names.add(name)
        identity = member.get("identity_to_representative", {})
        if not isinstance(identity, dict) or identity.get("kind") not in IDENTITY_KINDS:
            raise ValueError("invalid_promotion_identity")
        proofs = checked_identity_proofs(record, identity.get("evidence"))
        if not names_linked_in_proof(proofs, member["brand"], finding["brand"]):
            raise ValueError("ungrounded_promotion_identity")
    return members
