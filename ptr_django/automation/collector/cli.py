"""루트 .env 중 수집에 필요한 값만 전달하는 로컬 실행 진입점."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]
RUNTIME_ENVIRONMENT = {
    "PATH",
    "HOME",
    "TMPDIR",
    "LANG",
    "LC_ALL",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
    "REQUESTS_CA_BUNDLE",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "NO_PROXY",
    "http_proxy",
    "https_proxy",
    "no_proxy",
    "UV_CACHE_DIR",
}
COLLECTOR_ENVIRONMENT = {
    "YOUTUBE_API_KEY",
    "SPREADSHEET_ID",
    "SHEET_NAME",
    "GOOGLE_CREDENTIALS_JSON",
    "GOOGLE_SERVICE_ACCOUNT_JSON",
    "REGION_CODE",
    "MAX_RESULTS",
    "MAX_PAGES",
    "RESEARCH_API_ORIGIN",
    "RESEARCH_API_TOKEN",
    "RESEARCH_DATA_DIR",
    "NAVER_SEARCH_CLIENT_ID",
    "NAVER_SEARCH_CLIENT_SECRET",
    "NAVER_SEARCH_PROVIDER",
    "NAVER_SEARCH_APPROVED",
    "YOUTUBE_EXTRACTION_APPROVED",
    "RESEARCH_BROWSER",
    "PLAYWRIGHT_BROWSERS_PATH",
}


def main() -> None:
    arguments = sys.argv[1:]
    if not arguments or arguments[0] not in {"setup", "advertiser"}:
        raise SystemExit("사용법: cli.py {setup|advertiser [수집 옵션]}")
    command, *options = arguments
    allowed = RUNTIME_ENVIRONMENT | (COLLECTOR_ENVIRONMENT if command == "advertiser" else set())
    environment = {key: value for key, value in os.environ.items() if key in allowed}
    if command == "setup":
        if options:
            raise SystemExit("setup은 추가 옵션을 받지 않습니다.")
        subprocess.run(
            ["uv", "sync", "--frozen", "--project", str(BACKEND_DIR)],
            env=environment,
            check=True,
        )
        return
    # Django와 같은 후보 등록 토큰을 쓰되 수집기에는 이 값만 전달한다.
    token = os.environ.get("RESEARCH_API_TOKEN") or os.environ.get("ADVERTISER_RESEARCH_TOKEN")
    if token:
        environment["RESEARCH_API_TOKEN"] = token
    # Resolve the backend package even when invoked from another working directory.
    environment["PYTHONPATH"] = str(BACKEND_DIR)
    os.execvpe(
        "uv",
        [
            "uv",
            "run",
            "--frozen",
            "--project",
            str(BACKEND_DIR),
            "python",
            "-m",
            "automation.collector.main",
            *options,
        ],
        environment,
    )


if __name__ == "__main__":
    main()
