"""환경변수 기반 수집 설정. 값은 루트 .env 또는 Compose 환경에서 받는다."""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass
class Settings:
    youtube_api_key: str


def load_settings() -> Settings:
    return Settings(youtube_api_key=os.getenv("YOUTUBE_API_KEY", "").strip())


def analysis_concurrency():
    value = int(os.getenv("RESEARCH_ANALYSIS_CONCURRENCY", "1"))
    if value < 1:
        raise ValueError("분석 동시성은 양수여야 합니다.")
    return value
