"""설명·제작자 댓글 보류만 추가 분석하고 기업 조사 가능한 연결 후보를 반환한다."""

from automation.automatic_contract import canonical
from automation.collector.automatic_llm import LLMError
from automation.collector.transcript_source import TranscriptUnavailable
from automation.collector.video_evidence_link import review_links
from automation.video_evidence import retrieve_evidence
from automation.video_link_contract import checked_link


def refine_relationships(record, relations, llm, transcript_fetch=None):
    if any(r["kind"] == "PAID" for r in relations):
        return relations, {"status": "not_needed"}
    record["candidate_brands"] = [r["brand"] for r in relations[:10]]
    review = review_links(llm, retrieve_evidence(record))
    advertisements = [f for f in review["findings"] if f["relation"] == "ADVERTISEMENT"]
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
            except (LLMError, ValueError):
                review["transcript_status"] = "transcript_review_failed"
            advertisements = [f for f in review["findings"] if f["relation"] == "ADVERTISEMENT"]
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
                "product": "",
                "kind": "AD_LINK",
                "source_field": f"video_link:{index}",
                "excerpt": excerpt,
            }
        )
    names = {canonical(r["brand"]) for r in recovered}
    return (recovered + [r for r in relations if canonical(r["brand"]) not in names])[:10], review
