"""Google OAuth와 YouTube 읽기 전용 API를 서버에서 호출한다."""

import logging
from datetime import timedelta
from functools import partial
from urllib.parse import urlencode, urlsplit

import requests
from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from google.auth.transport.requests import Request
from google.oauth2.id_token import verify_oauth2_token

YOUTUBE_SCOPE = "https://www.googleapis.com/auth/youtube.readonly"
ANALYTICS_SCOPE = "https://www.googleapis.com/auth/yt-analytics.readonly"
SCOPES = ["openid", YOUTUBE_SCOPE, ANALYTICS_SCOPE]
logger = logging.getLogger(__name__)


class ProviderError(Exception):
    def __init__(self, code="PROVIDER_ERROR"):
        self.code = code
        super().__init__(code)


def configured():
    try:
        Fernet(settings.YOUTUBE_TOKEN_ENCRYPTION_KEY.encode())
    except (ValueError, TypeError):
        return False
    return bool(settings.GOOGLE_CLIENT_ID and settings.GOOGLE_CLIENT_SECRET)


@sensitive_variables()
def encrypt(value):
    return Fernet(settings.YOUTUBE_TOKEN_ENCRYPTION_KEY.encode()).encrypt(value.encode()).decode()


@sensitive_variables()
def decrypt(value):
    try:
        return (
            Fernet(settings.YOUTUBE_TOKEN_ENCRYPTION_KEY.encode()).decrypt(value.encode()).decode()
        )
    except (ValueError, InvalidToken):
        raise ProviderError("TOKEN_UNAVAILABLE") from None


def callback_uri():
    return settings.INFLUENCER_SITE_URL + "/api/auth/google/callback/"


def authorization_url(state, challenge, nonce, scopes=None):
    return "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(
        {
            "client_id": settings.GOOGLE_CLIENT_ID,
            "redirect_uri": callback_uri(),
            "response_type": "code",
            "scope": " ".join(scopes or SCOPES),
            "state": state,
            "nonce": nonce,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "access_type": "offline",
            "prompt": "consent select_account",
        }
    )


@sensitive_variables()
def provider_request(method, url, **kwargs):
    try:
        response = requests.request(method, url, timeout=20, **kwargs)
    except requests.RequestException:
        raise ProviderError("TRANSIENT_ERROR") from None
    try:
        data = response.json()
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        raise ProviderError("PROVIDER_ERROR")
    if response.status_code >= 400:
        error = data.get("error", {})
        reasons = (
            [e.get("reason") for e in error.get("errors", [])] if isinstance(error, dict) else []
        )
        if "youtubeSignupRequired" in reasons:
            code = "NO_CHANNEL"
        elif error == "invalid_grant" or response.status_code == 401:
            code = "REAUTH_REQUIRED"
        elif any(r in ["quotaExceeded", "dailyLimitExceeded"] for r in reasons):
            code = "QUOTA_EXCEEDED"
        elif response.status_code == 429 or response.status_code >= 500:
            code = "TRANSIENT_ERROR"
        elif response.status_code == 403:
            code = "ACCESS_DENIED"
        elif response.status_code == 400:
            code = "UNSUPPORTED_REPORT"
        else:
            code = "PROVIDER_ERROR"
        logger.warning(
            "YouTube 제공자 요청 실패: endpoint=%s status=%s code=%s",
            urlsplit(url).path,
            response.status_code,
            code,
        )
        raise ProviderError(code)
    return data


@sensitive_variables()
def exchange_code(code, verifier, nonce):
    tokens = provider_request(
        "POST",
        "https://oauth2.googleapis.com/token",
        data={
            "code": code,
            "code_verifier": verifier,
            "client_id": settings.GOOGLE_CLIENT_ID,
            "client_secret": settings.GOOGLE_CLIENT_SECRET,
            "redirect_uri": callback_uri(),
            "grant_type": "authorization_code",
        },
    )
    try:
        identity = verify_oauth2_token(
            tokens.get("id_token", ""), partial(Request(), timeout=20), settings.GOOGLE_CLIENT_ID
        )
    except Exception:
        raise ProviderError("INVALID_IDENTITY") from None
    if identity.get("nonce") != nonce or not identity.get("sub"):
        raise ProviderError("INVALID_IDENTITY")
    return tokens, identity


@sensitive_variables()
def access_token(grant):
    if not grant.active:
        raise ProviderError("REAUTH_REQUIRED")
    if grant.expires_at > timezone.now() + timedelta(minutes=1):
        return decrypt(grant.access_encrypted)
    if not grant.refresh_encrypted:
        raise ProviderError("REAUTH_REQUIRED")
    data = provider_request(
        "POST",
        "https://oauth2.googleapis.com/token",
        data={
            "client_id": settings.GOOGLE_CLIENT_ID,
            "client_secret": settings.GOOGLE_CLIENT_SECRET,
            "refresh_token": decrypt(grant.refresh_encrypted),
            "grant_type": "refresh_token",
        },
    )
    if not data.get("access_token"):
        raise ProviderError("REAUTH_REQUIRED")
    grant.access_encrypted = encrypt(data["access_token"])
    if data.get("refresh_token"):
        grant.refresh_encrypted = encrypt(data["refresh_token"])
    grant.expires_at = timezone.now() + timedelta(seconds=int(data.get("expires_in", 3600)))
    # 연결 삭제 후 이전 worker가 승인 정보를 재생성하지 않는다.
    from .models import OAuthGrant

    if not OAuthGrant.objects.filter(pk=grant.pk, active=True).update(
        access_encrypted=grant.access_encrypted,
        refresh_encrypted=grant.refresh_encrypted,
        expires_at=grant.expires_at,
    ):
        raise ProviderError("REAUTH_REQUIRED")
    return data["access_token"]


@sensitive_variables()
def data_api(token, resource, **params):
    return provider_request(
        "GET",
        f"https://www.googleapis.com/youtube/v3/{resource}",
        headers={"Authorization": "Bearer " + token},
        params=params,
    )


@sensitive_variables()
def analytics(token, channel_id, start, end, metrics, **params):
    return provider_request(
        "GET",
        "https://youtubeanalytics.googleapis.com/v2/reports",
        headers={"Authorization": "Bearer " + token},
        params={
            "ids": "channel==" + channel_id,
            "startDate": start,
            "endDate": end,
            "metrics": metrics,
            **params,
        },
    )


@sensitive_variables()
def revoke(grant):
    token = decrypt(grant.refresh_encrypted or grant.access_encrypted)
    try:
        provider_request("POST", "https://oauth2.googleapis.com/revoke", data={"token": token})
    except ProviderError as exc:
        if exc.code != "UNSUPPORTED_REPORT":
            raise
