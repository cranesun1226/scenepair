"""수집기 CLI의 인자와 로컬 검증. 외부 클라이언트를 초기화하지 않는다."""

from __future__ import annotations

import argparse


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="유튜브 유료광고 업체 수집기")
    p.add_argument(
        "--mode",
        choices=["most_popular", "search", "channels", "research", "enrich", "purge"],
        default="most_popular",
        help="수집 방식 (기본: most_popular)",
    )
    p.add_argument("--query", default="", help="search 모드 검색어")
    p.add_argument(
        "--order",
        default="date",
        choices=["date", "viewCount", "rating", "relevance"],
        help="search 모드 정렬 (기본: date)",
    )
    p.add_argument("--channels-file", default="channels.txt", help="channels 모드 채널 목록 파일")
    p.add_argument(
        "--max-results", type=int, default=None, help="조회 개수 1~50 (채널 모드는 채널별)"
    )
    p.add_argument(
        "--max-pages", type=int, default=None, help="most_popular 모드 페이지 수 (1 이상)"
    )
    p.add_argument("--region", default=None, help="국가 코드 (기본: KR)")
    p.add_argument("--lookback-days", type=int, default=90)
    p.add_argument("--search-call-budget", type=int, default=80)
    p.add_argument("--resume", default="", help="research 작업 ID")
    p.add_argument("--output", default="", help="작업 저장소 안의 결과 폴더")
    p.add_argument("--input", default="", help="enrich 보완 대상 JSON")
    p.add_argument("--dry-run", action="store_true", help="시트에 기록하지 않고 콘솔에만 출력")
    args = p.parse_args(argv)
    if not 1 <= args.lookback_days <= 90 or not 1 <= args.search_call_budget <= 80:
        p.error("조회 기간은 1~90일, 검색 요청 상한은 1~80회로 지정해 주세요.")
    if args.mode in {"research", "enrich", "purge"} and args.dry_run:
        p.error(
            "research/enrich는 ZIP만 출력합니다. --dry-run 대신 --help 또는 테스트를 사용하세요."
        )
    if args.max_results is not None and not 1 <= args.max_results <= 50:
        p.error("--max-results는 1~50 사이여야 합니다.")
    if args.max_pages is not None and args.max_pages < 1:
        p.error("--max-pages는 1 이상이어야 합니다.")
    if args.mode == "search" and not args.query.strip():
        p.error("--mode search 에는 --query 가 필요합니다.")
    return args
