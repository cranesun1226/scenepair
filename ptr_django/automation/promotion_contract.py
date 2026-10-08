"""영상 유료 표시와 제작자 홍보·링크를 연결하는 검수 후보 계약."""

import ipaddress
import re
from urllib.parse import parse_qs, urlsplit

from automation.automatic_contract import brand_boundary, canonical, relation_source
from automation.video_evidence import resolve_excerpt

BASIS = "VIDEO_FLAG_PROMOTION"
URL = re.compile(r"https?://[^\s<>]+")
EXCLUDED = {
    "youtube.com",
    "youtu.be",
    "instagram.com",
    "facebook.com",
    "twitter.com",
    "x.com",
    "tiktok.com",
    "discord.gg",
    "discord.com",
    "pf.kakao.com",
}


def external_url(value):
    """원문 URL만 사용한다. YouTube 공개 redirect의 목적지만 복원한다."""
    value = value.rstrip(").,。")
    parsed = urlsplit(value)
    host = (parsed.hostname or "").lower()
    if host in {"youtube.com", "www.youtube.com"} and parsed.path == "/redirect":
        value = parse_qs(parsed.query).get("q", [""])[0]
        parsed = urlsplit(value)
        host = (parsed.hostname or "").lower()
    if parsed.scheme not in {"http", "https"} or parsed.username or parsed.password:
        return None
    if not host or "." not in host or host.endswith((".local", ".localhost", ".internal")):
        return None
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        return None
    if any(host == domain or host.endswith("." + domain) for domain in EXCLUDED):
        return None
    return value


def promotion_links(record):
    """관계 원문에서 링크 위치를 다시 계산한다. 파생 link_candidates는 신뢰하지 않는다."""
    fields = ["description"] + [
        f"creator_comment:{i}"
        for i, source in enumerate(record.get("supplemental_sources", [])[:4])
        if isinstance(source, dict) and source.get("kind") == "creator_comment"
    ]
    links = []
    for field in fields:
        text = relation_source(record, field)
        if not isinstance(text, str):
            continue
        for match in list(URL.finditer(text))[:50]:
            try:
                url = external_url(match[0])
            except ValueError:
                continue
            if url is None:
                continue
            item = {"source_field": field, "url": url}
            if item not in links:
                links.append(item)
    return links[:24]


def brand_matches_excerpt(brand, excerpt):
    if not isinstance(brand, str) or not isinstance(excerpt, str):
        return False
    return bool(
        re.search(brand_boundary(brand), canonical(excerpt))
        or re.search(
            r"(?<!\w)"
            + re.escape(canonical(brand))
            + r"(?=(?:입니다|이에요|예요|이라고|이라는|이란|이다|으로부터|로부터|에서는|에서|에게|으로|부터|까지|은|는|이|가|을|를|의|와|과|로|도|만)(?:$|[^\w]))",
            canonical(excerpt),
        )
    )


def checked_promotion(record, finding, *, verified=True):
    """고지 문구를 요구하지 않는다. 영상 표시·실제 홍보 원문·링크를 재검증한다."""
    if record.get("paid_promotion") is not True or finding.get("link_basis") != BASIS:
        raise ValueError("missing_video_paid_flag")
    if finding.get("relation") != "ADVERTISEMENT":
        raise ValueError("invalid_promotion_relation")
    if verified and (
        finding.get("verification", {}).get("verdict") != "SUPPORTED"
        or finding.get("verification", {}).get("role") != "PROMOTED_TARGET"
    ):
        raise ValueError("unverified_promotion")
    proof = finding.get("promotion_proof")
    if not isinstance(proof, dict) or set(proof) != {
        "source_field",
        "link_source_field",
        "excerpt",
        "url",
    }:
        raise ValueError("invalid_promotion_proof")
    field = proof["source_field"]
    if not isinstance(field, str) or not (
        field in {"title", "description"} or re.fullmatch(r"creator_comment:\d+", field)
    ):
        raise ValueError("invalid_promotion_source")
    source = relation_source(record, field)
    excerpt, brand = proof["excerpt"], finding.get("brand")
    if (
        not isinstance(source, str)
        or not isinstance(excerpt, str)
        or not 1 <= len(excerpt) <= 1000
        or not isinstance(brand, str)
        or not 1 <= len(brand) <= 120
        or not brand_matches_excerpt(brand, excerpt)
    ):
        raise ValueError("ungrounded_promotion")
    excerpt = resolve_excerpt(source, excerpt)
    proof = {**proof, "excerpt": excerpt}
    if {"source_field": proof["link_source_field"], "url": proof["url"]} not in promotion_links(
        record
    ):
        raise ValueError("ungrounded_promotion_link")
    from automation.promotion_identity import checked_related_promotions

    checked_related_promotions(record, finding)
    return {
        **finding,
        "promotion_proof": proof,
        "compensation": "UNSPECIFIED",
        "relationship_inferred": True,
        "evidence": {"source": proof["source_field"], "text": excerpt},
    }, excerpt
