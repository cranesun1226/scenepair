"""수집기 CLI의 인자와 로컬 검증. 외부 클라이언트를 초기화하지 않는다."""

from __future__ import annotations

import argparse


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    # 업종 키워드 수동 조사(research)는 종료했다. 새 광고주 발굴은 서버의 자동 경로가 맡는다.
    p = argparse.ArgumentParser(description="유튜브 유료광고 업체 보완 조사·만료 정리")
    p.add_argument(
        "--mode",
        choices=["enrich", "purge"],
        required=True,
        help="실행 방식: 보완·만료 정리 중 명시적으로 선택",
    )
    p.add_argument("--output", default="", help="작업 저장소 안의 결과 폴더")
    p.add_argument("--input", default="", help="enrich 보완 대상 JSON")
    return p.parse_args(argv)
