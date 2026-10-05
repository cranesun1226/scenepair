"""개발 환경의 로컬 QA 인플루언서 로그인 전용 화면."""

from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth import authenticate, login
from django.http import Http404, HttpResponse, HttpResponseRedirect
from django.middleware.csrf import get_token
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from config.surfaces import LOOPBACK_HOSTS, host_matches_surface
from creators.models import CreatorProfile


@never_cache
@require_http_methods(["GET", "POST"])
@sensitive_post_parameters("password")
def local_qa_login(request):
    host = urlsplit(f"//{request.get_host()}").hostname or ""
    if (
        not settings.DEBUG
        or host not in LOOPBACK_HOSTS
        or not host_matches_surface(request.get_host(), settings.INFLUENCER_SITE_URL)
    ):
        raise Http404

    if request.method == "POST":
        username = request.POST.get("username", "")
        password = request.POST.get("password", "")
        user = authenticate(request, username=username, password=password)
        if (
            user is not None
            and user.is_active
            and username.startswith("qa-local-creator-")
            and CreatorProfile.objects.filter(user=user).exists()
        ):
            login(request, user)
            return HttpResponseRedirect("/")
        notice = '<p role="alert">QA 계정 또는 비밀번호를 확인해 주세요.</p>'
    else:
        notice = ""

    token = get_token(request)
    return HttpResponse(
        '<!doctype html><html lang="ko"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        "<title>로컬 QA 인플루언서 로그인</title>"
        '<main style="max-width:28rem;margin:4rem auto;font:16px system-ui">'
        "<h1>로컬 QA 인플루언서 로그인</h1>"
        f'{notice}<form class="ph-no-capture" method="post"><input type="hidden" name="csrfmiddlewaretoken" value="{token}">'
        '<p><label>계정명<br><input name="username" autocomplete="username" required></label></p>'
        '<p><label>비밀번호<br><input name="password" type="password" autocomplete="current-password" required></label></p>'
        '<button type="submit">로그인</button></form></main></html>',
        content_type="text/html; charset=utf-8",
        status=401 if notice else 200,
    )
