"""PostHog 서버 수집 래퍼.

- 키가 없으면 조용히 비활성화된다.
- 동의 쿠키(porturun_analytics_consent=granted)가 없으면 캡처하지 않는다.
- 식별 ID는 순차 PK 대신 HMAC 불투명 ID를 쓴다.
"""

import hashlib
import hmac

CONSENT_COOKIE = "porturun_analytics_consent"
ANALYTICS_ID_PREFIX = "u-"

_client = None


def analytics_id_for(user_id, salt):
    """유저 PK에서 안정적인 불투명 식별 ID를 만든다."""
    digest = hmac.new(
        str(salt).encode("utf-8"), f"user:{user_id}".encode("utf-8"), hashlib.sha256
    ).hexdigest()
    return f"{ANALYTICS_ID_PREFIX}{digest[:32]}"


def analytics_id_for_user(user, salt):
    if user is None or not getattr(user, "is_authenticated", False):
        return None
    return analytics_id_for(user.pk, salt)


def current_analytics_id(user):
    from django.conf import settings

    return analytics_id_for_user(user, settings.POSTHOG_ID_SALT)


def consent_granted(request):
    return request.COOKIES.get(CONSENT_COOKIE) == "granted"


def surface_for_request(request):
    from django.conf import settings

    from config.surfaces import host_matches_surface

    host = request.get_host()
    if host_matches_surface(host, settings.ADVERTISER_SITE_URL):
        return "advertiser"
    if host_matches_surface(host, settings.INFLUENCER_SITE_URL):
        return "influencer"
    if host_matches_surface(host, settings.PUBLIC_SITE_URL):
        return "main"
    return "unknown"


def role_for_request(request):
    from matching.middleware import is_business

    return "business" if is_business(request) else "creator"


def configure(api_key, host):
    """PostHog 클라이언트를 만든다. 키가 없으면 None을 돌려준다."""
    global _client
    if not api_key:
        _client = None
        return None
    from posthog import Posthog

    _client = Posthog(api_key, host=host or "https://us.i.posthog.com")
    return _client


def is_configured():
    return _client is not None


def reset_client():
    """테스트용으로 클라이언트를 비운다."""
    global _client
    _client = None


def _jsonable(value):
    """속성값을 전송 가능한 형태로 바꾼다."""
    import datetime
    import decimal
    import uuid

    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, decimal.Decimal):
        # 금액 집계가 깨지지 않도록 숫자형을 유지한다.
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, (datetime.datetime, datetime.date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    return str(value)


def capture_event(
    request,
    event,
    properties=None,
    distinct_id=None,
    require_consent=True,
    surface=None,
    role=None,
):
    """서버 이벤트를 찍는다. 동의·설정이 안 되면 조용히 건너뛴다.

    require_consent=False는 운영자 행위 등 브라우저 동의를 물을 수 없는
    계정 라이프사이클 이벤트에만 쓴다.
    """
    if _client is None:
        return False
    if require_consent and not consent_granted(request):
        return False
    resolved = distinct_id
    if resolved is None:
        resolved = current_analytics_id(getattr(request, "user", None))
    merged = {
        "surface": surface or surface_for_request(request),
        "role": role or role_for_request(request),
    }
    if properties:
        for key, value in properties.items():
            if value is not None:
                merged[key] = _jsonable(value)
    _client.capture(
        event, distinct_id=resolved, properties=merged, disable_geoip=False
    )
    return True


def identify_current(user):
    """로그인 요청 안에서 컨텍스트를 식별한다. 식별 ID를 돌려준다."""
    from django.conf import settings
    from posthog import identify_context

    resolved = analytics_id_for(user.pk, settings.POSTHOG_ID_SALT)
    if _client is not None:
        identify_context(resolved)
    return resolved


def feature_enabled(distinct_id, key, default=False):
    """서버 플래그를 평가한다. 실패하면 기본값을 돌려준다."""
    if _client is None:
        return default
    try:
        return bool(_client.evaluate_flags(distinct_id).is_enabled(key))
    except Exception:
        return default


def posthog_request_filter(request):
    """미들웨어 컨텍스트 대상에서 제외할 요청을 고른다."""
    path = request.path
    if path.startswith(("/api/health/", "/admin/", "/static/")):
        return False
    return consent_granted(request)


def posthog_tag_map(tags):
    """미들웨어 기본 태그에서 민감 정보를 제거한다."""
    from config.sentry import strip_query

    tags.pop("email", None)
    if "$current_url" in tags:
        tags["$current_url"] = strip_query(tags["$current_url"])
    return tags
