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
