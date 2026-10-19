import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))


@pytest.fixture(autouse=True)
def serial_analysis_by_default(monkeypatch):
    # 기존 목(Mock) LLM은 동시 경로의 plan()을 흉내 내지 않는다. 동시성 테스트는 값을 명시한다.
    monkeypatch.setenv("RESEARCH_ANALYSIS_CONCURRENCY", "1")


@pytest.fixture(autouse=True)
def skip_api_retry_waits(monkeypatch):
    from automation.collector import research

    monkeypatch.setattr(research, "time", SimpleNamespace(sleep=lambda _: None))


@pytest.fixture
def bulldog_video():
    # 2026-09-27 실제 검수 사례. 광고 브랜드는 영상 배너에만 있고 텍스트에는 없다.
    return {
        "videoId": "OAr4oTwtL8A",
        "channelTitle": "불도그",
        "title": "[리니지M] 아니 오늘 이렇게까지 잘 된다고..?! (ft.할파스 미쳤습니다)",
        "description": (
            "리니지클래식 불도그 단톡방\n구독과 좋아요 감사합니다!!\n\n"
            "홈페이지 : https://www.futuresenter.com\n\n"
            "▶투네이션 후원 링크\n▶불도그tv 멤버쉽 가입\n\n"
            "확률형 아이템 포함\n유료광고배너 포함\n\n"
            "#리니지클래식 #리니지m #불도그"
        ),
    }
