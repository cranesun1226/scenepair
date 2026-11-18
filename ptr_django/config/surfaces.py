"""역할별 로컬 진입점의 Host 판별을 한곳에서 관리한다."""

from urllib.parse import urlsplit

LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1", "[::1]"}


def host_matches_surface(request_host, surface_url):
    """같은 포트의 localhost와 loopback 별칭은 로컬에서 같은 진입점으로 본다."""
    try:
        request = urlsplit(f"//{request_host}")
        surface = urlsplit(surface_url)
    except ValueError:
        return False

    request_name = (request.hostname or "").lower()
    surface_name = (surface.hostname or "").lower()
    return request.port == surface.port and (
        request_name == surface_name
        or (request_name in LOOPBACK_HOSTS and surface_name in LOOPBACK_HOSTS)
    )


def is_scenepair_host(request):
    from django.conf import settings

    return bool(settings.SCENEPAIR_SITE_URL) and host_matches_surface(
        request.get_host(), settings.SCENEPAIR_SITE_URL
    )


def influencer_main_enabled():
    """기존 세 진입점 설정도 rollback 동안 계속 지원한다."""
    from django.conf import settings

    return host_matches_surface(
        urlsplit(settings.PUBLIC_SITE_URL).netloc, settings.INFLUENCER_SITE_URL
    )


def entry_role(request):
    from django.conf import settings

    if not influencer_main_enabled():
        return None
    if host_matches_surface(request.get_host(), settings.PUBLIC_SITE_URL):
        return "creator"
    if host_matches_surface(request.get_host(), settings.ADVERTISER_SITE_URL):
        return "business"
    return None


def entry_cookie_prefix(request):
    """같은 도메인의 인증 대기와 콘솔을 서로 다른 세션으로 유지한다."""
    from django.conf import settings

    if influencer_main_enabled():
        role = entry_role(request)
        if role and request.path.startswith("/api/entry/"):
            return "porturun_business_entry" if role == "business" else "porturun_entry"
    elif host_matches_surface(request.get_host(), settings.PUBLIC_SITE_URL):
        return "porturun_entry"
    return None
