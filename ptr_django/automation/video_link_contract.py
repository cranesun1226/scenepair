"""영상 광고 연결의 서버 재검증. 기업·로고 검증과 공개 설정은 별도다."""

from datetime import datetime, timedelta, timezone

from automation.video_evidence import ground_review, retrieve_evidence


def checked_link(record, index):
    links = record.get("video_links")
    if not isinstance(links, list) or not 0 <= index < len(links) <= 6:
        raise ValueError("invalid_video_link")
    from automation.promotion_contract import BASIS, checked_promotion

    if isinstance(links[index], dict) and links[index].get("link_basis") == BASIS:
        return checked_promotion(record, links[index])
    sources = record.get("transcript_source")
    transcript = ""
    if sources is not None:
        if (
            not isinstance(sources, dict)
            or sources.get("video_id") != record.get("video_id")
            or sources.get("provider") not in {"youtube_native", "supadata_native", "native_export"}
        ):
            raise ValueError("invalid_transcript_source")
        checked = datetime.fromisoformat(sources["checked_at"])
        now = datetime.now(timezone.utc)
        if checked.tzinfo is None or not now - timedelta(days=30) < checked <= now + timedelta(
            minutes=5
        ):
            raise ValueError("expired_transcript_source")
        transcript = sources.get("text")
        if not isinstance(transcript, str) or len(transcript) > 150000:
            raise ValueError("invalid_transcript_source")
    links = record.get("video_links")
    if not isinstance(links, list) or not 0 <= index < len(links) <= 6:
        raise ValueError("invalid_video_link")
    finding = links[index]
    if (
        finding.get("relation") != "ADVERTISEMENT"
        or finding.get("verification", {}).get("verdict") != "SUPPORTED"
    ):
        raise ValueError("unverified_video_link")
    bundle = retrieve_evidence(record, transcript)
    grounded = ground_review(bundle, {"findings": [finding]})["findings"][0]
    if not grounded.get("link_evidence"):
        raise ValueError("missing_video_link_evidence")
    excerpt = "\n".join(
        grounded["link_evidence"][role]["excerpt"] for role in ("target", "disclosure", "bridge")
    )
    if len(excerpt) > 1000:
        raise ValueError("video_link_excerpt_too_large")
    return grounded, excerpt
