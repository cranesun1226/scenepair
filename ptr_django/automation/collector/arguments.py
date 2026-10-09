"""수집기 CLI의 인자와 로컬 검증. 외부 클라이언트를 초기화하지 않는다."""

from __future__ import annotations

import argparse


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    # 업종 키워드 수동 조사(research)는 종료했다. 새 광고주 발굴은 서버의 자동 경로가 맡는다.
    p = argparse.ArgumentParser(description="유튜브 광고주 원문의 만료 정리")
    p.add_argument(
        "--mode",
        choices=["purge"],
        required=True,
        help="네트워크 없이 만료 원문과 파일 정리",
    )
    return p.parse_args(argv)
