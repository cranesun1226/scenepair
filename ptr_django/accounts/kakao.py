"""카카오 인증 정보를 서버에서 확인하며 토큰 원문을 보존하지 않는다."""

import hashlib
import hmac
import re
from urllib.parse import urlencode

import requests
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.views.decorators.debug import sensitive_variables


class ProviderError(Exception):
    def __init__(self, code="KAKAO_UNAVAILABLE"):
        self.code = code
        super().__init__(code)


def configured():
    return bool(
        settings.KAKAO_APP_ID
        and settings.KAKAO_REST_API_KEY
        and settings.KAKAO_CLIENT_SECRET
        and len(settings.KAKAO_IDENTITY_HMAC_KEY) >= 32
    )


def subject_hash(subject):
    return hmac.new(
        settings.KAKAO_IDENTITY_HMAC_KEY.encode(),
        (settings.KAKAO_APP_ID + ":" + str(subject)).encode(),
        hashlib.sha256,
    ).hexdigest()


def callback_uri(surface):
    base = settings.ADVERTISER_SITE_URL if surface == "business" else settings.INFLUENCER_SITE_URL
    return base + ("/api/business" if surface == "business" else "/api") + "/auth/kakao/callback/"


def authorization_url(state, surface):
    # 콘솔에서 승인된 동의항목만 사용한다. 전화번호 미제공으로 가입을 막지 않는다.
    return "https://kauth.kakao.com/oauth/authorize?" + urlencode(
        {
            "client_id": settings.KAKAO_REST_API_KEY,
            "redirect_uri": callback_uri(surface),
            "response_type": "code",
            "state": state,
        }
    )


@sensitive_variables()
def provider_request(method, url, **kwargs):
    try:
        response = requests.request(method, url, timeout=20, **kwargs)
        data = response.json()
    except (requests.RequestException, ValueError):
        raise ProviderError() from None
    if response.status_code >= 400 or not isinstance(data, dict):
        raise ProviderError()
    return data


def normalize_phone(value):
    value = str(value or "").strip()
    if not value:
        return ""
    if re.search(r"[^\d+\s().-]", value):
        raise ValidationError("연락 가능한 전화번호를 확인해 주세요.")
    compact = re.sub(r"[\s().-]", "", value)
    if compact.startswith("0"):
        compact = "+82" + compact[1:]
    if not re.fullmatch(r"\+[1-9]\d{7,14}", compact):
        raise ValidationError("전화번호는 국내 번호 또는 국가번호를 포함해 입력해 주세요.")
    return compact


@sensitive_variables()
def exchange_code(code, surface):
    tokens = provider_request(
        "POST",
        "https://kauth.kakao.com/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "client_id": settings.KAKAO_REST_API_KEY,
            "client_secret": settings.KAKAO_CLIENT_SECRET,
            "redirect_uri": callback_uri(surface),
        },
    )
    token = tokens.get("access_token")
    if not isinstance(token, str) or not token:
        raise ProviderError("INVALID_KAKAO_IDENTITY")
    data = provider_request(
        "GET",
        "https://kapi.kakao.com/v2/user/me",
        headers={"Authorization": "Bearer " + token},
    )
    subject = data.get("id")
    if type(subject) is not int or subject <= 0:
        raise ProviderError("INVALID_KAKAO_IDENTITY")
    account = data.get("kakao_account") or {}
    if not isinstance(account, dict):
        raise ProviderError("INVALID_KAKAO_IDENTITY")
    profile = account.get("profile") or {}
    email = ""
    if account.get("is_email_valid") is True and account.get("is_email_verified") is True:
        candidate = str(account.get("email", "")).strip().lower()
        try:
            validate_email(candidate)
            if len(candidate) <= 254:
                email = candidate
        except ValidationError:
            pass
    try:
        phone = normalize_phone(account.get("phone_number"))
    except ValidationError:
        phone = ""
    return {
        "subject_hash": subject_hash(subject),
        "name": str(profile.get("nickname", ""))[:150] if isinstance(profile, dict) else "",
        "email": email,
        "phone": phone,
    }
