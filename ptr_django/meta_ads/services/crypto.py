import base64
import hashlib
import hmac

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


class CredentialError(Exception):
    pass


def _keys():
    values = [settings.META_TOKEN_ENCRYPTION_KEY, *settings.META_TOKEN_ENCRYPTION_KEY_RING]
    return [value.encode() for value in values if value]


def encrypt_secret(value):
    keys = _keys()
    if not keys:
        raise ImproperlyConfigured("META_TOKEN_ENCRYPTION_KEY가 필요합니다.")
    return Fernet(keys[0]).encrypt(value.encode()).decode(), 1


def decrypt_secret(value):
    for key in _keys():
        try:
            return Fernet(key).decrypt(value.encode()).decode()
        except InvalidToken:
            continue
    raise CredentialError("저장된 Meta 자격 증명을 복호화할 수 없습니다.")


def subject_digest(subject):
    return hmac.new(
        settings.META_SUBJECT_HMAC_KEY.encode(), subject.encode(), hashlib.sha256
    ).hexdigest()


def state_digest(state):
    return hashlib.sha256(state.encode()).hexdigest()


def base64url_decode(value):
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
