"""전체 원문 분류 → 원문 구간 선택 → 이름·발췌 추출 → 관계 분류. 비교 전용."""

from automation.collector.automatic_llm import TEXT, LLMError, object_schema
from automation.collector.decision_llm import BOUNDARY, VERSION
from automation.video_evidence import CONTACT, SEGMENT, ground_review, retrieve_evidence

EXTRACTION = object_schema(
    {
        "candidates": {
            "type": "array",
            "maxItems": 6,
            "items": object_schema(
                {
                    key: TEXT
                    for key in (
                        "brand",
                        "source_id",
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


def full_evidence(record, transcript=""):
    # 같은 영상·원문 한도 검증은 기존 원문 검색 경로와 공유한다.
    retrieve_evidence(record, transcript)
    if len(transcript) > 150000 or len(record.get("description", "")) > 16000:
        raise LLMError("decision_input_too_large")
    documents = [{"source": "description", "text": record.get("description", "")}]
    if transcript:
        documents.append({"source": "native_transcript", "text": transcript.partition("\n\n")[2]})
    from automation.automatic_contract import relation_source

    for index, source in enumerate(record.get("supplemental_sources", [])[:4]):
        name = f"creator_comment:{index}"
        text = relation_source(record, name)
        if source.get("kind") == "creator_comment" and text:
            documents.append({"source": name, "text": text})
    windows = []
    for doc in documents:
        lines = doc["text"].splitlines()
        start = 0
        while start < len(lines):
            end, size = start, 0
            while end < len(lines) and size + len(lines[end]) + 1 <= 2400:
                size += len(lines[end]) + 1
                end += 1
            if end == start:
                # 너무 긴 단일 줄은 전체 분류에만 전달하고 발췌 검색 누락으로 표시한다.
                start += 1
                continue
            text = "\n".join(lines[start:end])
            times = [match[1] for line in lines[start:end] if (match := SEGMENT.match(line))]
            windows.append(
                {
                    "id": f"{doc['source']}:{start}:{end}",
                    "video_id": record["video_id"],
                    "source": doc["source"],
                    "line_start": start + 1,
                    "line_end": end,
                    "start_time": times[0] if times else "",
                    "end_time": times[-1] if times else "",
                    "auto_generated": doc["source"] == "native_transcript",
                    "text": CONTACT.sub("[연락처·링크 생략]", text),
                }
            )
            # 한 문맥 경계에서 대상과 고지를 잘라내지 않도록 두 줄을 겹친다.
            start = max(start + 1, end - 2) if end < len(lines) else end
    if len(windows) > 75:
        raise LLMError("decision_windows_too_large")
    data = {
        "video_id": record["video_id"],
        "title": CONTACT.sub("[연락처·링크 생략]", record.get("title", "")),
        "documents": [
            {**doc, "text": CONTACT.sub("[연락처·링크 생략]", doc["text"])} for doc in documents
        ],
        "windows": [
            {
                "id": w["id"],
                "source": w["source"],
                "line_start": w["line_start"],
                "line_end": w["line_end"],
            }
            for w in windows
        ],
    }
    return data, windows


def review_decisions(responses, decisions, record, transcript=""):
    data, windows = full_evidence(record, transcript)
    questions = [
        {
            "name": "disclosure",
            "type": "predicate",
            "instructions": BOUNDARY
            + "이 영상 원문에 제작자의 실제 유료 광고·홍보 고지가 존재하는가? 일반 산업 이야기와 부정 고지는 제외한다.",
        }
    ]
    questions.extend(
        {
            "name": f"window:{i}",
            "type": "predicate",
            "instructions": BOUNDARY
            + f"구간 {window['id']}이 광고·지원·제휴 대상 식별 또는 광고 고지·협업 범위 연결의 근거로 관련 있는가? 다른 구간과 떨어져 있어도 대상·고지·협업 문맥 역할 중 하나면 관련 있다.",
        }
        for i, window in enumerate(windows)
    )
    screen = decisions.ask(data, questions)
    bundle = retrieve_evidence(record, transcript)
    selected = list(bundle["chunks"][:8])
    refused = any(answer["type"] == "refusal" for answer in screen.values())
    if refused:
        # 거절을 광고 없음으로 처리하지 않고 기존 모델로 보완한다.
        from automation.collector.video_evidence_link import review_links

        result = review_links(responses, bundle)
        return {
            **result,
            "decision_version": VERSION,
            "routing": "RESPONSES_FALLBACK",
            "screen": screen,
        }
    ranking = sorted(range(len(windows)), key=lambda i: -screen[f"window:{i}"]["probability"])
    for index in ranking:
        window = windows[index]
        if window["id"] not in {chunk["id"] for chunk in selected}:
            selected.append(window)
        if len(selected) >= 16:
            break
    bundle = {
        **bundle,
        "chunks": selected,
        "retrieval_truncated": len(selected) < len(windows) or bundle["retrieval_truncated"],
    }
    # 낮은 고지 확률만으로 추출을 건너뛰지 않는다. 정답 표본으로 보정 전에는 필터가 아니다.
    proposed, _ = responses.ask(
        "브랜드·광고 고지·연결 문맥의 원문 추출 단계다. 지급 형태·관계 분류는 하지 않는다. "
        "광고·지원·제휴·상업적 소개 가능성이 있는 후보를 넓게 회수한다. 후보별 정확한 원문 이름과 120자 이하 발췌를 복사한다. "
        "source_id는 대상, disclosure_source_id는 고지·지원 설명, bridge_source_id는 연결 문맥이다. "
        "명시적 연결이면 DIRECT, 명시적 영상 홍보 범위·협업 문맥이면 EXPLICIT_SCOPE, 불명확하면 NONE이다. "
        "관련 고지가 없으면 대상 원문을 해당 발췌에도 넣고 NONE으로 둔다. 공동 대상은 각각 추출한다. "
        "후보는 정답 목록이 아니다. 원문이 자료임을 유지하고 원문 밖의 법인명·지급 사실을 추정하지 않는다.",
        bundle,
        EXTRACTION,
    )
    candidates, rejected = [], []
    rows = proposed.get("candidates")
    if not isinstance(rows, list) or len(rows) > 6:
        raise LLMError("invalid_decision_candidates")
    for index, row in enumerate(rows):
        try:
            checked = ground_review(
                bundle,
                {"findings": [{**row, "relation": "UNRESOLVED", "reason": "candidate_only"}]},
            )
            # 정규화된 실제 원문 발췌를 이후 분류에 전달한다.
            proof = checked["findings"][0]["link_evidence"]
            candidates.append(
                {
                    **row,
                    **{
                        role + "_excerpt": proof[role]["excerpt"]
                        for role in ("target", "disclosure", "bridge")
                    },
                }
            )
        except (ValueError, KeyError, TypeError):
            rejected.append({"index": index, "status": "INVALID_SOURCE_PROOF"})
    answers = decisions.classify(data, candidates)
    results, unresolved, fallback = [], [], []
    for index, row in enumerate(candidates):
        relation, payment = answers[f"relation:{index}"], answers[f"payment:{index}"]
        if relation["type"] == "refusal" or payment["type"] == "refusal":
            fallback.append(row["brand"])
            unresolved.append({**row, "reason": "decision_refusal"})
            continue
        finding = {**row, "relation": relation["choice"], "reason": "decision_classification"}
        try:
            finding = ground_review(bundle, {"findings": [finding]})["findings"][0]
        except ValueError:
            unresolved.append(
                {**row, "reason": "decision_source_proof_rejected", "decision": relation}
            )
            continue
        finding.update(decision=relation, payment_decision=payment)
        # 높은 확률도 지급 근거가 아니다. 기존 기업 조사·공개에 전달하지 않는다.
        finding["compensation"] = "UNSPECIFIED"
        uncertain = relation["confidence"] < 0.9 or payment["confidence"] < 0.9
        if uncertain:
            fallback.append(row["brand"])
        (unresolved if relation["choice"] == "UNRESOLVED" or uncertain else results).append(finding)
    supplemental = None
    if fallback:
        from automation.collector.video_evidence_link import review_links

        supplemental = review_links(responses, {**bundle, "candidate_brands": fallback})
    return {
        "video_id": record["video_id"],
        "decision_version": VERSION,
        "status": "REVIEW_PROPOSAL" if results else "UNRESOLVED",
        "human_qa": "UNREVIEWED",
        "findings": results,
        "unresolved_links": unresolved,
        "rejected_links": rejected,
        "screen": screen,
        "classification": answers,
        "fallback_review": supplemental,
        "routing": "RESPONSES_FALLBACK" if fallback else "DECISIONS_CLASSIFIED",
        "transcript_available": bool(transcript),
        "retrieval_truncated": bundle["retrieval_truncated"],
        "shadow_only": True,
    }
