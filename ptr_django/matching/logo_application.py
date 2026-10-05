"""검수 로고 적용 확인을 현재 MFA 로그인과 선택한 증빙에 묶는다."""

import time

from django.conf import settings
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.utils.crypto import constant_time_compare

from accounts.admin_security import digest

SALT = "porturun.logo-application.v2"


def require_application_session(request, credential=None):
    """추가 최근 인증 대신 기존 MFA 세션의 만료·철회를 잠금 대기 후에도 검사한다."""
    marker = request.session.get("admin_auth", {})
    now = time.time()
    if (
        not getattr(request, "admin_verified", False)
        or not 0 <= now - marker.get("started", 0) < settings.ADMIN_ABSOLUTE_SECONDS
        or not 0 <= now - marker.get("seen", 0) < settings.ADMIN_IDLE_SECONDS
    ):
        raise PermissionDenied(
            "관리자 로그인 세션이 만료되었습니다. 다시 로그인하고 로고를 확인해 주세요."
        )
    if credential is not None and (
        credential.confirmed_at is None
        or credential.version != marker.get("version")
        or credential.user_id != request.user.pk
        or not credential.user.is_active
        or not credential.user.is_staff
    ):
        raise PermissionDenied("현재 관리자 로그인으로 처리할 수 없습니다.")


def sign_application(request, snapshot, reason=""):
    require_application_session(request)
    return signing.dumps(
        {
            "actor": request.user.pk,
            "session": digest("logo-session", request.session.session_key),
            "version": request.session["admin_auth"]["version"],
            "snapshot": snapshot,
            "reason": reason,
        },
        salt=SALT,
        compress=True,
    )


def read_application(request, token):
    require_application_session(request)
    try:
        # 별도 확인 타이머 대신 같은 MFA 세션의 원래 만료 시각을 사용한다.
        data = signing.loads(token, salt=SALT)
    except signing.BadSignature as exc:
        raise PermissionDenied(
            "로고 적용 확인이 유효하지 않습니다. 목록에서 다시 확인해 주세요."
        ) from exc
    if (
        data["actor"] != request.user.pk
        or data["version"] != request.session["admin_auth"]["version"]
        or not constant_time_compare(
            data["session"], digest("logo-session", request.session.session_key)
        )
    ):
        raise PermissionDenied("현재 운영자 로그인에서 확인한 로고 작업만 처리할 수 있습니다.")
    return data
