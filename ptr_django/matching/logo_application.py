"""서명된 로고 적용 의도만 이어 준다. 인증 권한이나 임의 POST를 보관하지 않는다."""

import time

from django.conf import settings
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.utils.crypto import constant_time_compare

from accounts.admin_security import digest

SALT = "porturun.logo-application.v1"


def sign_application(request, snapshot, reason="", *, issued=None):
    return signing.dumps({
        "actor": request.user.pk,
        "session": digest("logo-session", request.session.session_key),
        "version": request.session["admin_auth"]["version"],
        "snapshot": snapshot,
        "reason": reason,
        "issued": time.time() if issued is None else issued,
    }, salt=SALT, compress=True)


def read_application(request, token):
    try:
        data = signing.loads(token, salt=SALT, max_age=settings.ADMIN_REAUTH_SECONDS)
    except signing.BadSignature as exc:
        raise PermissionDenied("로고 적용 확인이 만료되었거나 유효하지 않습니다. 목록에서 다시 확인해 주세요.") from exc
    if (
        not getattr(request, "admin_verified", False)
        or not 0 <= time.time() - data["issued"] < settings.ADMIN_REAUTH_SECONDS
        or data["actor"] != request.user.pk
        or data["version"] != request.session["admin_auth"]["version"]
        or not constant_time_compare(data["session"], digest("logo-session", request.session.session_key))
    ):
        raise PermissionDenied("현재 운영자 로그인에서 확인한 로고 작업만 처리할 수 있습니다.")
    return data
