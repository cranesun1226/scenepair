"""권한·업무 단위 테스트용 MFA 완료 픽스처. HTTP 인증 테스트에서는 사용하지 않는다."""

import time
from importlib import import_module

import pyotp
from django.conf import settings
from django.utils import timezone

from accounts.admin_security import encrypt_secret
from accounts.models import AdminCredential


def force_admin_login(client, user):
    client.force_login(user)
    credential, _ = AdminCredential.objects.get_or_create(
        user=user,
        defaults={
            "secret": encrypt_secret(pyotp.random_base32()),
            "confirmed_at": timezone.now(),
        },
    )
    if credential.confirmed_at is None:
        credential.secret = encrypt_secret(pyotp.random_base32())
        credential.confirmed_at = timezone.now()
        credential.save(update_fields=["secret", "confirmed_at"])
    store = import_module(settings.SESSION_ENGINE).SessionStore(
        session_key=client.cookies[settings.SESSION_COOKIE_NAME].value
    )
    stamp = time.time()
    store["admin_auth"] = {
        "version": credential.version,
        "started": stamp,
        "seen": stamp,
        "reauth": stamp,
    }
    store.save()
    client.cookies[settings.ADMIN_SESSION_COOKIE_NAME] = store.session_key
    del client.cookies[settings.SESSION_COOKIE_NAME]


def verified_admin_request(request):
    stamp = time.time()
    credential, _ = AdminCredential.objects.get_or_create(
        user=request.user,
        defaults={"secret": encrypt_secret(pyotp.random_base32()), "confirmed_at": timezone.now()},
    )
    request.session = {
        "admin_auth": {"started": stamp, "seen": stamp, "version": credential.version}
    }
    request.admin_verified = True
    post = request.POST.copy()
    post.setdefault("operation_reason", "support")
    request.POST = post
    return request
