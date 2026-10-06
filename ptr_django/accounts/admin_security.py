"""운영 인증의 공통 경계: MFA·세션·DB 제한·최소 감사 기록."""

import ipaddress
import secrets
import time
import unicodedata

import pyotp
from cryptography.fernet import Fernet
from django.conf import settings
from django.contrib.auth import logout
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.utils.deprecation import MiddlewareMixin

from config.admin_route import is_admin_path

from .models import AdminAuditEvent, AdminAuthLimit, AdminCredential

REASONS = (
    ("support", "회원 요청 처리"),
    ("incident", "보안 사고 대응"),
    ("policy", "운영 정책에 따른 조치"),
    ("offboarding", "담당자 변경·권한 회수"),
    ("recovery", "접근 복구"),
)
REASON_CODES = {code for code, _ in REASONS}
AUDIT_EVENTS = {
    "password_failed",
    "password_verified",
    "mfa_failed",
    "login_succeeded",
    "login_throttled",
    "mfa_enrolled",
    "recovery_used",
    "reauth_succeeded",
    "reauth_failed",
    "logout",
    "session_expired",
    "session_revoked",
    "permission_denied",
    "sensitive_action",
    "privileges_changed",
    "password_changed",
    "record_viewed",
    "record_exported",
    "operator_created",
    "operator_disabled",
    "enrollment_issued",
    "mfa_reset",
    "auth_unlocked",
    "sessions_revoked",
    "emergency_login",
    "request_failed",
    "alert_retried",
}
ALERT_EVENTS = {
    "login_throttled",
    "recovery_used",
    "privileges_changed",
    "operator_created",
    "operator_disabled",
    "mfa_reset",
    "emergency_login",
}


def digest(kind, value):
    return salted_hmac(f"porturun.admin.{kind}", str(value), algorithm="sha256").hexdigest()


def client_ip(request):
    raw = request.META.get("REMOTE_ADDR", "")
    # 신뢰된 Caddy만 원본 헤더를 덮어쓰며 앱 포트는 외부에 게시하지 않는다.
    if settings.TRUST_PROXY:
        raw = request.META.get("HTTP_X_FORWARDED_FOR", raw).split(",")[-1].strip()
    try:
        address = ipaddress.ip_address(raw)
        # IPv6 주소를 바꿔가며 제한을 회피하지 못하도록 /64로 묶는다.
        return (
            str(ipaddress.ip_network(f"{address}/64", strict=False))
            if address.version == 6
            else str(address)
        )
    except ValueError:
        return "unknown"


def audit(event, *, request=None, actor=None, subject=None, reason="", resource="", alert=False):
    if event not in AUDIT_EVENTS or (reason and reason not in REASON_CODES):
        raise ValueError("Unsupported admin audit code")
    if actor is None and request is not None:
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            actor = user
    return AdminAuditEvent.objects.create(
        actor=actor,
        actor_key=digest("actor", actor.pk) if actor else "",
        subject_key=digest("subject", subject) if subject is not None else "",
        ip_key=digest("ip", client_ip(request)) if request is not None else "",
        event=event,
        reason=reason,
        resource=resource,
        alert_status="PENDING" if alert or event in ALERT_EVENTS else "",
    )


def account_limit_key(username):
    return digest("limit-account", unicodedata.normalize("NFKC", username).casefold())


def reserve_auth_attempt(request, username):
    """동시 요청도 먼저 예산을 소비한다. 성공해도 IP 예산은 초기화하지 않는다."""
    now = timezone.now()
    buckets = [
        (account_limit_key(username), settings.ADMIN_ACCOUNT_ATTEMPTS),
        (digest("limit-ip", client_ip(request)), settings.ADMIN_IP_ATTEMPTS),
    ]
    retry_after, should_alert = 0, False
    with transaction.atomic():
        # 잠금 순서를 고정해 프로세스 간 교착을 피한다.
        for key, ceiling in sorted(buckets):
            AdminAuthLimit.objects.get_or_create(key=key)
            row = AdminAuthLimit.objects.select_for_update().get(key=key)
            age = (now - row.window_at).total_seconds()
            if age >= settings.ADMIN_AUTH_WINDOW_SECONDS:
                row.window_at, row.attempts, age = now, 0, 0
            if row.attempts >= ceiling:
                retry_after = max(retry_after, int(settings.ADMIN_AUTH_WINDOW_SECONDS - age) + 1)
                should_alert |= row.attempts == ceiling
                row.attempts = ceiling + 1  # 경보는 버킷당 한 번, 공격 요청마다 생성하지 않는다.
            else:
                row.attempts += 1
            row.save(update_fields=["window_at", "attempts"])
        if should_alert:
            audit("login_throttled", request=request, subject=account_limit_key(username))
    return retry_after


def clear_account_limit(username):
    AdminAuthLimit.objects.filter(key=account_limit_key(username)).delete()


def encrypt_secret(secret):
    return Fernet(settings.ADMIN_MFA_ENCRYPTION_KEY.encode()).encrypt(secret.encode()).decode()


def decrypt_secret(value):
    return Fernet(settings.ADMIN_MFA_ENCRYPTION_KEY.encode()).decrypt(value.encode()).decode()


def matching_step(secret, token, last_step=-1):
    if len(token) != 6 or not token.isascii() or not token.isdigit():
        return None
    step = int(time.time()) // 30
    otp = pyotp.TOTP(secret)
    for candidate in (step, step - 1, step + 1):
        if candidate > last_step and constant_time_compare(otp.at(candidate * 30), token):
            return candidate
    return None


def new_recovery_codes():
    codes = [secrets.token_hex(16) for _ in range(10)]
    return codes, [digest("recovery", code) for code in codes]


def consume_factor(credential, token):
    """호출자가 select_for_update 잠금을 보유해야 한다. 같은 코드 재사용을 거부한다."""
    token = token.strip().replace(" ", "").replace("-", "")
    if credential.confirmed_at is None:
        return None
    if len(token) == 32:
        token_hash = digest("recovery", token.lower())
        for stored in credential.recovery_hashes:
            if constant_time_compare(stored, token_hash):
                credential.recovery_hashes = [
                    item for item in credential.recovery_hashes if item != stored
                ]
                credential.save(update_fields=["recovery_hashes"])
                return "recovery"
        return None
    step = matching_step(decrypt_secret(credential.secret), token, credential.last_step)
    if step is None:
        return None
    credential.last_step = step
    credential.save(update_fields=["last_step"])
    return "totp"


def mark_verified(request, credential):
    now = time.time()
    request.session.cycle_key()
    request.session["admin_auth"] = {
        "version": credential.version,
        "started": now,
        "seen": now,
        "reauth": now,  # 이전 슬롯의 세션 형식 호환용. 현재 코드는 최근 인증을 요구하지 않는다.
    }
    request.session.set_expiry(settings.ADMIN_IDLE_SECONDS)
    request.admin_verified = True


def require_admin_session(request, credential=None):
    """최초 MFA로 발급한 세션의 만료·철회를 검사하며 추가 인증을 요구하지 않는다."""
    marker = request.session.get("admin_auth", {})
    user = request.user
    now = time.time()
    if (
        not getattr(request, "admin_verified", False)
        or not user.is_authenticated
        or not user.is_active
        or not user.is_staff
        or not 0 <= now - marker.get("started", 0) < settings.ADMIN_ABSOLUTE_SECONDS
        or not 0 <= now - marker.get("seen", 0) < settings.ADMIN_IDLE_SECONDS
    ):
        raise PermissionDenied("관리자 로그인 세션이 만료되었습니다. 다시 로그인해 주세요.")
    if credential is None:
        credential = AdminCredential.objects.select_related("user").filter(user=user).first()
    if (
        credential is None
        or credential.confirmed_at is None
        or credential.version != marker.get("version")
        or credential.user_id != user.pk
        or not credential.user.is_active
        or not credential.user.is_staff
    ):
        raise PermissionDenied("현재 관리자 로그인으로 처리할 수 없습니다.")


def revoke_sessions(user, *, request=None, reason="", event="sessions_revoked"):
    from .services import invalidate_sessions

    with transaction.atomic():
        credential, _ = AdminCredential.objects.get_or_create(user=user)
        credential = AdminCredential.objects.select_for_update().get(pk=credential.pk)
        credential.version += 1
        credential.save(update_fields=["version"])
        audit(event, request=request, subject=user.pk, reason=reason)
    # 세대 검증이 Redis 캐시 잔존·동시 요청의 세션 재생성을 차단한다.
    invalidate_sessions(user.pk)


class AdminSecurityMiddleware(MiddlewareMixin):
    def process_request(self, request):
        request.admin_verified = False
        if not is_admin_path(request.path):
            return
        user = request.user
        marker = request.session.get("admin_auth", {})
        if not user.is_authenticated:
            return
        credential = AdminCredential.objects.filter(user=user).first()
        now = time.time()
        expired = (
            not marker
            or now - marker.get("started", 0) >= settings.ADMIN_ABSOLUTE_SECONDS
            or now - marker.get("seen", 0) >= settings.ADMIN_IDLE_SECONDS
        )
        revoked = (
            not user.is_active
            or not user.is_staff
            or credential is None
            or credential.confirmed_at is None
            or marker.get("version") != credential.version
        )
        if expired or revoked:
            audit("session_revoked" if revoked else "session_expired", request=request)
            logout(request)
            return
        request.admin_verified = True
        marker["seen"] = now
        request.session["admin_auth"] = marker
        request.session.set_expiry(
            max(
                1,
                int(
                    min(
                        settings.ADMIN_IDLE_SECONDS,
                        settings.ADMIN_ABSOLUTE_SECONDS - (now - marker["started"]),
                    )
                ),
            )
        )

    def process_response(self, request, response):
        if not is_admin_path(request.path):
            return response
        response["Cache-Control"] = "private, no-store, max-age=0"
        response["X-Robots-Tag"] = "noindex, nofollow"
        response["Referrer-Policy"] = "same-origin"
        response["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: https:; object-src 'none'; base-uri 'self'; "
            "form-action 'self'; frame-ancestors 'none'"
        )
        if getattr(request, "admin_verified", False):
            match = request.resolver_match
            name = match.url_name if match else ""
            if response.status_code == 403:
                audit("permission_denied", request=request)
            elif response.status_code >= 500:
                audit("request_failed", request=request, alert=True)
            elif response.status_code == 200 and request.method == "GET" and name:
                if (
                    name.endswith(("_change", "_changelist", "_download"))
                    or name == "operations_search"
                ):
                    audit(
                        "record_exported" if name.endswith("_download") else "record_viewed",
                        request=request,
                        resource=name,
                        subject=match.kwargs.get("object_id"),
                    )
        return response
