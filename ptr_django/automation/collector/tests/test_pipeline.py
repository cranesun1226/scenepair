"""구형 Sheets 호출은 외부 실행 전에 거부하고 조사·복구 CLI만 허용한다."""

from unittest.mock import Mock

import pytest

from automation.collector import config, main, research


@pytest.mark.parametrize(
    "arguments",
    [
        [],
        ["--mode", "most_popular"],
        ["--mode", "search", "--query", "synthetic"],
        ["--mode", "channels"],
        ["--mode", "research", "--dry-run"],
        ["--mode", "research", "--max-results", "1"],
        ["--mode", "research", "--search-call-budget", "81"],
        ["--mode", "research", "--lookback-days", "91"],
    ],
)
def test_removed_or_invalid_cli_stops_before_settings_and_execution(monkeypatch, arguments):
    monkeypatch.setattr("sys.argv", ["collector", *arguments])
    settings = Mock(side_effect=AssertionError("settings must not load"))
    execute = Mock(side_effect=AssertionError("external work must not start"))
    monkeypatch.setattr(config, "load_settings", settings)
    monkeypatch.setattr(research, "main", execute)
    with pytest.raises(SystemExit) as error:
        main.main()
    assert error.value.code == 2
    settings.assert_not_called()
    execute.assert_not_called()


@pytest.mark.parametrize("mode", ["research", "enrich", "purge"])
def test_supported_cli_routes_without_sheet_settings(monkeypatch, mode):
    monkeypatch.setattr("sys.argv", ["collector", "--mode", mode])
    monkeypatch.setenv("YOUTUBE_API_KEY", "synthetic-key")
    # Old settings cannot break supported modes or prompt Google authentication.
    monkeypatch.setenv("GOOGLE_CREDENTIALS_JSON", "/missing/credentials.json")
    monkeypatch.setenv("MAX_RESULTS", "invalid-legacy-setting")
    execute = Mock()
    monkeypatch.setattr(research, "main", execute)
    main.main()
    args, settings = execute.call_args.args
    assert args.mode == mode
    assert settings.youtube_api_key == "synthetic-key"


def test_cli_errors_do_not_expose_secret_values(monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["collector", "--mode", "research"])
    monkeypatch.setattr(research, "main", Mock(side_effect=RuntimeError("synthetic-secret")))
    with pytest.raises(SystemExit) as error:
        main.main()
    assert "synthetic-secret" not in str(error.value)
    assert "synthetic-secret" not in capsys.readouterr().err


def test_research_channel_list_preserves_order_and_deduplicates(tmp_path):
    path = tmp_path / "channels.txt"
    path.write_text("# synthetic comment\nchannel-one\n\nchannel-two\nchannel-one\n")
    assert main.load_channel_ids(path) == ["channel-one", "channel-two"]
