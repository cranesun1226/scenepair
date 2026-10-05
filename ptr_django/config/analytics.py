"""PostHog 서버 수집 래퍼.

- 키가 없으면 조용히 비활성화된다.
- 현재 선택 동의와 운영 승인 범위를 충족한 사용자의 요청만 수집한다.
- 식별 ID는 순차 PK 대신 HMAC 불투명 ID를 쓴다.
"""

import hashlib
import hmac
import math
import re
import uuid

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


def safe_properties(properties):
    """직접 작성한 고정 분류·수치·UUID만 허용한다. 자유 입력은 기본 폐기한다."""
    result = {}
    for key, value in (properties or {}).items():
        if key in {"offer_id", "advertiser_id"}:
            try:
                if isinstance(value, (str, uuid.UUID)):
                    result[key] = str(uuid.UUID(str(value)))
            except ValueError:
                pass
        elif key in {"amount", "ratio", "channel_count", "period", "duration_ms", "value"}:
            number = _jsonable(value)
            if type(number) in (int, float) and math.isfinite(number):
                result[key] = number
        elif key in {"method", "source", "ppl_type", "action", "kind", "reason"}:
            if isinstance(value, str) and re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]{0,63}", value):
                result[key] = value
        elif key == "ppl_types" and isinstance(value, list):
            result[key] = [
                v
                for v in value
                if isinstance(v, str) and re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]{0,31}", v)
            ]
    return result


def capture_event(
    request,
    event,
    properties=None,
    distinct_id=None,
    surface=None,
    role=None,
):
    """서버 이벤트를 찍는다. 클라이언트 설정이 없으면 조용히 건너뛴다."""
    from compliance.services import analytics_allowed

    if _client is None or not analytics_allowed(getattr(request, "user", None)):
        return False
    resolved = current_analytics_id(getattr(request, "user", None))
    # 다른 사람을 대상으로 한 운영 이벤트는 요청자의 동의로 수집하지 않는다.
    if distinct_id is not None and distinct_id != resolved:
        return False
    merged = {
        "surface": surface or surface_for_request(request),
        "role": role or role_for_request(request),
    }
    merged.update(safe_properties(properties))
    _client.capture(event, distinct_id=resolved, properties=merged, disable_geoip=True)
    return True


def identify_current(user):
    """로그인 요청 안에서 컨텍스트를 식별한다. 식별 ID를 돌려준다."""
    from django.conf import settings
    from posthog import identify_context

    resolved = analytics_id_for(user.pk, settings.POSTHOG_ID_SALT)
    from compliance.services import analytics_allowed

    if _client is not None and analytics_allowed(user):
        identify_context(resolved)
    return resolved


def feature_enabled(distinct_id, key, default=False):
    """서버 플래그를 평가한다. 실패하면 기본값을 돌려준다."""
    # 식별자만으로 동의 상태를 확인할 수 없으므로 외부 평가를 하지 않는다.
    return default


def posthog_request_filter(request):
    """미들웨어 컨텍스트 대상에서 제외할 요청을 고른다."""
    from config.admin_route import is_admin_path

    path = request.path
    if is_admin_path(path) or path.startswith(
        ("/api/health/", "/admin/", "/static/", "/internal/")
    ):
        return False
    from compliance.services import analytics_allowed

    return analytics_allowed(getattr(request, "user", None))


def posthog_tag_map(tags):
    """미들웨어 기본 태그에서 민감 정보를 제거한다."""
    from config.sentry import strip_query

    safe = {
        key: tags[key]
        for key in ("$request_method", "$request_path", "$current_url")
        if key in tags
    }
    for key in ("$current_url", "$request_path"):
        if key in safe:
            safe[key] = strip_query(safe[key])
    return safe
