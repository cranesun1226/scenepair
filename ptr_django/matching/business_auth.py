"""광고주 이메일+비밀번호 인증. 인플루언서 카카오 로그인과 분리된다."""

import hashlib
import uuid
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model, login, update_session_auth_hash
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.core.validators import validate_email
from django.db import transaction
from django.http import JsonResponse
from django.utils import timezone
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_GET, require_POST

from accounts.models import KakaoIdentity
from accounts.views import bounce, stamp_url
from config.analytics import capture_event, identify_current
from config.surfaces import host_matches_surface
from creators.models import CreatorProfile
from creators.views import body, error

from .models import BusinessAccount, BusinessAuthAttempt, ContactPreference
from .services import email_ready
from .views import surface_api

LOGIN_LIMIT = 10
LOGIN_WINDOW = timedelta(minutes=10)
SEND_LIMIT = 5
SEND_WINDOW = timedelta(hours=1)


class EmailVerifyTokenGenerator(PasswordResetTokenGenerator):
    key_salt = "porturun.business.email.verify.v1"


verify_tokens = EmailVerifyTokenGenerator()
reset_tokens = PasswordResetTokenGenerator()


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def normalize_email(value):
    """로그인 식별자로 쓰는 이메일. 소문자 정규화 실패는 한글로 알린다."""
    email = str(value or "").strip().lower()
    try:
        validate_email(email)
        if len(email) > 254:
            raise ValidationError("로그인 이메일을 확인해 주세요.")
    except ValidationError:
        raise ValidationError("로그인 이메일을 확인해 주세요.")
    return email


def validate_business_password(password, user):
    """장고 기본 검증(길이·흔한 조합·유사도)을 쓰고 안내는 한글로 통일한다."""
    try:
        validate_password(password, user)
    except ValidationError:
        raise ValidationError("비밀번호는 8자 이상으로, 흔한 조합을 피해 입력해 주세요.")


def record_attempt(email, kind, success):
    BusinessAuthAttempt.objects.create(
        email_hash=digest(email), kind=kind, success=success
    )
    BusinessAuthAttempt.objects.filter(
        created_at__lt=timezone.now() - timedelta(hours=25)
    ).delete()


def limited(email, kind):
    """로그인은 실패만, 메일 발송은 전체 시도를 제한한다."""
    limit, window = (
        (LOGIN_LIMIT, LOGIN_WINDOW)
        if kind == BusinessAuthAttempt.Kind.LOGIN
        else (SEND_LIMIT, SEND_WINDOW)
    )
    attempts = BusinessAuthAttempt.objects.filter(
        email_hash=digest(email),
        kind=kind,
        created_at__gte=timezone.now() - window,
    )
    if kind == BusinessAuthAttempt.Kind.LOGIN:
        attempts = attempts.filter(success=False)
    return attempts.count() >= limit


def uid_for(user):
    return urlsafe_base64_encode(force_bytes(user.pk))


def user_for_uid(uid):
    try:
        return get_user_model().objects.get(pk=force_str(urlsafe_base64_decode(uid)))
    except (ValueError, TypeError, OverflowError, get_user_model().DoesNotExist):
        return None


def send_link(email, subject, intro, path, user, tokens):
    link = (
        settings.ADVERTISER_SITE_URL + path + "?uid=" + uid_for(user) + "&token=" + tokens.make_token(user)
    )
    send_mail(
        subject,
        f"{intro}\n\n{link}\n\n이 링크는 24시간 동안 유효합니다. 본인이 요청하지 않았다면 무시해 주세요.",
        settings.DEFAULT_FROM_EMAIL,
        [email],
    )


def business_for(user):
    if user is None:
        return None
    return BusinessAccount.objects.select_related("user").filter(user=user).first()


def mark_verified(user, business):
    preference, _ = ContactPreference.objects.get_or_create(user=user)
    if business.login_email and (
        not preference.email
        or preference.email.lower() == business.login_email.lower()
    ):
        preference.email = business.login_email
        preference.email_verified = True
        preference.save(update_fields=["email", "email_verified"])
    return preference


@surface_api("business", authenticated=False)
@require_POST
@sensitive_post_parameters("password")
@transaction.atomic
def business_signup(request):
    """광고주 가입. 이메일 인증 전에는 로그인할 수 없다."""
    if not email_ready():
        return error("EMAIL_UNAVAILABLE", 503)
    data = body(request)
    email = normalize_email(data.get("email"))
    if limited(email, BusinessAuthAttempt.Kind.SEND):
        return error("RATE_LIMITED", 429)
    user = get_user_model()(username="biz_" + uuid.uuid4().hex)
    validate_business_password(data.get("password") or "", user)
    if BusinessAccount.objects.filter(login_email__iexact=email).exists():
        return error("EMAIL_TAKEN", 409)
    user.set_password(data["password"])
    user.save()
    BusinessAccount.objects.create(user=user, login_email=email)
    ContactPreference.objects.create(user=user, email=email)
    record_attempt(email, BusinessAuthAttempt.Kind.SEND, True)
    send_link(
        email,
        "[포투런] 광고주 이메일 인증",
        "아래 링크를 눌러 광고주 이메일 인증을 완료해 주세요.",
        "/api/business/auth/verify-email/",
        user,
        verify_tokens,
    )
    capture_event(
        request,
        "auth_signed_up",
        {"method": "email"},
        distinct_id=identify_current(user),
        role="business",
    )
    return JsonResponse({"ok": True}, status=201)


@require_GET
def business_verify_email(request):
    """인증 메일 링크. 성공·실패 모두 비즈니스 홈으로 바운스한다."""
    if not host_matches_surface(request.get_host(), settings.ADVERTISER_SITE_URL):
        return error("WRONG_SURFACE", 404)
    user = user_for_uid(request.GET.get("uid", ""))
    business = business_for(user)
    if (
        not user
        or not user.is_active
        or not business
        or not verify_tokens.check_token(user, request.GET.get("token", ""))
    ):
        return bounce("business", "INVALID_VERIFY_LINK")
    with transaction.atomic():
        mark_verified(user, business)
    return bounce("business", "EMAIL_VERIFIED")


@surface_api("business", authenticated=False)
@require_POST
@sensitive_post_parameters()
def business_verify_resend(request):
    if not email_ready():
        return error("EMAIL_UNAVAILABLE", 503)
    email = normalize_email(body(request).get("email"))
    if limited(email, BusinessAuthAttempt.Kind.SEND):
        return error("RATE_LIMITED", 429)
    business = BusinessAccount.objects.filter(login_email__iexact=email).first()
    if not business or not business.user.is_active:
        return error("EMAIL_NOT_FOUND", 404)
    record_attempt(email, BusinessAuthAttempt.Kind.SEND, True)
    send_link(
        email,
        "[포투런] 광고주 이메일 인증",
        "아래 링크를 눌러 광고주 이메일 인증을 완료해 주세요.",
        "/api/business/auth/verify-email/",
        business.user,
        verify_tokens,
    )
    return JsonResponse({"ok": True})


@surface_api("business", authenticated=False)
@require_POST
@sensitive_post_parameters("password")
def business_login(request):
    data = body(request)
    email = normalize_email(data.get("email"))
    business = BusinessAccount.objects.filter(login_email__iexact=email).first()
    if not business:
        record_attempt(email, BusinessAuthAttempt.Kind.LOGIN, False)
        return error("INVALID_CREDENTIALS", 401)
    if limited(email, BusinessAuthAttempt.Kind.LOGIN):
        return error("RATE_LIMITED", 429)
    user = business.user
    if not user.is_active:
        return error("LOGIN_DISABLED", 403)
    if CreatorProfile.objects.filter(user=user).exists() or KakaoIdentity.objects.filter(
        user=user, linked=True
    ).exists():
        return error("ACCOUNT_SEPARATED", 403)
    if not user.has_usable_password():
        # 카카오에서 넘어온 계정의 최초 비밀번호 설정을 메일로 유도한다.
        if limited(email, BusinessAuthAttempt.Kind.SEND):
            return error("RATE_LIMITED", 429)
        if not email_ready():
            return error("PASSWORD_SETUP_UNAVAILABLE", 503)
        record_attempt(email, BusinessAuthAttempt.Kind.SEND, True)
        send_link(
            email,
            "[포투런] 광고주 비밀번호 설정",
            "아래 링크를 눌러 광고주 비밀번호를 설정해 주세요.",
            "/reset-password",
            user,
            reset_tokens,
        )
        return error("PASSWORD_SETUP_REQUIRED", 403)
    if not data.get("password") or not user.check_password(data["password"]):
        record_attempt(email, BusinessAuthAttempt.Kind.LOGIN, False)
        return error("INVALID_CREDENTIALS", 401)
    preference = ContactPreference.objects.filter(user=user).first()
    if not (
        preference
        and preference.email_verified
        and preference.email.lower() == business.login_email.lower()
    ):
        return error("EMAIL_NOT_VERIFIED", 403)
    record_attempt(email, BusinessAuthAttempt.Kind.LOGIN, True)
    login(request, user)
    capture_event(
        request,
        "auth_logged_in",
        {"method": "email"},
        distinct_id=identify_current(user),
        role="business",
    )
    return JsonResponse({"ok": True, "stamp_url": stamp_url("business", "set")})


@surface_api("business", authenticated=False)
@require_POST
@sensitive_post_parameters()
def business_password_reset(request):
    if not email_ready():
        return error("EMAIL_UNAVAILABLE", 503)
    email = normalize_email(body(request).get("email"))
    if limited(email, BusinessAuthAttempt.Kind.SEND):
        return error("RATE_LIMITED", 429)
    business = BusinessAccount.objects.filter(login_email__iexact=email).first()
    if not business or not business.user.is_active:
        return error("EMAIL_NOT_FOUND", 404)
    record_attempt(email, BusinessAuthAttempt.Kind.SEND, True)
    send_link(
        email,
        "[포투런] 광고주 비밀번호 재설정",
        "아래 링크를 눌러 광고주 비밀번호를 다시 설정해 주세요.",
        "/reset-password",
        business.user,
        reset_tokens,
    )
    return JsonResponse({"ok": True})


@surface_api("business", authenticated=False)
@require_POST
@sensitive_post_parameters("new_password")
@transaction.atomic
def business_password_reset_confirm(request):
    data = body(request)
    user = user_for_uid(data.get("uid", ""))
    business = business_for(user)
    if (
        not user
        or not user.is_active
        or not business
        or not reset_tokens.check_token(user, str(data.get("token", "")))
    ):
        return error("INVALID_RESET_LINK", 400)
    validate_business_password(data.get("new_password") or "", user)
    user.set_password(data["new_password"])
    user.save(update_fields=["password"])
    # 재설정 링크를 받은 이메일은 소유가 확인된 것이다.
    mark_verified(user, business)
    return JsonResponse({"ok": True})


@surface_api("business")
@require_POST
@sensitive_post_parameters("current_password", "new_password")
def business_password_change(request):
    data = body(request)
    if not request.user.check_password(data.get("current_password") or ""):
        return error("INVALID_CREDENTIALS", 401)
    validate_business_password(data.get("new_password") or "", request.user)
    request.user.set_password(data["new_password"])
    request.user.save(update_fields=["password"])
    update_session_auth_hash(request, request.user)
    return JsonResponse({"ok": True})
