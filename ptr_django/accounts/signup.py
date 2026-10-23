"""회원 필수 문서 확인 전에는 가입 완료 화면과 계정 복구만 허용한다."""

import re
from urllib.parse import urlencode

from django.http import JsonResponse
from django.middleware.csrf import get_token
from django.utils.deprecation import MiddlewareMixin

from .views import bounce_path, has_surface_role, sanitize_next, surface

COMPLETION_PATH = "/signup/complete"
# 인증·복구·개인정보 권리는 가입 보완 중에도 이용할 수 있다.
ACCOUNT_PATHS = frozenset(
    {
        "/api/auth/entry/start/",
        "/api/auth/entry/finish/",
        "/api/auth/kakao/start/",
        "/api/auth/kakao/callback/",
        "/api/auth/logout/",
        "/api/auth/kakao/unlink/",
        "/api/webhooks/kakao/unlink/",
        "/api/account/legal-acceptances/",
        "/api/account/support-cases/",
        "/api/account/withdraw/",
        "/api/business/auth/signup/",
        "/api/business/auth/login/",
        "/api/business/auth/logout/",
        "/api/business/auth/enrollment/continue/",
        "/api/business/auth/enrollment/email/",
        "/api/business/auth/verify-email/",
        "/api/business/auth/verify-email/resend/",
        "/api/business/auth/password-reset/",
        "/api/business/auth/password-reset/confirm/",
        "/api/business/auth/password-change/",
    }
)
SESSION_PATHS = {"creator": "/api/auth/me/", "business": "/api/business/auth/me/"}
PAYMENT_RECOVERY = re.compile(
    r"^/api/business/credits/orders/[0-9a-f-]{36}/(?:confirm/|recover/|refunds/)?$"
)


def completion_url(target="/"):
    target = sanitize_next(target) or "/"
    # 가입 경로를 복귀 대상으로 삼으면 완료 후에도 같은 화면을 반복한다.
    from .product_routes import RETURN_PATHS

    if target.split("?", 1)[0] not in RETURN_PATHS:
        target = "/"
    return COMPLETION_PATH + "?" + urlencode({"next": target})


def member_destination(user, target="/"):
    from compliance.services import legal_state

    return (
        completion_url(target) if legal_state(user)["required"] else (sanitize_next(target) or "/")
    )


def pending_session(request, side, state):
    """인증 세션은 유지하되 동의 전 회사·채널·연락처 데이터를 전달하지 않는다."""
    from . import kakao

    payload = {
        "user": {
            "name": request.user.first_name
            or ("광고주 담당자" if side == "business" else "인플루언서")
        },
        "legal_state": state,
        "analytics_id": None,
        "csrf_token": get_token(request),
        "contact": {
            "email": "",
            "email_enabled": False,
            "email_verified": False,
            "email_available": False,
        },
        "oauth_configured": False,
    }
    if side == "business":
        payload.update(
            business=None,
            pending_enrollment=None,
            password_auth=True,
            email_verified=False,
            needs_password_setup=False,
        )
    else:
        payload.update(
            kakao_configured=kakao.configured(),
            verified=False,
            verified_channel_count=0,
            matching_onboarded=False,
            matching_setup=False,
        )
    return JsonResponse(payload)


class SignupGateMiddleware(MiddlewareMixin):
    def process_view(self, request, view_func, view_args, view_kwargs):
        from django.conf import settings

        from .beta import public_read, public_review

        if settings.PUBLIC_BETA_ENABLED and (
            public_read(request) or public_review(request) or request.path == "/api/beta/interest/"
        ):
            return None
        # 공개 정책·결제/provider 웹훅·운영 센터는 회원 업무 콘솔과 분리한다.
        if not request.path.startswith("/api/"):
            return None
        side = surface(request)
        if not side or not has_surface_role(request.user, side):
            return None
        from compliance.services import legal_state

        state = legal_state(request.user)
        if not state["required"]:
            return None
        if request.path == SESSION_PATHS[side] and request.method == "GET":
            response = pending_session(request, side, state)
        elif (
            request.path.startswith("/api/entry/")
            or request.path in ACCOUNT_PATHS
            or request.path == "/api/legal/"
            or request.path.startswith("/api/legal/documents/")
        ):
            return None
        elif request.path in {"/api/payments/toss/webhook/", "/api/health/"}:
            return None
        elif side == "business" and PAYMENT_RECOVERY.fullmatch(request.path):
            # 기존 결제 결과 확인·복구·환불은 동의를 새로 요구해 지연하지 않는다.
            # URL 예외는 승인 권한이 아니다. confirm_order가 구매 문서 증거를
            # 검사하며 구형 승인 시도·결제 기록은 제공자 GET으로만 복구한다.
            # 소유권·과금 서비스 검증은 해당 엔드포인트에서 계속 적용한다.
            return None
        elif (
            request.path in {"/api/auth/youtube/start/", "/api/auth/youtube/callback/"}
            and request.headers.get("Accept") != "application/json"
        ):
            response = bounce_path(side, completion_url("/connect"))
        else:
            response = JsonResponse(
                {"error": "SIGNUP_REQUIRED", "completion_url": completion_url()}, status=403
            )
        response["Cache-Control"] = "private, no-store"
        return response
