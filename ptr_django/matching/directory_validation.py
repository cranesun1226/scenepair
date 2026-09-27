"""운영 입력 URL의 검증과 기업 중복 비교. 외부 사이트에 요청하지 않는다."""

import hashlib
from urllib.parse import urlsplit, urlunsplit

from django.core.exceptions import ValidationError
from django.core.validators import URLValidator


def checked_url(value):
    value = (value or "").strip()
    if not value:
        return ""
    try:
        if "\\" in value or any(ord(char) < 32 for char in value):
            raise ValueError
        parsed = urlsplit(value)
        URLValidator(schemes=["http", "https"])(value)
        if parsed.username or parsed.password:
            raise ValueError
        parsed.port
    except (ValidationError, ValueError):
        raise ValidationError("인증 정보가 없는 유효한 HTTP(S) 주소를 입력해 주세요.") from None
    return value


def normalized_url(value):
    if not value:
        return ""
    parsed = urlsplit(checked_url(value))
    host = parsed.hostname.lower().encode("idna").decode("ascii")
    if ":" in host:
        host = f"[{host}]"
    port = parsed.port
    if port and (parsed.scheme.lower(), port) not in {("http", 80), ("https", 443)}:
        host += f":{port}"
    return urlunsplit((parsed.scheme.lower(), host, parsed.path.rstrip("/"), parsed.query, ""))


def company_dedup_key(name, website):
    if not website:
        return None
    value = f"{name.strip().casefold()}\n{normalized_url(website)}"
    return hashlib.sha256(value.encode()).hexdigest()
