import json
import os
import subprocess
import sys
from pathlib import Path

from automation.collector import cli


def test_launcher_preserves_arguments_without_forwarding_service_secrets(tmp_path):
    executable = tmp_path / "uv"
    executable.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys\n"
        "print(json.dumps({'arguments': sys.argv[1:], 'sheet': os.getenv('SHEET_NAME'), "
        "'search_provider': os.getenv('NAVER_SEARCH_PROVIDER'), "
        "'search_approved': os.getenv('NAVER_SEARCH_APPROVED'), "
        "'controls': {k: os.getenv(k) for k in "
        "('RESEARCH_ANALYSIS_CONCURRENCY', 'RESEARCH_BATCH_ENABLED', 'RESEARCH_BATCH_SIZE', "
        "'RESEARCH_YOUTUBE_DAILY_SEARCH_CALLS', 'RESEARCH_YOUTUBE_DAILY_OTHER_CALLS', 'RESEARCH_YOUTUBE_DAILY_COMMENT_CALLS')}, "
        "'service_keys': sorted(k for k in os.environ if k in "
        "{'DJANGO_SECRET_KEY', 'DATABASE_URL', 'GOOGLE_CLIENT_SECRET', 'SLACK_BOT_TOKEN', 'SPREADSHEET_ID', 'GOOGLE_CREDENTIALS_JSON', 'GOOGLE_SERVICE_ACCOUNT_JSON', 'VIDEO_REVIEW_OPENAI_API_KEY'})}))\n"
    )
    executable.chmod(0o700)
    environment = dict(os.environ)
    environment.update(
        {
            "PATH": str(tmp_path) + os.pathsep + os.environ["PATH"],
            "SHEET_NAME": "검증용 시트",
            "SPREADSHEET_ID": "synthetic-sheet",
            "GOOGLE_CREDENTIALS_JSON": "/missing/adc.json",
            "GOOGLE_SERVICE_ACCOUNT_JSON": "/missing/service-account.json",
            "NAVER_SEARCH_PROVIDER": "api_hub",
            "NAVER_SEARCH_APPROVED": "false",
            "DJANGO_SECRET_KEY": "synthetic-django-secret",
            "DATABASE_URL": "synthetic-database-url",
            "GOOGLE_CLIENT_SECRET": "synthetic-oauth-secret",
            "SLACK_BOT_TOKEN": "synthetic-slack-secret",
            "VIDEO_REVIEW_OPENAI_API_KEY": "synthetic-review-secret",
            "RESEARCH_ANALYSIS_CONCURRENCY": "12",
            "RESEARCH_BATCH_ENABLED": "true",
            "RESEARCH_BATCH_SIZE": "2400",
            "RESEARCH_YOUTUBE_DAILY_SEARCH_CALLS": "42",
            "RESEARCH_YOUTUBE_DAILY_OTHER_CALLS": "1200",
            "RESEARCH_YOUTUBE_DAILY_COMMENT_CALLS": "220",
        }
    )
    query = "protein bar $(must-not-run)"
    result = subprocess.run(
        [sys.executable, str(Path(cli.__file__)), "advertiser", "--query", query],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        check=True,
    )
    observed = json.loads(result.stdout)
    assert observed["arguments"][-2:] == ["--query", query]
    assert "automation.collector.main" in observed["arguments"]
    assert observed["sheet"] is None
    assert observed["search_provider"] is None
    assert observed["search_approved"] is None
    assert observed["service_keys"] == []
    assert observed["controls"] == {key: environment[key] for key in observed["controls"]}


def test_launcher_reuses_django_research_token_as_the_only_shared_secret(tmp_path):
    executable = tmp_path / "uv"
    executable.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os\n"
        "print(json.dumps({'token': os.getenv('RESEARCH_API_TOKEN'), "
        "'django_token': os.getenv('ADVERTISER_RESEARCH_TOKEN')}))\n"
    )
    executable.chmod(0o700)
    environment = dict(os.environ, PATH=str(tmp_path) + os.pathsep + os.environ["PATH"])
    environment.pop("RESEARCH_API_TOKEN", None)
    environment["ADVERTISER_RESEARCH_TOKEN"] = "synthetic-research-token"
    result = subprocess.run(
        [sys.executable, str(Path(cli.__file__)), "advertiser", "--help"],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(result.stdout) == {"token": "synthetic-research-token", "django_token": None}


def test_setup_syncs_backend_project_without_creating_collector_config(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(cli, "BACKEND_DIR", tmp_path)
    monkeypatch.setattr(sys, "argv", ["cli.py", "setup"])
    monkeypatch.setattr(cli.subprocess, "run", lambda command, **kwargs: calls.append(command))

    cli.main()
    assert calls == [["uv", "sync", "--frozen", "--project", str(tmp_path)]]
    assert not any(tmp_path.iterdir())
