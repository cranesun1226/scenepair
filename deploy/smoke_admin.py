"""운영 모드의 격리 smoke DB에서만 MFA·CSRF·복구 경계를 검증한다."""
import os
import secrets

import pyotp
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from accounts.admin_security import encrypt_secret, new_recovery_codes
from accounts.models import AdminCredential

assert os.environ.get("SMOKE_PROJECT", "").startswith("porturun-smoke-")
assert not settings.DEBUG
with transaction.atomic():
    username, password = "smoke-admin-" + secrets.token_hex(8), secrets.token_urlsafe(32)
    user = get_user_model().objects.create_user(username=username, password=password, is_staff=True)
    secret = pyotp.random_base32()
    codes, hashes = new_recovery_codes()
    AdminCredential.objects.create(user=user, secret=encrypt_secret(secret), confirmed_at=timezone.now(), recovery_hashes=hashes)
    client = Client(enforce_csrf_checks=True, HTTP_X_FORWARDED_PROTO="https", HTTP_HOST="localhost", HTTP_ORIGIN="https://localhost")
    login_url, mfa_url, index = reverse("admin:login"), reverse("admin:security_mfa"), reverse("admin:index")
    response = client.get(login_url)
    csrf = response.cookies[settings.ADMIN_CSRF_COOKIE_NAME]
    assert csrf["secure"]
    assert client.post(login_url, {"username": username, "password": password}).status_code == 403
    response = client.post(login_url, {"username": username, "password": password, "csrfmiddlewaretoken": csrf.value})
    assert response.status_code == 302
    cookie = response.cookies[settings.ADMIN_SESSION_COOKIE_NAME]
    assert cookie["secure"] and cookie["httponly"] and cookie["path"] == index
    assert client.get(index).status_code == 302
    response = client.post(mfa_url, {"token": pyotp.TOTP(secret).now(), "csrfmiddlewaretoken": csrf.value})
    assert response.status_code == 302
    assert client.get(index).status_code == 200
    new_csrf = client.cookies[settings.ADMIN_CSRF_COOKIE_NAME].value
    assert client.post(reverse("admin:logout"), {"csrfmiddlewaretoken": new_csrf}).status_code == 302
    assert client.get(index).status_code == 302
    # 복구 로그인을 거쳐도 비밀번호 단계와 CSRF 검증이 생략되지 않는다.
    csrf = client.get(login_url).cookies[settings.ADMIN_CSRF_COOKIE_NAME].value
    assert client.post(login_url, {"username": username, "password": password, "csrfmiddlewaretoken": csrf}).status_code == 302
    assert client.post(mfa_url, {"token": codes[0], "csrfmiddlewaretoken": csrf}).status_code == 302
    assert client.get(index).status_code == 200
    transaction.set_rollback(True)
print("운영 관리자 보안 스모크 통과: MFA·CSRF·전용 쿠키·로그아웃·복구 코드")
