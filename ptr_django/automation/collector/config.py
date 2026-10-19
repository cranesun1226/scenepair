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
    value = int(os.getenv("RESEARCH_ANALYSIS_CONCURRENCY", "8"))
    if value < 1:
        raise ValueError("분석 동시성은 양수여야 합니다.")
    return value


def check_automatic_configuration():
    """Validate collector-only credentials without an API call or a database connection."""
    if os.getenv("ADVERTISER_AUTOMATIC_ENABLED", "false").strip().lower() not in {
        "true",
        "on",
        "ok",
        "y",
        "yes",
        "1",
    }:
        return "automatic-disabled"
    if not all(
        os.getenv(name, "").strip() for name in ("YOUTUBE_API_KEY", "RESEARCH_OPENAI_API_KEY")
    ):
        raise ValueError("자동 수집의 외부 API 키 설정을 확인해 주세요.")
    if os.getenv("RESEARCH_LLM_APPROVED", "false").lower() != "true":
        raise ValueError("YouTube LLM source processing must be configured.")
    from automation.collector.automatic_llm import reasoning_effort_setting

    reasoning_effort_setting(os.getenv("RESEARCH_REASONING_EFFORT"))
    analysis_concurrency()
    return "automatic-collector-config-v1"


if __name__ == "__main__":
    try:
        print(check_automatic_configuration())
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
