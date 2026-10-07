"""독립 조사·검수 ZIP·만료 정리 CLI. 운영 후보 등록은 서버 worker가 담당한다."""

from __future__ import annotations

from pathlib import Path

from automation.collector import config
from automation.collector.arguments import parse_args


def load_channel_ids(path: Path) -> list[str]:
    ids: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and line not in ids:
            ids.append(line)
    return ids


def main() -> None:
    args = parse_args()
    settings = config.load_settings()
    from automation.collector import research

    try:
        research.main(args, settings)
    except Exception:
        raise SystemExit(
            "조사 작업 설정 또는 잠금을 확인해 주세요. 원본 오류는 비밀값 보호를 위해 출력하지 않습니다."
        ) from None


if __name__ == "__main__":
    main()
