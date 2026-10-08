"""제품별 인증 이후 복귀 경로. URL은 권한 부여 수단이 아니다."""

from urllib.parse import parse_qsl, urlencode, urlsplit

from .views import sanitize_next

COMMON = frozenset({"/console", "/console/discover", "/settings", "/onboarding"})
ROLE_PATHS = {
    "creator": COMMON | {"/console/channels", "/onboarding/channel", "/connect"},
    "business": COMMON | {"/console/company", "/console/credits", "/payments/return"},
}
RETURN_PATHS = frozenset({"/"}).union(*ROLE_PATHS.values())


def product_return_target(role, value):
    target = sanitize_next(value)
    if not target or urlsplit(target).path not in ROLE_PATHS.get(role, ()):
        return "/console"
    url = urlsplit(target)
    query = urlencode([(key, value) for key, value in parse_qsl(url.query) if key != "notice"])
    return url.path + ("?" + query if query else "")
