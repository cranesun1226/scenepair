import ipaddress
from urllib.parse import urlsplit, urlunsplit

from django.core.exceptions import ValidationError
from django.core.validators import URLValidator

ROLES = [
    ("founder", "1인 창업자"),
    ("team", "소규모 팀"),
    ("freelancer", "프리랜서"),
    ("personal", "개인 사용자"),
]
NEEDS = [
    ("productivity", "생산성"),
    ("marketing", "마케팅"),
    ("development", "개발"),
    ("design", "디자인"),
    ("communication", "소통"),
    ("data", "데이터"),
]


def public_url(value):
    """Validate without fetching any founder-controlled URL (no SSRF surface)."""
    URLValidator(schemes=["https", "http"])(value)
    parts = urlsplit(value)
    host = (parts.hostname or "").lower().rstrip(".")
    try:
        port = parts.port
    except ValueError as exc:
        raise ValidationError("올바른 제품 주소 포트를 입력해주세요.") from exc
    if parts.username or parts.password or port not in (None, 80, 443):
        raise ValidationError("로그인 정보나 별도 포트가 없는 공개 제품 주소를 입력해주세요.")
    if (
        host == "localhost"
        or host.endswith((".localhost", ".local", ".internal", ".test", ".invalid"))
        or "." not in host
    ):
        raise ValidationError("공개된 제품 주소를 입력해주세요.")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        if not address.is_global:
            raise ValidationError("공개된 제품 주소를 입력해주세요.")


def normalize_url(value):
    value = value.strip()
    if "://" not in value:
        value = "https://" + value
    try:
        public_url(value)
        p = urlsplit(value)
        return urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path or "/", p.query, ""))
    except (ValueError, ValidationError) as exc:
        raise ValidationError("공개된 제품 주소를 확인해주세요. 예: https://example.com") from exc


def validate_roles(value):
    if not isinstance(value, list) or any(
        not isinstance(item, str) or item not in dict(ROLES) for item in value
    ):
        raise ValidationError("올바른 대상 역할을 선택해주세요.")


def validate_needs(value):
    if not isinstance(value, list) or any(
        not isinstance(item, str) or item not in dict(NEEDS) for item in value
    ):
        raise ValidationError("올바른 필요한 일을 선택해주세요.")
