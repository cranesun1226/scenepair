"""검수용 영상 내부 근거 검색. 서비스 후보 확정·공개 경로와 분리한다."""

import re

SIGNAL = re.compile(
    r"광고|협찬|지원|제공|수수료|커미션|할인|쿠폰|핫딜|무상|홍보|협업|콜라보|\bPPL\b|sponsor|commission",
    re.I,
)
DISCLOSURE = re.compile(
    r"#광고|유료\s*(?:광고|홍보|협찬)|제작비|광고비|paid\s+(?:promotion|partnership)", re.I
)
PPL_LABEL = re.compile(
    r"^(?:\[\d+:\d+(?::\d+)?\]\s*)?(?:\d+:\d+(?::\d+)?\s+)?[^\n]{1,60}\s+PPL\s*$", re.I | re.M
)
AD_SEGMENT = re.compile(
    r"(?:이|해당)\s*(?:영상|방송)[^\n]{0,80}광고\s*(?:입니다|영상|를\s*포함)|(?:첫|두|세)\s*번째\s*광고|광고\s*(?:하나|잠깐)\s*(?:듣|보)|PPL\s*(?:을|이|를)\s*(?:포함|진행)",
    re.I,
)


def has_disclosure(text):
    # PPL 단독 언급·업계 이야기 대신 라벨/진행 고지를 검색 후보로 삼는다.
    text = re.sub(r"(?m)^\[\d+:\d+(?::\d+)?\] ", "", text)
    return bool(DISCLOSURE.search(text) or PPL_LABEL.search(text) or AD_SEGMENT.search(text))


SEGMENT = re.compile(r"^\[(\d+:\d+(?::\d+)?)\] (.+)$")
CONTACT = re.compile(r"https?://\S+|[\w.+-]+@[\w.-]+\.[a-zA-Z]+")


def resolve_excerpt(text, excerpt):
    """줄바꿈·자막 시간표시만 정규화하고 저장은 실제 원문으로 한다."""
    if excerpt in text:
        return excerpt

    def normalize(value):
        skip = {
            i
            for m in re.finditer(r"(?m)^\[\d+:\d+(?::\d+)?\] ", value)
            for i in range(m.start(), m.end())
        }
        letters, positions = [], []
        for i, char in enumerate(value):
            if i in skip:
                continue
            if char.isspace():
                if not letters or letters[-1] == " ":
                    continue
                char = " "
            letters.append(char)
            positions.append(i)
        return "".join(letters), positions

    normalized, positions = normalize(text)
    query, _ = normalize(excerpt)
    matches = list(re.finditer(re.escape(query), normalized)) if query.strip() else []
    if len(matches) != 1:
        raise ValueError("ungrounded_link_excerpt")
    match = matches[0]
    return text[positions[match.start()] : positions[match.end() - 1] + 1]


def retrieve_evidence(record, transcript="", *, limit=16):
    """동일 영상의 원문만 검색하고 모델에 보낼 연락처·링크는 가린다.

    자동 자막은 오인식 가능한 검수 자료다. 검색 결과 없음은 광고 없음이 아니다.
    모델이 만든 인용을 저장하지 않고 선택한 실제 구간을 되돌려준다.
    """
    if not 1 <= limit <= 24:
        raise ValueError("invalid_evidence_limit")
    video_id = record["video_id"]
    documents = [("description", record.get("description", ""), False)]
    if transcript:
        header, _, body = transcript.partition("\n\n")
        if f"Video ID: {video_id}" not in header.splitlines() or not header.startswith(
            "YouTube transcript\n"
        ):
            raise ValueError("transcript_video_mismatch")
        documents.append(("native_transcript", body, True))
    from automation.automatic_contract import relation_source

    for index, source in enumerate(record.get("supplemental_sources", [])[:4]):
        field = f"creator_comment:{index}"
        text = relation_source(record, field)
        if source.get("kind") == "creator_comment" and text:
            documents.append((field, text, False))
    chunks = []
    oversize = 0
    for source, text, asr in documents:
        lines = text.splitlines()
        anchors = sorted(
            (i for i, line in enumerate(lines) if SIGNAL.search(line)),
            key=lambda i: (not has_disclosure(lines[i]), i),
        )
        covered = set()
        for i in anchors:
            start, end = max(0, i - 6), min(len(lines), i + 18)
            if i in covered:
                continue
            covered.update(range(start, end))
            raw = "\n".join(lines[start:end])
            if len(raw) > 3000:
                oversize += 1
                continue
            times = [m[1] for line in lines[start:end] if (m := SEGMENT.match(line))]
            chunks.append(
                {
                    "id": f"{source}:{start}:{end}",
                    "video_id": video_id,
                    "source": source,
                    "line_start": start + 1,
                    "line_end": end,
                    "start_time": times[0] if times else "",
                    "end_time": times[-1] if times else "",
                    "auto_generated": asr,
                    "disclosure_candidate": has_disclosure(raw),
                    "text": CONTACT.sub("[연락처·링크 생략]", raw),
                }
            )
    # 자동 자막에도 같은 고지 표현 검색을 적용한다.
    pools = [[c for c in chunks if c["source"] == source] for source, _, _ in documents]
    selected = []
    while any(pools) and len(selected) < limit:
        for pool in pools:
            if pool and len(selected) < limit:
                selected.append(pool.pop(0))
    return {
        "video_id": video_id,
        "transcript_available": bool(transcript),
        "retrieval_truncated": len(chunks) > limit or bool(oversize),
        "oversize_chunks_skipped": oversize,
        "chunks": selected,
        "absence_is_not_negative": True,
        "candidate_brands": [
            name
            for name in record.get("candidate_brands", [])[:10]
            if isinstance(name, str)
            and name
            and any(name.casefold() in text.casefold() for _, text, _ in documents)
        ],
    }


def ground_review(bundle, result):
    """LLM 결론은 제안으로 보관하고 존재하지 않는 출처는 거절한다."""
    chunks = {c["id"]: c for c in bundle["chunks"]}
    findings = result.get("findings")
    if not isinstance(findings, list) or len(findings) > 10:
        raise ValueError("invalid_review")
    grounded = []
    for chunk in chunks.values():
        if chunk.get("video_id") != bundle["video_id"]:
            raise ValueError("cross_video_evidence")
    for item in findings:
        if item.get("source_id") not in chunks or item.get("relation") not in {
            "ADVERTISEMENT",
            "SUPPORT",
            "AFFILIATE",
            "COMMERCIAL_SEGMENT",
            "UNRESOLVED",
        }:
            raise ValueError("invalid_review_source")
        evidence = chunks[item["source_id"]]
        brand = item.get("brand", "")
        if not brand or brand.casefold() not in evidence["text"].casefold():
            raise ValueError("ungrounded_review_brand")
        link = {}
        if "disclosure_source_id" in item:
            proofs = {}
            for role in ("target", "disclosure", "bridge"):
                source_id = item["source_id"] if role == "target" else item.get(role + "_source_id")
                excerpt = item.get(role + "_excerpt")
                if source_id not in chunks or not isinstance(excerpt, str) or not excerpt:
                    raise ValueError("ungrounded_link_excerpt")
                excerpt = resolve_excerpt(chunks[source_id]["text"], excerpt)
                proofs[role] = {"excerpt": excerpt, "source": chunks[source_id]}
            if brand.casefold() not in proofs["target"]["excerpt"].casefold():
                raise ValueError("ungrounded_link_target")
            if item.get("link_basis") not in {"DIRECT", "EXPLICIT_SCOPE", "NONE"}:
                raise ValueError("invalid_link_basis")
            if item["relation"] == "ADVERTISEMENT" and (
                item["link_basis"] == "NONE" or not has_disclosure(proofs["disclosure"]["excerpt"])
            ):
                raise ValueError("missing_link_disclosure")
            if item["relation"] == "ADVERTISEMENT":
                disclosure = proofs["disclosure"]
                text, excerpt = disclosure["source"]["text"], disclosure["excerpt"]
                offset = text.find(excerpt)
                beginning = text.rfind("\n", 0, offset) + 1
                ending = text.find("\n", offset + len(excerpt))
                # 자막은 하나의 부정 문장도 여러 시간 줄로 나눌 수 있다.
                for _ in range(2):
                    if ending < 0:
                        break
                    ending = text.find("\n", ending + 1)
                context = text[beginning : ending if ending >= 0 else len(text)]
                context = re.sub(r"(?m)^\[\d+:\d+(?::\d+)?\] ", "", context)
                if re.search(
                    r"(?:유료\s*(?:광고|홍보|협찬)|광고|PPL)\s*(?:가|이|는|은|을|를)?\s*(?:아니|아닙|아닌|없|포함하지)",
                    context,
                ):
                    raise ValueError("negated_link_disclosure")
            link = {"link_evidence": proofs}
        grounded.append({**item, **link, "evidence": evidence, "compensation": "UNSPECIFIED"})
    return {
        "video_id": bundle["video_id"],
        "status": "REVIEW_PROPOSAL" if grounded else "UNRESOLVED",
        "human_qa": "UNREVIEWED",
        "findings": grounded,
        "transcript_available": bundle["transcript_available"],
        "retrieval_truncated": bundle["retrieval_truncated"],
    }
