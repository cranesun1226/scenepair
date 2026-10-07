"""포트가 쿠키를 구분하지 않는 로컬에서도 역할별 세션을 분리한다."""

from django.conf import settings
from django.contrib.sessions.middleware import SessionMiddleware
from django.utils.deprecation import MiddlewareMixin

from config.admin_route import ADMIN_PATH, is_admin_path
from config.surfaces import entry_cookie_prefix, host_matches_surface


def is_business(request):
    return host_matches_surface(request.get_host(), settings.ADVERTISER_SITE_URL)


def rename_cookie(response, source, target):
    if source in response.cookies:
        original = response.cookies[source]
        response.cookies[target] = original.value
        for key in original.keys():
            response.cookies[target][key] = original[key]
        del response.cookies[source]


class SurfaceSessionMiddleware(SessionMiddleware):
    def process_request(self, request):
        if is_admin_path(request.path):
            request.COOKIES = {
                **request.COOKIES,
                settings.SESSION_COOKIE_NAME: request.COOKIES.get(
                    settings.ADMIN_SESSION_COOKIE_NAME, ""
                ),
            }
        elif prefix := entry_cookie_prefix(request):
            request.COOKIES = {
                **request.COOKIES,
                settings.SESSION_COOKIE_NAME: request.COOKIES.get(prefix + "_session", ""),
            }
        elif is_business(request):
            request.COOKIES = {
                **request.COOKIES,
                settings.SESSION_COOKIE_NAME: request.COOKIES.get("porturun_business_session", ""),
            }
        super().process_request(request)

    def process_response(self, request, response):
        response = super().process_response(request, response)
        if is_admin_path(request.path):
            rename_cookie(
                response, settings.SESSION_COOKIE_NAME, settings.ADMIN_SESSION_COOKIE_NAME
            )
            if settings.ADMIN_SESSION_COOKIE_NAME in response.cookies:
                response.cookies[settings.ADMIN_SESSION_COOKIE_NAME]["path"] = "/" + ADMIN_PATH
        elif prefix := entry_cookie_prefix(request):
            rename_cookie(response, settings.SESSION_COOKIE_NAME, prefix + "_session")
        elif is_business(request):
            rename_cookie(response, settings.SESSION_COOKIE_NAME, "porturun_business_session")
        return response


class SurfaceCsrfMiddleware(MiddlewareMixin):
    """인증 대기·역할 콘솔·운영자의 CSRF 쿠키를 분리한다."""

    def process_request(self, request):
        if is_admin_path(request.path):
            request.COOKIES = {
                **request.COOKIES,
                settings.CSRF_COOKIE_NAME: request.COOKIES.get(settings.ADMIN_CSRF_COOKIE_NAME, ""),
            }
        elif prefix := entry_cookie_prefix(request):
            request.COOKIES = {
                **request.COOKIES,
                settings.CSRF_COOKIE_NAME: request.COOKIES.get(prefix + "_csrf", ""),
            }
        elif is_business(request):
            request.COOKIES = {
                **request.COOKIES,
                settings.CSRF_COOKIE_NAME: request.COOKIES.get("porturun_business_csrf", ""),
            }

    def process_response(self, request, response):
        if is_admin_path(request.path):
            rename_cookie(response, settings.CSRF_COOKIE_NAME, settings.ADMIN_CSRF_COOKIE_NAME)
            if settings.ADMIN_CSRF_COOKIE_NAME in response.cookies:
                response.cookies[settings.ADMIN_CSRF_COOKIE_NAME]["path"] = "/" + ADMIN_PATH
        elif prefix := entry_cookie_prefix(request):
            rename_cookie(response, settings.CSRF_COOKIE_NAME, prefix + "_csrf")
        elif is_business(request):
            rename_cookie(response, settings.CSRF_COOKIE_NAME, "porturun_business_csrf")
        return response
