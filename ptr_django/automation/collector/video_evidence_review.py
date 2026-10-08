"""독립 실행되는 유료 LLM 검수 도구. 서비스 DB를 사용하지 않는다."""

import argparse
import json
import os
import re
from pathlib import Path

from automation.collector.automatic_llm import TEXT, LLMError, ResearchLLM, object_schema
from automation.collector.video_evidence import ground_review, retrieve_evidence


def main():
    parser = argparse.ArgumentParser(description="영상별 근거 검수 제안 생성; 공개·기업 확정 없음")
    parser.add_argument("sample", type=Path)
    parser.add_argument("--transcripts", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    rows = json.loads(args.sample.read_text())["records"]
    if not 1 <= len(rows) <= 100:
        raise ValueError("invalid_sample_size")
    key = os.environ.get("RESEARCH_OPENAI_API_KEY", "")
    if not key:
        raise ValueError("llm_not_configured")
    llm = ResearchLLM(key, lambda search: None)
    schema = object_schema(
        {
            "findings": {
                "type": "array",
                "maxItems": 10,
                "items": object_schema(
                    {k: TEXT for k in ["brand", "source_id", "relation", "reason"]}
                ),
            }
        }
    )
    results = []
    for row in rows:
        if not re.fullmatch(r"[A-Za-z0-9_-]{11}", row["video_id"]):
            raise ValueError("invalid_video_id")
        path = args.transcripts / f"{row['video_id']}.txt"
        bundle = retrieve_evidence(row, path.read_text() if path.exists() else "")
        try:
            value, _ = llm.ask(
                "영상별 근거 검수다. 광고 고지(ADVERTISEMENT), 제작·제품·장소 지원(SUPPORT), 판매 수수료 명시(AFFILIATE), 판매 소개만 확인(COMMERCIAL_SEGMENT)을 구분한다. 광고 문의·경품·주제 브랜드를 광고주로 추정하지 않는다. 광고 표시가 현금 지급 증거는 아니다. 자동 자막은 오인식될 수 있다. 불확실하면 findings에서 제외한다. 각 brand는 선택한 chunk에 존재하는 정확한 원문 표기로, source_id는 제공된 id만 반환한다. reason은 근거와 한계를 간결하게 설명한다. 출처 누락·검색 없음은 광고 없음이 아니다.",
                bundle,
                schema,
            )
            result = ground_review(bundle, value)
        except (LLMError, ValueError) as exc:
            result = {
                "video_id": row["video_id"],
                "status": "UNRESOLVED",
                "error": type(exc).__name__,
                "human_qa": "UNREVIEWED",
            }
        results.append(result)
        descriptor = os.open(
            args.output, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600
        )
        with os.fdopen(descriptor, "w") as output:
            os.fchmod(output.fileno(), 0o600)
            output.write(json.dumps(results, ensure_ascii=False, indent=2))
        print(result["status"], len(result.get("findings", [])), flush=True)
    llm.client.close()


if __name__ == "__main__":
    main()
