"""설명·제작자 댓글 보류만 추가 분석하고 기업 조사 가능한 연결 후보를 반환한다."""

from automation.automatic_contract import canonical
from automation.collector.automatic_llm import LLMError
from automation.collector.transcript_source import TranscriptUnavailable
from automation.collector.video_evidence_link import review_links
from automation.video_evidence import retrieve_evidence
from automation.video_link_contract import checked_link


def refine_relationships(record, relations, llm, transcript_fetch=None, *, infer_promotions=False):
    if any(r["kind"] == "PAID" for r in relations):
        return relations, {"status": "not_needed"}
    record["candidate_brands"] = [r["brand"] for r in relations[:10]]
    review = None
    promotion_review = None
    owned_names = set()
    if infer_promotions:
        from automation.collector.promotion_review import review_promotions

        try:
            review = review_promotions(llm, record)
        except LLMError as exc:
            if isinstance(exc, LLMError) and exc.provider_limited:
                raise
            review = {"findings": [], "promotion_review_failed": True, "reason": str(exc)}
        promotion_review = dict(review)
        owned_names = {
            canonical(f["brand"])
            for f in review.get("unresolved_links", [])
            if f.get("creator_ownership", {}).get("status") == "OWNED"
        }
        if review.get("status") == "SELF_PROMO_ONLY":
            record["video_links"] = []
            return [r for r in relations if canonical(r["brand"]) not in owned_names], {
                **review,
                "promotion_review": promotion_review,
            }
    if not review or not review["findings"]:
        promotion_failed = bool(review and review.get("promotion_review_failed"))
        review = review_links(llm, retrieve_evidence(record))
        if promotion_failed:
            review["promotion_review_failed"] = True
    advertisements = [
        f
        for f in review["findings"]
        if f["relation"] == "ADVERTISEMENT" and canonical(f["brand"]) not in owned_names
    ]
    if not advertisements and transcript_fetch is not None:
        try:
            record["transcript_source"] = transcript_fetch(record)
        except TranscriptUnavailable as exc:
            review["transcript_status"] = str(exc)
        else:
            try:
                review = review_links(
                    llm, retrieve_evidence(record, record["transcript_source"]["text"])
                )
            except (LLMError, ValueError) as exc:
                if isinstance(exc, LLMError) and exc.provider_limited:
                    raise
                review["transcript_status"] = "transcript_review_failed"
            advertisements = [
                f
                for f in review["findings"]
                if f["relation"] == "ADVERTISEMENT" and canonical(f["brand"]) not in owned_names
            ]
    if promotion_review is not None:
        review["promotion_review"] = promotion_review
    record["video_links"] = []
    recovered = []
    for candidate in advertisements[:6]:
        record["video_links"].append(candidate)
        index = len(record["video_links"]) - 1
        try:
            finding, excerpt = checked_link(record, index)
        except (ValueError, KeyError, TypeError):
            record["video_links"].pop()
            review.setdefault("contract_rejected_links", []).append(candidate)
            continue
        recovered.append(
            {
                "brand": finding["brand"],
                "product": ", ".join(
                    member["brand"] for member in finding.get("related_promotions", [])
                )[:300],
                "kind": "AD_LINK",
                "source_field": f"video_link:{index}",
                "excerpt": excerpt,
            }
        )
    names = {canonical(r["brand"]) for r in recovered}
    return (
        recovered
        + [
            r
            for r in relations
            if canonical(r["brand"]) not in names and canonical(r["brand"]) not in owned_names
        ]
    )[:10], review
