import json
from types import SimpleNamespace
from unittest.mock import Mock

import google.auth.exceptions
import pytest
from automation.collector import config, sheets_client
from google.auth import impersonated_credentials


def test_impersonated_credentials_open_only_the_requested_sheet(tmp_path, monkeypatch):
    account = "collector@example-project.iam.gserviceaccount.com"
    credential_file = tmp_path / "adc.json"
    credential_file.write_text(
        json.dumps(
            {
                "type": "impersonated_service_account",
                "service_account_impersonation_url": (
                    "https://iamcredentials.googleapis.com/v1/projects/-/serviceAccounts/"
                    f"{account}:generateAccessToken"
                ),
                "source_credentials": {
                    "type": "authorized_user",
                    "client_id": "test-client",
                    "client_secret": "test-secret",
                    "refresh_token": "test-refresh-token",
                },
            }
        )
    )
    client = Mock()
    authorize = Mock(return_value=client)
    monkeypatch.setattr(sheets_client.gspread, "authorize", authorize)

    worksheet = sheets_client.open_worksheet(
        "target-sheet", str(credential_file), "API 연결 테스트"
    )

    credentials = authorize.call_args.args[0]
    assert isinstance(credentials, impersonated_credentials.Credentials)
    assert credentials.service_account_email == account
    request = Mock(
        side_effect=[
            SimpleNamespace(
                status=200,
                data=b'{"access_token":"source-token","expires_in":3600,"token_type":"Bearer"}',
            ),
            SimpleNamespace(
                status=200,
                data=b'{"accessToken":"sheet-token","expireTime":"2099-01-01T00:00:00Z"}',
            ),
        ]
    )
    credentials.refresh(request)
    token_request = request.call_args.kwargs
    assert token_request["url"].endswith(f"/{account}:generateAccessToken")
    assert json.loads(token_request["body"])["scope"] == sheets_client.SCOPES
    assert credentials.token == "sheet-token"
    client.open_by_key.assert_called_once_with("target-sheet")
    client.open_by_key.return_value.worksheet.assert_called_once_with("API 연결 테스트")
    assert worksheet is client.open_by_key.return_value.worksheet.return_value


def test_invalid_auth_file_stops_before_sheet_access(tmp_path, monkeypatch):
    credential_file = tmp_path / "invalid.json"
    credential_file.write_text('{"type": "unsupported"}')
    authorize = Mock()
    monkeypatch.setattr(sheets_client.gspread, "authorize", authorize)

    with pytest.raises(google.auth.exceptions.DefaultCredentialsError):
        sheets_client.open_worksheet("target-sheet", str(credential_file))
    authorize.assert_not_called()


@pytest.mark.parametrize(
    "endpoint, source_type",
    [
        ("https://example.com/token", "authorized_user"),
        (
            "https://iamcredentials.googleapis.com/v1/projects/-/serviceAccounts/collector@example-project.iam.gserviceaccount.com:generateAccessToken",
            "external_account",
        ),
    ],
)
def test_unexpected_impersonation_source_is_rejected(tmp_path, monkeypatch, endpoint, source_type):
    credential_file = tmp_path / "adc.json"
    credential_file.write_text(
        json.dumps(
            {
                "type": "impersonated_service_account",
                "service_account_impersonation_url": endpoint,
                "source_credentials": {"type": source_type},
            }
        )
    )
    authorize = Mock()
    monkeypatch.setattr(sheets_client.gspread, "authorize", authorize)
    with pytest.raises(google.auth.exceptions.DefaultCredentialsError):
        sheets_client.open_worksheet("target-sheet", str(credential_file))
    authorize.assert_not_called()


def test_generic_auth_path_takes_precedence_and_legacy_env_is_supported(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("")
    monkeypatch.setenv("GOOGLE_SERVICE_ACCOUNT_JSON", "legacy-key.json")
    monkeypatch.setenv("GOOGLE_CREDENTIALS_JSON", "new-adc.json")
    assert config.load_settings(env_file).credentials_path() == config.BASE_DIR / "new-adc.json"

    monkeypatch.setenv("GOOGLE_CREDENTIALS_JSON", "  ")
    assert config.load_settings(env_file).credentials_path() == config.BASE_DIR / "legacy-key.json"


def test_credentials_directory_is_rejected(tmp_path):
    settings = config.Settings("key", "sheet", "", str(tmp_path))
    with pytest.raises(SystemExit, match="Google 인증 파일을 찾을 수 없습니다"):
        config.validate_for_sheets(settings)
