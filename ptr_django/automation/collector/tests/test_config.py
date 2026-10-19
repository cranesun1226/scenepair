import pytest

from automation.collector.config import check_automatic_configuration


@pytest.mark.parametrize(
    "missing", ["YOUTUBE_API_KEY", "RESEARCH_OPENAI_API_KEY", "RESEARCH_LLM_APPROVED"]
)
@pytest.mark.parametrize("enabled", ["true", "True", "1", "yes"])
def test_enabled_collector_preflight_rejects_missing_credentials_or_approval(
    monkeypatch, missing, enabled
):
    for name, value in {
        "ADVERTISER_AUTOMATIC_ENABLED": enabled,
        "YOUTUBE_API_KEY": "synthetic-youtube",
        "RESEARCH_OPENAI_API_KEY": "synthetic-openai",
        "RESEARCH_LLM_APPROVED": "true",
    }.items():
        monkeypatch.setenv(name, value)
    assert check_automatic_configuration() == "automatic-collector-config-v1"
    monkeypatch.setenv(missing, " ")
    with pytest.raises(ValueError):
        check_automatic_configuration()


def test_disabled_collector_preflight_needs_no_provider_credentials(monkeypatch):
    monkeypatch.setenv("ADVERTISER_AUTOMATIC_ENABLED", "false")
    for name in ("YOUTUBE_API_KEY", "RESEARCH_OPENAI_API_KEY", "RESEARCH_LLM_APPROVED"):
        monkeypatch.delenv(name, raising=False)
    assert check_automatic_configuration() == "automatic-disabled"


@pytest.mark.parametrize(
    "name,value", [("RESEARCH_REASONING_EFFORT", "max"), ("RESEARCH_ANALYSIS_CONCURRENCY", "0")]
)
def test_invalid_analysis_configuration_is_rejected_before_claiming_work(monkeypatch, name, value):
    monkeypatch.setenv("ADVERTISER_AUTOMATIC_ENABLED", "true")
    monkeypatch.setenv("YOUTUBE_API_KEY", "synthetic-youtube")
    monkeypatch.setenv("RESEARCH_OPENAI_API_KEY", "synthetic-openai")
    monkeypatch.setenv("RESEARCH_LLM_APPROVED", "true")
    monkeypatch.setenv(name, value)
    with pytest.raises(ValueError):
        check_automatic_configuration()


def test_analysis_uses_eight_workers_when_the_setting_is_absent(monkeypatch):
    from automation.collector.config import analysis_concurrency

    monkeypatch.delenv("RESEARCH_ANALYSIS_CONCURRENCY", raising=False)
    assert analysis_concurrency() == 8
