"""독립 실행되는 유료 LLM 검수 도구. 서비스 DB를 사용하지 않는다."""

import argparse
import json
import os
import re
from pathlib import Path

from automation.collector.automatic_llm import LLMError, ResearchLLM
from automation.collector.video_evidence import retrieve_evidence
from automation.collector.video_evidence_link import review_links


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
    results = []
    for row in rows:
        if not re.fullmatch(r"[A-Za-z0-9_-]{11}", row["video_id"]):
            raise ValueError("invalid_video_id")
        path = args.transcripts / f"{row['video_id']}.txt"
        bundle = retrieve_evidence(row, path.read_text() if path.exists() else "")
        try:
            result = review_links(llm, bundle)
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
