"""추론 강도는 환경 변수로 받되, 알 수 없는 값은 시작 시점에 거부한다."""

import pytest

from automation.collector.automatic_llm import reasoning_effort_setting


def test_reasoning_effort_defaults_to_high_and_accepts_the_four_levels():
    assert reasoning_effort_setting(None) == "high"
    assert reasoning_effort_setting(" LOW ") == "low"
    for effort in ("none", "low", "medium", "high"):
        assert reasoning_effort_setting(effort) == effort


def test_reasoning_effort_rejects_unknown_values():
    with pytest.raises(ValueError, match="RESEARCH_REASONING_EFFORT"):
        reasoning_effort_setting("max")
