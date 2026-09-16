"""카카오 인증 정보를 서버에서 확인하며 토큰 원문을 보존하지 않는다."""

import hashlib
import hmac
import json
import re
from datetime import timedelta
from urllib.parse import urlencode

import requests
from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.utils import timezone
from django.utils.dateparse import parse_datetime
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


def talk_configured():
    """카카오톡 '나에게 보내기' 사용 준비: 동의항목 신청과 토큰 암호화 키가 필요하다."""
    if not configured() or not settings.KAKAO_TALK_MESSAGE:
        return False
    try:
        Fernet(_encryption_key().encode())
    except (ValueError, TypeError):
        return False
    return True


def _encryption_key():
    return settings.KAKAO_TOKEN_ENCRYPTION_KEY or settings.YOUTUBE_TOKEN_ENCRYPTION_KEY


@sensitive_variables()
def encrypt(value):
    return Fernet(_encryption_key().encode()).encrypt(value.encode()).decode()


@sensitive_variables()
def decrypt(value):
    try:
        return Fernet(_encryption_key().encode()).decrypt(value.encode()).decode()
    except (ValueError, InvalidToken):
        raise ProviderError("TOKEN_UNAVAILABLE") from None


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
    params = {
        "client_id": settings.KAKAO_REST_API_KEY,
        "redirect_uri": callback_uri(surface),
        "response_type": "code",
        "state": state,
        **({"service_terms": ",".join(required_terms_tags())} if settings.KAKAO_SIGNUP_TERMS_TAGS else {}),
    }
    if talk_configured():
        params["scope"] = "talk_message"
    return "https://kauth.kakao.com/oauth/authorize?" + urlencode(params)


def required_terms_tags():
    tags = settings.KAKAO_SIGNUP_TERMS_TAGS
    if (
        not isinstance(tags, (list, tuple))
        or len(tags) > 100
        or any(not isinstance(tag, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", tag) for tag in tags)
        or len(set(tags)) != len(tags)
    ):
        raise ProviderError("KAKAO_SIGNUP_NOT_CONFIGURED")
    return tags


def validate_signup_terms(terms):
    tags = required_terms_tags()
    if not tags:
        return []
    if not isinstance(terms, list):
        raise ProviderError("KAKAO_TERMS_REQUIRED")
    verified = []
    for tag in tags:
        matches = [term for term in terms if isinstance(term, dict) and term.get("tag") == tag]
        if len(matches) != 1:
            raise ProviderError("KAKAO_TERMS_REQUIRED")
        term = matches[0]
        try:
            agreed_at = parse_datetime(term.get("agreed_at", "")) if isinstance(term.get("agreed_at"), str) else None
        except ValueError:
            agreed_at = None
        if (
            term.get("required") is not True
            or term.get("agreed") is not True
            or term.get("agreed_by") != "KAUTH"
            or agreed_at is None
            or timezone.is_naive(agreed_at)
            or agreed_at > timezone.now()
        ):
            raise ProviderError("KAKAO_TERMS_REQUIRED")
        verified.append({"tag": tag, "required": True, "agreed": True, "agreed_by": "KAUTH", "agreed_at": agreed_at.isoformat()})
    return verified


@sensitive_variables()
def signup_terms(token, subject):
    if not required_terms_tags():
        return []
    result = provider_request(
        "GET", "https://kapi.kakao.com/v2/user/service_terms",
        headers={"Authorization": "Bearer " + token},
        params={"result": "app_service_terms"},
    )
    if type(result.get("id")) is not int or result["id"] != subject:
        raise ProviderError("INVALID_KAKAO_IDENTITY")
    return validate_signup_terms(result.get("service_terms"))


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
    from .models import KakaoIdentity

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
    hashed_subject = subject_hash(subject)
    # 토큰은 이 요청 안에서만 사용하고, 신규 가입의 실제 카카오 동의 내역만 보존한다.
    terms = [] if KakaoIdentity.objects.filter(subject_hash=hashed_subject).exists() else signup_terms(token, subject)
    result = {
        "subject_hash": hashed_subject,
        "name": str(profile.get("nickname", ""))[:150] if isinstance(profile, dict) else "",
        "email": email,
        "phone": phone,
        "signup_terms": terms,
    }
    if talk_configured():
        result["talk_tokens"] = {
            "access_token": token,
            "refresh_token": tokens.get("refresh_token"),
            "expires_in": tokens.get("expires_in"),
            "scope": str(tokens.get("scope", "")),
        }
    return result


@sensitive_variables()
def refresh_access(token_row):
    """만료된 카카오 토큰을 갱신해 저장한다. 갱신 토큰 회전도 함께 반영한다."""
    data = provider_request(
        "POST",
        "https://kauth.kakao.com/oauth/token",
        data={
            "grant_type": "refresh_token",
            "client_id": settings.KAKAO_REST_API_KEY,
            "client_secret": settings.KAKAO_CLIENT_SECRET,
            "refresh_token": decrypt(token_row.refresh_encrypted),
        },
    )
    access = data.get("access_token")
    if not isinstance(access, str) or not access:
        raise ProviderError()
    token_row.access_encrypted = encrypt(access)
    if data.get("refresh_token"):
        token_row.refresh_encrypted = encrypt(data["refresh_token"])
    token_row.expires_at = timezone.now() + timedelta(
        seconds=int(data.get("expires_in") or 0)
    )
    token_row.save()
    return access


@sensitive_variables()
def access_token_for(user):
    """유효한 카카오 접근 토큰을 돌려준다. 없거나 갱신 불가면 None."""
    from .models import KakaoToken

    token_row = KakaoToken.objects.filter(user=user).first()
    if not token_row:
        return None
    if token_row.expires_at <= timezone.now() + timedelta(minutes=5):
        if not token_row.refresh_encrypted:
            return None
        refresh_access(token_row)
    return decrypt(token_row.access_encrypted)


def send_memo(user, text, url):
    """카카오톡 '나에게 보내기'로 진행 안내를 보낸다. 성공 여부를 돌려준다."""
    token = access_token_for(user)
    if not token:
        return False
    result = provider_request(
        "POST",
        "https://kapi.kakao.com/v2/api/talk/memo/default/send",
        headers={"Authorization": "Bearer " + token},
        data={
            "template_object": json.dumps(
                {
                    "object_type": "text",
                    "text": text[:200],
                    "link": {"web_url": url, "mobile_web_url": url},
                    "button_title": "포투런에서 확인",
                },
                ensure_ascii=False,
            )
        },
    )
    return result.get("result_code") == 0
