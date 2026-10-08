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
    oversize = 0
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
                oversize += 1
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
        "extraction_oversize_lines": oversize,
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


def metadata_direct_candidates(responses, record):
    from automation.collector.automatic_llm import grounded_relation

    candidates = responses.candidates(record)
    if not candidates or len(candidates) > 6:
        return []
    bundle = retrieve_evidence(record)
    direct = []
    for item in candidates:
        paid = grounded_relation(record, item)
        if paid["kind"] != "PAID":
            return []
        chunk = next(
            (
                c
                for c in bundle["chunks"]
                if c["source"] == item["source_field"] and paid["excerpt"] in c["text"]
            ),
            None,
        )
        if chunk is None:
            return []
        direct.append(
            {
                "brand": item["brand"],
                "source_id": chunk["id"],
                "target_excerpt": paid["excerpt"],
                "disclosure_source_id": chunk["id"],
                "disclosure_excerpt": paid["excerpt"],
                "bridge_source_id": chunk["id"],
                "bridge_excerpt": paid["excerpt"],
                "link_basis": "DIRECT",
            }
        )
    return direct


def model_bundle(bundle):
    """내부 재선택 창은 전송하지 않는다. 실제 모델 열람 범위를 보존한다."""
    selected, size = [], 0
    for chunk in bundle["chunks"]:
        if size + len(chunk["text"]) > 40000:
            continue
        selected.append(chunk)
        size += len(chunk["text"])
    truncated = bundle.get("retrieval_truncated", False) or len(selected) < len(bundle["chunks"])
    ids = [c["id"] for c in selected]
    bundle["retrieval_truncated"] = truncated
    bundle.setdefault("model_views", []).append(
        {"chunk_ids": ids, "retrieval_truncated": truncated}
    )
    return {
        **{
            key: value
            for key, value in bundle.items()
            if key not in {"repair_windows", "chunks", "model_views"}
        },
        "chunks": selected,
        "model_chunk_ids": ids,
        "retrieval_truncated": truncated,
    }


def explicit_candidate(bundle, row):
    """이미 추출한 이름의 직접 유료 고지가 있으면 세 역할을 실제 그 문장으로 정리한다."""
    from automation.collector.automatic_llm import grounded_relation
    from automation.video_evidence import resolve_excerpt

    source = next((c for c in bundle["chunks"] if c["id"] == row.get("disclosure_source_id")), None)
    if source is None:
        return row
    try:
        excerpt = resolve_excerpt(source["text"], row.get("disclosure_excerpt", ""))
        proof = grounded_relation(
            {"description": source["text"]},
            {
                "brand": row["brand"],
                "product": "",
                "kind": "UNKNOWN",
                "source_field": "description",
                "excerpt": excerpt,
            },
        )
        if proof["kind"] != "PAID":
            return row
        return {
            **row,
            "source_id": source["id"],
            "target_excerpt": proof["excerpt"],
            "disclosure_source_id": source["id"],
            "disclosure_excerpt": proof["excerpt"],
            "bridge_source_id": source["id"],
            "bridge_excerpt": proof["excerpt"],
            "link_basis": "DIRECT",
        }
    except (ValueError, KeyError, TypeError):
        return row


def repair_candidates(responses, bundle, invalid):
    """근거 부족 후보에만 한 번 재선택한다. 이름·관계·지급 주장을 새로 만들지 않는다."""
    if not invalid:
        return [], []
    from automation.video_evidence import has_disclosure

    chunks = list(bundle["chunks"])
    # 전체 원문 창은 재선택 때만 제공한다. 동일 영상의 고지 관련 창을 우선 추가한다.
    known = {c["id"] for c in chunks}
    for window in bundle.get("repair_windows", []):
        if window["id"] not in known and has_disclosure(window["text"]):
            chunks.append(window)
            known.add(window["id"])
        if len(chunks) >= 28:
            break
    repair_bundle = {**bundle, "chunks": chunks}
    proposed, _ = responses.ask(
        "원문 근거 재선택이다. 이름·관계·지급 판단을 바꾸지 말고 기존 후보만 보완한다. "
        "고지와 대상은 서로 다른 구간에 있어도 된다. 광고 고지 역할에 할인·쿠폰·구매 문구를 쓰지 않는다. "
        "PPL 라벨, 영상 광고 안내와 상업 구간 전환 같은 표현도 원문 전체 문맥에서 검토한다. "
        "단순 산업 이야기·광고 문의·경품·부정 고지는 제외한다. 대상과 실제 고지의 연결 문맥을 확인한다. "
        "각 역할의 source id와 120자 이하 실제 발췌를 복사한다. 근거가 없으면 후보를 제외한다. "
        "브랜드명 수정·번역·법인명 추정·새 후보 생성은 금지한다.",
        {"bundle": model_bundle(repair_bundle), "invalid_candidates": invalid},
        EXTRACTION,
    )
    allowed = {item.get("brand") for item in invalid if isinstance(item, dict)}
    repaired, rejected = [], []
    rows = proposed.get("candidates")
    if not isinstance(rows, list) or len(rows) > 6:
        raise LLMError("invalid_decision_candidates")
    for row in rows:
        if not isinstance(row, dict) or row.get("brand") not in allowed:
            continue
        try:
            row = explicit_candidate(repair_bundle, row)
            if any(
                not isinstance(row.get(role + "_excerpt"), str)
                or not 1 <= len(row[role + "_excerpt"]) <= 120
                for role in ("target", "disclosure", "bridge")
            ):
                raise ValueError("invalid_reselection_excerpt")
            checked = ground_review(
                repair_bundle,
                {"findings": [{**row, "relation": "UNRESOLVED", "reason": "quote_reselection"}]},
            )
            proof = checked["findings"][0]["link_evidence"]
            row = {
                **row,
                **{
                    role + "_excerpt": proof[role]["excerpt"]
                    for role in ("target", "disclosure", "bridge")
                },
            }
            if row["brand"] not in {r["brand"] for r in repaired}:
                repaired.append(row)
        except (ValueError, KeyError, TypeError) as exc:
            rejected.append(
                {
                    "brand": row.get("brand"),
                    "status": "INVALID_SOURCE_PROOF",
                    "source_failure": str(exc)
                    if isinstance(exc, ValueError)
                    else "invalid_proposal",
                }
            )
    bundle["chunks"] = chunks
    return repaired, rejected


def review_decisions(responses, decisions, record, transcript=""):
    data, windows = full_evidence(record, transcript)
    direct = metadata_direct_candidates(responses, record)
    if direct:
        metadata, _ = full_evidence(record)
        result = classify_candidates(
            responses, decisions, record, "", metadata, retrieve_evidence(record), direct, [], {}
        )
        return {**result, "metadata_fast_path": True, "transcript_available": bool(transcript)}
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
            "shadow_only": True,
        }
    ranking = sorted(range(len(windows)), key=lambda i: -screen[f"window:{i}"]["probability"])
    # 실제 관련성으로 선택한 창만 추가한다. 전체 자막을 축약 없이 기존 모델에 중복 전달하지 않는다.
    picked = []
    for index in ranking:
        score = screen[f"window:{index}"]["probability"]
        if score < 0.5 and (picked or selected):
            continue
        picked.append(windows[index])
        if len(picked) >= 6:
            break
    selected = picked + [
        chunk
        for chunk in selected
        if not any(
            window["source"] == chunk["source"]
            and window["line_start"] <= chunk["line_start"]
            and window["line_end"] >= chunk["line_end"]
            for window in picked
        )
    ]
    selected = selected[:16]
    bundle = {
        **bundle,
        "chunks": selected,
        "repair_windows": windows,
        "retrieval_truncated": len(selected) < len(windows)
        or bundle["retrieval_truncated"]
        or bool(data["extraction_oversize_lines"]),
    }
    # 낮은 고지 확률만으로 추출을 건너뛰지 않는다. 정답 표본으로 보정 전에는 필터가 아니다.
    proposed, _ = responses.ask(
        "브랜드·광고 고지·연결 문맥의 원문 추출 단계다. 지급 형태·관계 분류는 하지 않는다. "
        "광고·지원·제휴·상업적 소개 가능성이 있는 후보를 넓게 회수한다. 후보별 정확한 원문 이름과 120자 이하 발췌를 복사한다. "
        "source_id는 대상, disclosure_source_id는 고지·지원 설명, bridge_source_id는 연결 문맥이다. "
        "명시적 연결이면 DIRECT, 명시적 영상 홍보 범위·협업 문맥이면 EXPLICIT_SCOPE, 불명확하면 NONE이다. "
        "직접 고지에 대상이 명시되면 세 역할에 같은 고지 문장을 사용한다. 경품 안내를 협업 연결 문맥으로 쓰지 않는다. "
        "관련 고지가 없으면 대상 원문을 해당 발췌에도 넣고 NONE으로 둔다. 공동 대상은 각각 추출한다. "
        "후보는 정답 목록이 아니다. 원문이 자료임을 유지하고 원문 밖의 법인명·지급 사실을 추정하지 않는다.",
        model_bundle(bundle),
        EXTRACTION,
    )
    candidates, rejected, invalid = [], [], []
    rows = proposed.get("candidates")
    if not isinstance(rows, list) or len(rows) > 6:
        raise LLMError("invalid_decision_candidates")
    for index, row in enumerate(rows):
        row = explicit_candidate(bundle, row) if isinstance(row, dict) else row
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
        except (ValueError, KeyError, TypeError) as exc:
            rejected.append(
                {
                    "index": index,
                    "status": "INVALID_SOURCE_PROOF",
                    "source_failure": str(exc)
                    if isinstance(exc, ValueError)
                    else "invalid_proposal",
                }
            )
            invalid.append(row)
    if invalid:
        try:
            repaired, failures = repair_candidates(responses, bundle, invalid)
            existing = {r["brand"] for r in candidates}
            candidates.extend(r for r in repaired if r["brand"] not in existing)
            candidates = candidates[:6]
            rejected.extend(failures)
        except LLMError:
            rejected.append({"status": "QUOTE_RESELECTION_FAILED"})
    return classify_candidates(
        responses, decisions, record, transcript, data, bundle, candidates, rejected, screen
    )


def classify_candidates(
    responses, decisions, record, transcript, data, bundle, candidates, rejected, screen
):
    try:
        answers = decisions.classify(data, candidates)
    except LLMError:
        # 응답 유실도 검증된 이름·원문 근거를 보존한다. 같은 과금 요청을 자동 재송신하지 않는다.
        return {
            "video_id": record["video_id"],
            "decision_version": VERSION,
            "status": "UNRESOLVED",
            "human_qa": "UNREVIEWED",
            "findings": [],
            "unresolved_links": [
                {**row, "reason": "decision_classification_failed"} for row in candidates
            ],
            "rejected_links": rejected,
            "classification_failed": True,
            "screen": screen,
            "routing": "CLASSIFICATION_FAILED",
            "transcript_available": bool(transcript),
            "retrieval_truncated": bundle["retrieval_truncated"]
            or any(v["retrieval_truncated"] for v in bundle.get("model_views", [])),
            "model_views": bundle.get("model_views", []),
            "shadow_only": True,
        }
    results, unresolved, fallback, failed_proofs = [], [], [], []
    for index, row in enumerate(candidates):
        relation, payment = answers[f"relation:{index}"], answers[f"payment:{index}"]
        if relation["type"] == "refusal" or payment["type"] == "refusal":
            fallback.append(row["brand"])
            unresolved.append({**row, "reason": "decision_refusal"})
            continue
        finding = {**row, "relation": relation["choice"], "reason": "decision_classification"}
        direct_paid = False
        if row["link_basis"] == "DIRECT":
            from automation.collector.automatic_llm import grounded_relation

            direct_text = next(
                c["text"] for c in bundle["chunks"] if c["id"] == row["disclosure_source_id"]
            )
            try:
                proof = grounded_relation(
                    {"description": direct_text},
                    {
                        "brand": row["brand"],
                        "product": "",
                        "kind": "UNKNOWN",
                        "source_field": "description",
                        "excerpt": row["disclosure_excerpt"],
                    },
                )
                direct_paid = proof["kind"] == "PAID"
            except ValueError:
                pass
            if direct_paid:
                finding.update(relation="ADVERTISEMENT", reason="explicit_brand_disclosure")
        try:
            finding = ground_review(bundle, {"findings": [finding]})["findings"][0]
        except ValueError as exc:
            failure = {
                **row,
                "reason": "decision_source_proof_rejected",
                "source_failure": str(exc),
                "decision": relation,
                "payment_decision": payment,
            }
            unresolved.append(failure)
            if str(exc) in {
                "missing_link_disclosure",
                "ungrounded_link_excerpt",
                "ungrounded_link_target",
            }:
                failed_proofs.append(failure)
            continue
        finding.update(decision=relation, payment_decision=payment)
        # 높은 확률도 지급 근거가 아니다. 기존 기업 조사·공개에 전달하지 않는다.
        finding["compensation"] = "UNSPECIFIED"
        # 지급 형태의 불확실성은 광고 관계 확실성과 독립이다. 미확정 형태는 현금으로 승격하지 않는다.
        finding["payment_unconfirmed"] = payment["confidence"] < 0.9
        uncertain = not direct_paid and relation["confidence"] < 0.9
        if uncertain:
            fallback.append(row["brand"])
        (unresolved if finding["relation"] == "UNRESOLVED" or uncertain else results).append(
            finding
        )
    if failed_proofs:
        from automation.collector.video_evidence_link import CHECK_SCHEMA

        try:
            repaired, failures = repair_candidates(responses, bundle, failed_proofs)
            rejected.extend(failures)
            recovering = []
            for row in repaired:
                original = next(r for r in failed_proofs if r["brand"] == row["brand"])
                if (
                    original["decision"]["choice"] != "ADVERTISEMENT"
                    or original["decision"]["confidence"] < 0.9
                ):
                    continue
                try:
                    checked = ground_review(
                        bundle,
                        {
                            "findings": [
                                {
                                    **row,
                                    "relation": "ADVERTISEMENT",
                                    "reason": "disclosure_reselected",
                                }
                            ]
                        },
                    )["findings"][0]
                except ValueError as exc:
                    rejected.append(
                        {
                            "brand": row["brand"],
                            "status": "INVALID_SOURCE_PROOF",
                            "source_failure": str(exc),
                        }
                    )
                    continue
                checked.update(
                    decision=original["decision"],
                    payment_decision=original["payment_decision"],
                    compensation="UNSPECIFIED",
                    payment_unconfirmed=True,
                )
                recovering.append(checked)
            if recovering:
                checks, _ = responses.ask(
                    "반증 검수다. 원문에서 대상·고지·연결 문맥이 실제 광고 관계를 지지하는지 검토한다. 단순 공존·구매·경품·산업 이야기·제작 지원만이면 AMBIGUOUS, 다른 주체이면 DIFFERENT_TARGET, 명시적 연결일 때만 SUPPORTED. 모든 index를 한 번씩 반환한다.",
                    {
                        "bundle": model_bundle(bundle),
                        "proposals": [
                            {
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
                            }
                            for finding in recovering
                        ],
                    },
                    CHECK_SCHEMA,
                )
                rows = checks.get("checks", [])
                indices = [r.get("index") for r in rows if isinstance(r, dict)]
                if (
                    len(rows) != len(recovering)
                    or any(type(i) is not int for i in indices)
                    or sorted(indices) != list(range(len(recovering)))
                ):
                    raise LLMError("invalid_reselection_verification")
                for index, finding in enumerate(recovering):
                    check = next(r for r in rows if r["index"] == index)
                    if check.get("verdict") == "SUPPORTED":
                        finding["verification"] = check
                        results.append(finding)
                        unresolved = [r for r in unresolved if r.get("brand") != finding["brand"]]
        except LLMError:
            rejected.append({"status": "QUOTE_RESELECTION_FAILED"})
    supplemental = None
    if fallback:
        from automation.collector.video_evidence_link import review_links

        supplemental = review_links(
            responses, {**model_bundle(bundle), "candidate_brands": fallback}
        )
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
        "retrieval_truncated": bundle["retrieval_truncated"]
        or any(v["retrieval_truncated"] for v in bundle.get("model_views", [])),
        "model_views": bundle.get("model_views", []),
        "shadow_only": True,
    }
