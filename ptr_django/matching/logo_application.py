"""검수 로고 적용 확인을 현재 MFA 로그인과 선택한 증빙에 묶는다."""

from django.core import signing
from django.core.exceptions import PermissionDenied
from django.utils.crypto import constant_time_compare

from accounts.admin_security import digest, require_admin_session

SALT = "porturun.logo-application.v2"


def require_application_session(request, credential=None):
    """잠금 대기 후에도 최초 MFA 세션의 만료·철회를 공통 경계로 검사한다."""
    require_admin_session(request, credential)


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
