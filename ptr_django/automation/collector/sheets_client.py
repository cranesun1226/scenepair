"""Google Sheets 기록 클라이언트 (Google 인증 파일 + gspread)."""

from __future__ import annotations

import json
import re
from typing import Any, Sequence

import gspread
from google.auth import impersonated_credentials
from google.auth.exceptions import DefaultCredentialsError
from google.oauth2.credentials import Credentials as UserCredentials
from google.oauth2.service_account import Credentials

from automation.collector import advertiser_policy

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]

HEADERS = [
    "수집일시",
    "영상URL",
    "채널명",
    "영상제목",
    "게시일",
    "조회수",
    "감지키워드",
    "추정광고주",
    "근거발췌",
    "videoId",
]

VIDEO_ID_COL = len(HEADERS)  # 1-based


def open_worksheet(spreadsheet_id: str, credentials_file: str, sheet_name: str = ""):
    with open(credentials_file, encoding="utf-8") as source:
        info = json.load(source)
    if info.get("type") == "service_account":
        creds = Credentials.from_service_account_info(info, scopes=SCOPES)
    elif info.get("type") == "impersonated_service_account":
        # 로컬 gcloud가 만든 위임 인증만 사용하며 다른 호스트의 토큰 URL은 거부한다.
        endpoint = info.get("service_account_impersonation_url", "")
        if not re.fullmatch(
            r"https://iamcredentials\.googleapis\.com/v1/projects/-/serviceAccounts/"
            r"[a-z0-9._-]+@[a-z0-9.-]+\.iam\.gserviceaccount\.com:generateAccessToken",
            endpoint,
        ):
            raise DefaultCredentialsError("올바른 Google 서비스계정 위임 URL이 아닙니다.")
        if info.get("source_credentials", {}).get("type") != "authorized_user":
            raise DefaultCredentialsError("gcloud 사용자 로그인 기반 위임 인증만 지원합니다.")
        creds = impersonated_credentials.Credentials(
            source_credentials=UserCredentials.from_authorized_user_info(
                info["source_credentials"]
            ),
            target_principal=endpoint.rsplit("/", 1)[1].split(":", 1)[0],
            target_scopes=SCOPES,
            delegates=info.get("delegates"),
            quota_project_id=info.get("quota_project_id"),
        )
    else:
        raise DefaultCredentialsError("서비스계정 키 또는 gcloud 위임 인증 파일이 필요합니다.")
    gc = gspread.authorize(creds)
    sh = gc.open_by_key(spreadsheet_id)
    if sheet_name:
        try:
            return sh.worksheet(sheet_name)
        except gspread.WorksheetNotFound:
            return sh.add_worksheet(title=sheet_name, rows=1000, cols=len(HEADERS))
    return sh.sheet1  # gid=0 첫 번째 시트


def ensure_headers(ws) -> None:
    advertiser_policy.require_server_approval()
    current = ws.row_values(1)
    if current != HEADERS:
        if not current:
            ws.append_row(HEADERS)
        else:
            ws.update(range_name="A1", values=[HEADERS])


def get_existing_video_ids(ws) -> set[str]:
    # 조회 실패를 빈 시트로 취급하면 기존 영상을 다시 기록하게 된다.
    values = ws.col_values(VIDEO_ID_COL)[1:]  # 헤더 제외
    return {v.strip() for v in values if v.strip()}


def append_rows(ws, rows: Sequence[Sequence[Any]]) -> int:
    rows = list(rows)
    if not rows:
        return 0
    advertiser_policy.require_server_approval()
    ws.append_rows(rows, value_input_option="USER_ENTERED")
    return len(rows)
