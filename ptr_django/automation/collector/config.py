"""환경변수 기반 설정 로딩."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_SPREADSHEET_ID = "1f6Hqc44UwiM08FHVvGJA_hxDENVg_0rgpstAw6iNZl4"


@dataclass
class Settings:
    youtube_api_key: str
    spreadsheet_id: str
    sheet_name: str  # 빈 문자열이면 첫 번째 워크시트(gid=0)
    google_service_account_json: str
    region_code: str = "KR"
    max_results: int = 50
    max_pages: int = 1

    def credentials_path(self) -> Path:
        p = Path(self.google_service_account_json)
        if not p.is_absolute():
            p = (BASE_DIR / p).resolve()
        return p


def load_settings(env_path: str | Path | None = None) -> Settings:
    load_dotenv(dotenv_path=env_path or (BASE_DIR / ".env"))
    return Settings(
        youtube_api_key=os.getenv("YOUTUBE_API_KEY", "").strip(),
        spreadsheet_id=os.getenv("SPREADSHEET_ID", DEFAULT_SPREADSHEET_ID).strip(),
        sheet_name=os.getenv("SHEET_NAME", "").strip(),
        google_service_account_json=(
            os.getenv("GOOGLE_CREDENTIALS_JSON", "").strip()
            or os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON", "./service-account.json").strip()
        ),
        region_code=os.getenv("REGION_CODE", "KR").strip() or "KR",
        max_results=int(os.getenv("MAX_RESULTS", "50") or 50),
        max_pages=int(os.getenv("MAX_PAGES", "1") or 1),
    )


def validate_for_collect(s: Settings) -> None:
    if not s.youtube_api_key:
        raise SystemExit("YOUTUBE_API_KEY가 비어 있습니다. .env를 확인하세요.")
    if not s.spreadsheet_id:
        raise SystemExit("SPREADSHEET_ID가 비어 있습니다. .env를 확인하세요.")
    if not (1 <= s.max_results <= 50):
        raise SystemExit("MAX_RESULTS는 1~50 사이여야 합니다.")
    if s.max_pages < 1:
        raise SystemExit("MAX_PAGES는 1 이상이어야 합니다.")


def validate_for_sheets(s: Settings) -> None:
    cred = s.credentials_path()
    if not cred.is_file():
        raise SystemExit(
            f"Google 인증 파일을 찾을 수 없습니다: {cred}\n"
            "GOOGLE_CREDENTIALS_JSON(또는 GOOGLE_SERVICE_ACCOUNT_JSON) 경로와 "
            "README의 인증 절차를 확인하세요."
        )
