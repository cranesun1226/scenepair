"""유료광고 집행 업체 수집 → Google Sheets 등록 자동화.

기본 모드는 조회 시점의 한국 인기 동영상(mostPopular, regionCode=KR)을
기준으로 광고 고지 문구가 있는 영상을 찾아 시트에 적재한다.

사용 예:
    just advertiser --mode most_popular --max-results 50
    just advertiser --mode search --query "다이어트" --order viewCount
    just advertiser --mode channels --channels-file channels.txt
    just advertiser --mode most_popular --dry-run   # 시트 기록 없이 콘솔 출력만
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path

from automation.collector import advertiser_policy, config, sheets_client, youtube_client
from automation.collector.ad_detector import evidence_excerpt, extract_advertisers, is_paid_ad

BASE_DIR = Path(__file__).resolve().parent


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
    p.add_argument(
        "--channels-file", default="channels.txt", help="channels 모드 채널 목록 파일"
    )
    p.add_argument("--max-results", type=int, default=None, help="조회 개수 1~50 (채널 모드는 채널별)")
    p.add_argument("--max-pages", type=int, default=None, help="most_popular 모드 페이지 수 (1 이상)")
    p.add_argument("--region", default=None, help="국가 코드 (기본: KR)")
    p.add_argument("--lookback-days", type=int, default=90)
    p.add_argument("--search-call-budget", type=int, default=80)
    p.add_argument("--resume", default="", help="research 작업 ID")
    p.add_argument("--output", default="", help="작업 저장소 안의 결과 폴더")
    p.add_argument("--input", default="", help="enrich 보완 대상 JSON")
    p.add_argument(
        "--dry-run", action="store_true", help="시트에 기록하지 않고 콘솔에만 출력"
    )
    args = p.parse_args(argv)
    if not 1 <= args.lookback_days <= 90 or not 1 <= args.search_call_budget <= 80:
        p.error("조회 기간은 1~90일, 검색 요청 상한은 1~80회로 지정해 주세요.")
    if args.mode in {"research", "enrich", "purge"} and args.dry_run:
        p.error("research/enrich는 ZIP만 출력합니다. --dry-run 대신 --help 또는 테스트를 사용하세요.")
    if args.max_results is not None and not 1 <= args.max_results <= 50:
        p.error("--max-results는 1~50 사이여야 합니다.")
    if args.max_pages is not None and args.max_pages < 1:
        p.error("--max-pages는 1 이상이어야 합니다.")
    if args.mode == "search" and not args.query.strip():
        p.error("--mode search 에는 --query 가 필요합니다.")
    return args


def load_channel_ids(path: Path) -> list[str]:
    ids: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and line not in ids:
            ids.append(line)
    return ids


def collect(args: argparse.Namespace, s: config.Settings) -> list[dict]:
    client = youtube_client.build_client(s.youtube_api_key)
    max_results = s.max_results if args.max_results is None else args.max_results
    region = args.region or s.region_code

    if args.mode == "most_popular":
        max_pages = s.max_pages if args.max_pages is None else args.max_pages
        print(f"[수집] 한국 인기 동영상 (region={region}, {max_results}개 x {max_pages}p)")
        return youtube_client.fetch_most_popular(
            client, region_code=region, max_results=max_results, max_pages=max_pages
        )
    if args.mode == "search":
        if not args.query:
            raise SystemExit("--mode search 에는 --query 가 필요합니다.")
        print(f"[수집] 키워드 검색: {args.query} (order={args.order})")
        return youtube_client.fetch_search(
            client, query=args.query, region_code=region,
            max_results=max_results, order=args.order,
        )
    channels_file = (BASE_DIR / args.channels_file).resolve()
    if not channels_file.exists():
        raise SystemExit(f"채널 목록 파일이 없습니다: {channels_file}")
    channel_ids = load_channel_ids(channels_file)
    print(f"[수집] 채널 {len(channel_ids)}개 최신 영상")
    videos: list[dict] = []
    for cid in channel_ids:
        videos.extend(youtube_client.fetch_channel_latest(client, cid, max_results=max_results))
    return videos


def main() -> None:
    args = parse_args()
    s = config.load_settings()
    if args.mode in {"research", "enrich", "purge"}:
        from automation.collector import research
        try:
            research.main(args, s)
        except Exception:
            raise SystemExit("조사 작업 설정 또는 잠금을 확인해 주세요. 원본 오류는 비밀값 보호를 위해 출력하지 않습니다.") from None
        return
    try:
        advertiser_policy.require_server_approval()
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    config.validate_for_collect(s)
    videos = collect(args, s)
    advertiser_policy.require_server_approval()
    print(f"[수집] 영상 {len(videos)}개 조회")

    now = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    rows: list[list[str]] = []
    seen_video_ids: set[str] = set()
    for v in videos:
        video_id = (v.get("videoId") or "").strip()
        if not video_id or video_id in seen_video_ids:
            continue
        advertiser_policy.require_server_approval()
        ok, keywords = is_paid_ad(v.get("title", ""), v.get("description", ""))
        if not ok:
            continue
        seen_video_ids.add(video_id)
        brands = extract_advertisers(v.get("title", ""), v.get("description", ""))
        rows.append(
            [
                now,
                v.get("url", ""),
                v.get("channelTitle", ""),
                v.get("title", ""),
                (v.get("publishedAt", "") or "")[:10],
                str(v.get("viewCount", "")),
                ", ".join(keywords),
                ", ".join(brands),
                evidence_excerpt(v.get("title", ""), v.get("description", ""), keywords),
                video_id,
            ]
        )

    advertiser_policy.require_server_approval()
    print(f"[판별] 유료광고 의심 {len(rows)}건")
    for r in rows:
        advertiser_policy.require_server_approval()
        print(f"  - {r[2]} | {r[3][:60]} | 광고주 후보: {r[7] or '(미확인·검수 필요)'}")
    unidentified = sum(not row[7] for row in rows)
    if unidentified:
        print(f"[검수] 광고주 미확인 {unidentified}건 (광고 고지와 근거만 기록)")

    if args.dry_run:
        print("[종료] dry-run이므로 시트에 기록하지 않았습니다.")
        return

    config.validate_for_sheets(s)
    ws = sheets_client.open_worksheet(
        s.spreadsheet_id,
        str(s.credentials_path()),
        s.sheet_name,
    )
    try:
        existing = sheets_client.get_existing_video_ids(ws)
    except Exception as exc:
        raise SystemExit("기존 영상 ID를 조회하지 못해 시트 기록을 중단했습니다.") from exc
    sheets_client.ensure_headers(ws)
    new_rows = [r for r in rows if r[-1] and r[-1] not in existing]
    print(f"[시트] 기존 {len(existing)}건, 신규 {len(new_rows)}건 기록")
    sheets_client.append_rows(ws, new_rows)
    print("[완료] 시트 기록 완료")


if __name__ == "__main__":
    main()
