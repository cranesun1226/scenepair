"""수집기 CLI의 인자와 로컬 검증. 외부 클라이언트를 초기화하지 않는다."""

from __future__ import annotations

import argparse


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="유튜브 유료광고 업체 수집기")
    p.add_argument(
        "--mode",
        choices=["research", "enrich", "purge"],
        required=True,
        help="실행 방식: 조사·보완·만료 정리 중 명시적으로 선택",
    )
    p.add_argument("--channels-file", default="channels.txt", help="research 추가 채널 목록 파일")
    p.add_argument("--lookback-days", type=int, default=90)
    p.add_argument("--search-call-budget", type=int, default=80)
    p.add_argument("--resume", default="", help="research 작업 ID")
    p.add_argument("--output", default="", help="작업 저장소 안의 결과 폴더")
    p.add_argument("--input", default="", help="enrich 보완 대상 JSON")
    args = p.parse_args(argv)
    if not 1 <= args.lookback_days <= 90 or not 1 <= args.search_call_budget <= 80:
        p.error("조회 기간은 1~90일, 검색 요청 상한은 1~80회로 지정해 주세요.")
    return args
