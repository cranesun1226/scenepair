"""Sentry 초기화와 전송 전 개인정보 제거.

OAuth code·토큰은 URL 쿼리에 담겨 오가므로 에러 이벤트에 그대로 실리면
외부(Sentry)로 유출된다. 접근 로그에서 쿼리를 지우는 것과 같은 이유로
Sentry 전송 직전에 URL·헤더·예외 메시지를 정제한다.
"""

import logging
import re
from urllib.parse import unquote, urlsplit

from config.admin_route import ADMIN_PATH, is_admin_path

REDACTED = "[REDACTED]"

_SENSITIVE_HEADERS = frozenset(
    {
        "cookie",
        "set-cookie",
        "authorization",
        "proxy-authorization",
        "x-csrftoken",
        "x-ncp-iam-access-key",
        "x-ncp-apigw-signature-v2",
    }
)
_SENSITIVE_PARAMS = (
    "code",
    "state",
    "token",
    "access_token",
    "refresh_token",
    "id_token",
    "client_secret",
    "password",
    "paymentKey",
    "payment_key",
    "orderId",
    "client_key",
    "secret_key",
)
_SENSITIVE_PARAM_RE = re.compile(
    r"([?&#](?:" + "|".join(_SENSITIVE_PARAMS) + r")=)[^&#\s\"']*",
    re.IGNORECASE,
)
_QUERY_RE = re.compile(r"\?[^#\s]*")
_PAYMENT_PATH_RE = re.compile(
    r"(api\.tosspayments\.com/v1/payments/)(?!orders/|confirm(?:[/?\s]|$))[^/?#\s]+"
)
# `#section` 같은 앵커는 살리고 `#access_token=...` 같은 토큰 프래그먼트만 지운다.
_FRAGMENT_TOKEN_RE = re.compile(r"#[^#\s]*=[^#\s]*")
_OBJECT_PATH_RE = re.compile(r"(?<=/)(?:[0-9a-fA-F]{8}-[0-9a-fA-F-]{27}|\d+)(?=/|[?\s]|$)")


def performance_route(value):
    return _OBJECT_PATH_RE.sub(":id", strip_query(value)).split("?")[0]


def strip_query(value):
    """URL에서 쿼리 문자열을 떼고 흔적만 남긴다."""
    if not isinstance(value, str):
        return value
    stripped = _PAYMENT_PATH_RE.sub(r"\1" + REDACTED, value)
    stripped = _QUERY_RE.sub("?%s" % REDACTED, stripped, count=1)
    return _FRAGMENT_TOKEN_RE.sub("#%s" % REDACTED, stripped, count=1)


def redact_sensitive_params(value):
    """예외 메시지 등에 섞인 민감 쿼리 파라미터 값을 지운다."""
    if not isinstance(value, str):
        return value
    value = _PAYMENT_PATH_RE.sub(r"\1" + REDACTED, value)
    return _SENSITIVE_PARAM_RE.sub(r"\1%s" % REDACTED, value)


def _scrub_url_data(data):
    if isinstance(data, dict):
        for key in ("url", "http.url", "url.full", "http.target"):
            if isinstance(data.get(key), str):
                data[key] = strip_query(data[key])


def _scrub_headers(headers):
    if not isinstance(headers, dict):
        return headers
    return {
        name: (REDACTED if str(name).lower() in _SENSITIVE_HEADERS else value)
        for name, value in headers.items()
    }


def _scrub_request(request):
    if not isinstance(request, dict):
        return
    if "url" in request:
        request["url"] = strip_query(request["url"])
    if request.get("query_string"):
        request["query_string"] = REDACTED
    if "headers" in request:
        request["headers"] = _scrub_headers(request["headers"])
    if "cookies" in request:
        request["cookies"] = REDACTED
    request.pop("data", None)


def _scrub_exception_values(event):
    exception = event.get("exception")
    if not isinstance(exception, dict):
        return
    values = exception.get("values")
    if not isinstance(values, list):
        return
    for entry in values:
        if isinstance(entry, dict) and "value" in entry:
            entry["value"] = redact_sensitive_params(entry["value"])


def _scrub_breadcrumbs(event):
    breadcrumbs = event.get("breadcrumbs")
    if not isinstance(breadcrumbs, dict):
        return
    values = breadcrumbs.get("values")
    if not isinstance(values, list):
        return
    for crumb in values:
        if not isinstance(crumb, dict):
            continue
        if str(crumb.get("category", "")).startswith(("query", "db")):
            crumb["message"], crumb["data"] = "DB query", {}
        if "message" in crumb:
            crumb["message"] = redact_sensitive_params(crumb["message"])
        data = crumb.get("data")
        _scrub_url_data(data)


def resolve_environment(raw, debug):
    """환경 이름을 정한다. 빈 값이면 DEBUG 기준으로 기본값을 쓴다."""
    if raw and str(raw).strip():
        return str(raw).strip()
    return "development" if debug else "production"


def parse_traces_sample_rate(raw, debug):
    """트레이스 샘플율을 정한다. 빈 값·숫자 아님·범위 밖이면 기본값을 쓴다."""
    try:
        value = float(raw) if raw not in (None, "") else None
    except (TypeError, ValueError):
        value = None
    if value is None or not 0 <= value <= 1:
        return 1.0 if debug else 0.2
    return value


def _scrub_transaction(event):
    """트레이스 이벤트의 트랜잭션명·스팬 URL에서 쿼리를 지운다."""
    if isinstance(event.get("transaction"), str):
        event["transaction"] = strip_query(event["transaction"])
    spans = event.get("spans")
    if not isinstance(spans, list):
        return
    for span in spans:
        if not isinstance(span, dict):
            continue
        if str(span.get("op", "")).startswith("db"):
            span["description"] = "DB query"
            span["data"] = {}
        elif isinstance(span.get("description"), str):
            span["description"] = (
                str(span.get("op") or "operation")
                if event.get("type") == "transaction"
                else strip_query(span["description"])
            )
        data = span.get("data")
        _scrub_url_data(data)


def scrub_event(event, hint=None):
    """Sentry 전송 직전에 민감 정보를 제거한다. hint는 훅 시그니처용으로 무시한다."""
    if not isinstance(event, dict):
        return event
    request = event.get("request")
    request = request if isinstance(request, dict) else {}
    url = request.get("url")
    url = url if isinstance(url, str) else ""
    exception = event.get("exception")
    exception = exception if isinstance(exception, dict) else {}
    values = exception.get("values")
    values = [item for item in values if isinstance(item, dict)] if isinstance(values, list) else []

    def frames_of(item):
        stacktrace = item.get("stacktrace")
        frames = stacktrace.get("frames") if isinstance(stacktrace, dict) else []
        return (
            [frame for frame in frames if isinstance(frame, dict)]
            if isinstance(frames, list)
            else []
        )

    admin_event = is_admin_path(unquote(urlsplit(url).path)) or ADMIN_PATH.rstrip("/") in unquote(
        str(event.get("transaction", ""))
    )
    if admin_event:
        # 관리자 폼·메모·OTP·객체 식별자·SQL을 전송하지 않고 오류 위치만 남긴다.
        safe = {
            key: event[key]
            for key in (
                "event_id",
                "timestamp",
                "level",
                "platform",
                "release",
                "environment",
                "type",
            )
            if key in event
        }
        safe["transaction"] = "admin"
        safe["request"] = (
            {"url": "/[admin]", "method": request.get("method", "")}
            if isinstance(request, dict)
            else {}
        )
        safe_values = []
        for item in values:
            frames = [
                {
                    key: frame[key]
                    for key in ("filename", "module", "function", "lineno", "in_app")
                    if key in frame
                }
                for frame in frames_of(item)
            ]
            safe_values.append(
                {
                    "type": item.get("type", "Error"),
                    "value": "Admin request failed",
                    "stacktrace": {"frames": frames},
                }
            )
        if safe_values:
            safe["exception"] = {"values": safe_values}
        return safe
    for item in values:
        for frame in frames_of(item):
            frame.pop("vars", None)
    for frame in frames_of(event):
        frame.pop("vars", None)
    _scrub_request(event.get("request"))
    _scrub_exception_values(event)
    _scrub_breadcrumbs(event)
    _scrub_transaction(event)
    if event.get("type") == "transaction":
        # 성능 기록은 라우트 템플릿·수치·상태만 남긴다. 오류 수집은 기존 경계를 유지한다.
        safe = {
            key: event[key]
            for key in (
                "event_id",
                "type",
                "start_timestamp",
                "timestamp",
                "platform",
                "release",
                "environment",
                "measurements",
            )
            if key in event
        }
        safe["transaction"] = performance_route(str(event.get("transaction", "request")))
        safe["request"] = {
            "url": performance_route(request.get("url", "")),
            "method": request.get("method", ""),
        }
        safe["spans"] = [
            {
                key: span[key]
                for key in (
                    "span_id",
                    "parent_span_id",
                    "trace_id",
                    "op",
                    "description",
                    "start_timestamp",
                    "timestamp",
                    "status",
                )
                if key in span
            }
            for span in event.get("spans", [])
            if isinstance(span, dict)
        ]
        trace = (
            event.get("contexts", {}).get("trace", {})
            if isinstance(event.get("contexts"), dict)
            else {}
        )
        safe["contexts"] = (
            {
                "trace": {
                    key: trace[key]
                    for key in ("trace_id", "span_id", "parent_span_id", "op", "status")
                    if key in trace
                }
            }
            if isinstance(trace, dict)
            else {}
        )
        status = (
            event.get("tags", {}).get("http.status_code")
            if isinstance(event.get("tags"), dict)
            else None
        )
        if status is not None:
            safe["tags"] = {"http.status_code": status}
        return safe
    user = event.get("user")
    if isinstance(user, dict):
        user.pop("ip_address", None)
    return event


def build_options(*, dsn, environment, release, traces_sample_rate):
    """Sentry 초기화 옵션을 만든다. DSN이 없으면 None을 돌려준다."""
    if not dsn:
        return None
    from sentry_sdk.integrations.django import DjangoIntegration
    from sentry_sdk.integrations.logging import LoggingIntegration

    return dict(
        dsn=dsn,
        environment=environment,
        release=release or None,
        traces_sample_rate=traces_sample_rate,
        send_default_pii=False,
        include_local_variables=False,
        max_request_body_size="never",
        before_send=scrub_event,
        before_send_transaction=scrub_event,
        integrations=[
            DjangoIntegration(),
            LoggingIntegration(level=logging.INFO, event_level=logging.ERROR),
        ],
    )


def init_sentry(*, dsn, environment, release, traces_sample_rate):
    """DSN이 있을 때만 Sentry를 초기화한다. 초기화 여부를 돌려준다."""
    options = build_options(
        dsn=dsn,
        environment=environment,
        release=release,
        traces_sample_rate=traces_sample_rate,
    )
    if options is None:
        return False
    import sentry_sdk

    sentry_sdk.init(**options)
    return True
