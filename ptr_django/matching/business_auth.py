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
from django.db import IntegrityError, transaction
from django.http import JsonResponse
from django.utils import timezone
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_GET, require_POST

from accounts.models import KakaoIdentity
from accounts.signup import member_destination
from accounts.views import bounce, stamp_url, stamped
from config.analytics import capture_event, identify_current
from config.surfaces import host_matches_surface
from creators.models import CreatorProfile
from creators.views import body, error

from .api import surface_api
from .business_enrollment import (
    PENDING_KEY,
    email_is_verified,
    pending_business,
    queue_application,
    remember_enrollment,
)
from .forms import BusinessForm, form_instance
from .models import BusinessAccount, BusinessAuthAttempt, ContactPreference
from .services import email_ready

LOGIN_LIMIT = 10
LOGIN_WINDOW = timedelta(minutes=10)
SEND_LIMIT = 5
SEND_WINDOW = timedelta(hours=1)


class BusinessTokenGenerator(PasswordResetTokenGenerator):
    """로그인 이메일 변경 시 기존 링크를 무효화한다. 토큰은 현재 주소에만 유효하다."""

    def _make_hash_value(self, user, timestamp):
        base = super()._make_hash_value(user, timestamp)
        login_email = ""
        if user is not None and user.pk is not None:
            login_email = (
                BusinessAccount.objects.filter(user_id=user.pk)
                .values_list("login_email", flat=True)
                .first()
                or ""
            )
        return f"{base}{login_email.strip().lower()}"


class EmailVerifyTokenGenerator(BusinessTokenGenerator):
    key_salt = "porturun.business.email.verify.v1"


verify_tokens = EmailVerifyTokenGenerator()
reset_tokens = BusinessTokenGenerator()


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
    BusinessAuthAttempt.objects.create(email_hash=digest(email), kind=kind, success=success)
    BusinessAuthAttempt.objects.filter(created_at__lt=timezone.now() - timedelta(hours=25)).delete()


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
        settings.ADVERTISER_SITE_URL
        + path
        + "?uid="
        + uid_for(user)
        + "&token="
        + tokens.make_token(user)
    )
    send_mail(
        subject,
        f"{intro}\n\n{link}\n\n이 링크는 24시간 동안 유효합니다. 본인이 요청하지 않았다면 무시해 주세요.",
        settings.DEFAULT_FROM_EMAIL,
        [email],
    )


def mark_verified(user, business):
    """소유가 증명된 로그인 이메일로 연락처를 동기화한다.

    링크는 현재 로그인 이메일로 발송되므로 검증 성공 시 해당 주소가
    소유 확인된 것이다. 관리자 정정 등으로 어긋난 이전 값은 덮어쓴다.
    """
    preference, _ = ContactPreference.objects.get_or_create(user=user)
    if business.login_email:
        preference.email = business.login_email
        preference.email_verified = True
        preference.save(update_fields=["email", "email_verified"])
    return preference


@surface_api("business", authenticated=False)
@require_POST
@sensitive_post_parameters()
@transaction.atomic
def business_signup(request):
    """검증된 기업 로고를 포함한 가입 신청을 원자적으로 저장한다."""
    if settings.UNIFIED_AUTH_ENABLED:
        return JsonResponse(
            {"error": "SIGNUP_MOVED", "detail": "홈에서 가입을 시작해 주세요."}, status=409
        )
    if not email_ready():
        return error("EMAIL_UNAVAILABLE", 503)
    from .logo_integrity import owner_upload, registration_payload

    data = registration_payload(request)
    from compliance.content import REQUIRED
    from compliance.services import save_acceptances, validate_acceptances

    legal = validate_acceptances(data.get("legal_acceptances"), REQUIRED)
    content = owner_upload(request, data)
    email = normalize_email(data.get("email"))
    if limited(email, BusinessAuthAttempt.Kind.SEND):
        return error("RATE_LIMITED", 429)
    user = get_user_model()(username="biz_" + uuid.uuid4().hex)
    validate_business_password(data.get("password") or "", user)
    if BusinessAccount.objects.filter(login_email__iexact=email).exists():
        return error("EMAIL_TAKEN", 409)
    business = BusinessAccount(login_email=email)
    if "application" in data:
        if not isinstance(data["application"], dict):
            raise ValidationError("광고주 정보를 확인해 주세요.")
        business = form_instance(
            BusinessForm({**data["application"], "contact_email": email}, instance=business)
        )
        business.consented_at = timezone.now()
    user.set_password(data["password"])
    try:
        with transaction.atomic():
            user.save()
            business.user = user
            business.save()
            from .models import BusinessLogo

            logo = BusinessLogo.objects.create(business=business, content=content)
            from .logo_integrity import record_owner_declaration

            record_owner_declaration(user, logo)
            save_acceptances(user, legal, REQUIRED)
    except IntegrityError:
        return error("EMAIL_TAKEN", 409)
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
    if "application" in data:
        capture_event(
            request,
            "advertiser_application_submitted",
            distinct_id=identify_current(user),
            surface="advertiser",
            role="business",
        )
    remember_enrollment(request, user)
    return JsonResponse({"ok": True}, status=201)


@require_GET
def business_verify_email(request):
    """인증 메일 링크. 성공·실패 모두 광고주 홈으로 바운스한다."""
    if not host_matches_surface(request.get_host(), settings.ADVERTISER_SITE_URL):
        return error("WRONG_SURFACE", 404)
    user = user_for_uid(request.GET.get("uid", ""))
    if not user or not user.is_active:
        return bounce("business", "INVALID_VERIFY_LINK")
    with transaction.atomic():
        business = BusinessAccount.objects.select_for_update().filter(user=user).first()
        # 이메일 수정·비밀번호 변경과 경합해도 이전 소유 증명을 재사용하지 않는다.
        user.refresh_from_db()
        if (
            not business
            or not user.is_active
            or not verify_tokens.check_token(user, request.GET.get("token", ""))
        ):
            return bounce("business", "INVALID_VERIFY_LINK")
        already_verified = email_is_verified(business)
        mark_verified(user, business)
        if not already_verified:
            capture_event(
                request,
                "advertiser_email_verified",
                distinct_id=identify_current(user),
                surface="advertiser",
                role="business",
            )
        queue_application(request, business)
        pending = pending_business(request)
        if (
            not already_verified
            and pending
            and pending.pk == business.pk
            and (not request.user.is_authenticated or request.user.pk == user.pk)
        ):
            login(request, user)
            request.session.pop(PENDING_KEY, None)
            return stamped("business", "set", member_destination(user))
    return bounce("business", "EMAIL_VERIFIED")


@surface_api("business", authenticated=False)
@require_POST
def business_enrollment_continue(request):
    """다른 기기에서 메일을 확인해도 원래 가입한 브라우저에서는 이어간다."""
    business = pending_business(request)
    if not business or not email_is_verified(business):
        return error("EMAIL_NOT_VERIFIED", 403)
    if request.user.is_authenticated and request.user.pk != business.user_id:
        return error("INVALID_REQUEST", 409)
    login(request, business.user)
    request.session.pop(PENDING_KEY, None)
    return JsonResponse(
        {"stamp_url": stamp_url("business", "set", member_destination(business.user))}
    )


@surface_api("business", authenticated=False)
@require_POST
@sensitive_post_parameters()
@transaction.atomic
def business_enrollment_email(request):
    """가입 브라우저 + 현재 비밀번호로만 미인증 주소를 수정한다."""
    pending = pending_business(request)
    if not pending:
        return error("ENROLLMENT_EXPIRED", 403)
    business = BusinessAccount.objects.select_for_update().select_related("user").get(pk=pending.pk)
    if email_is_verified(business):
        return error("INVALID_REQUEST", 409)
    data = body(request)
    if limited(business.login_email, BusinessAuthAttempt.Kind.LOGIN):
        return error("RATE_LIMITED", 429)
    if not business.user.check_password(data.get("password") or ""):
        record_attempt(business.login_email, BusinessAuthAttempt.Kind.LOGIN, False)
        return error("INVALID_CREDENTIALS", 401)
    email = normalize_email(data.get("email"))
    if limited(email, BusinessAuthAttempt.Kind.SEND) or limited(
        business.login_email, BusinessAuthAttempt.Kind.SEND
    ):
        return error("RATE_LIMITED", 429)
    if not email_ready():
        return error("EMAIL_UNAVAILABLE", 503)
    if BusinessAccount.objects.filter(login_email__iexact=email).exclude(pk=business.pk).exists():
        return error("EMAIL_TAKEN", 409)
    # 같은 비밀번호를 새 salt로 저장해 이전 이메일로 발송한 모든 링크를 무효화한다.
    business.user.set_password(data["password"])
    business.user.save(update_fields=["password"])
    previous_email = business.login_email
    business.login_email = business.contact_email = email
    try:
        with transaction.atomic():
            business.save(update_fields=["login_email", "contact_email", "updated_at"])
    except IntegrityError:
        transaction.set_rollback(True)
        return error("EMAIL_TAKEN", 409)
    ContactPreference.objects.filter(user=business.user).update(email=email, email_verified=False)
    record_attempt(previous_email, BusinessAuthAttempt.Kind.SEND, True)
    if email != previous_email:
        record_attempt(email, BusinessAuthAttempt.Kind.SEND, True)
    send_link(
        email,
        "[포투런] 광고주 이메일 인증",
        "이메일을 확인하면 광고주 심사가 시작됩니다.",
        "/api/business/auth/verify-email/",
        business.user,
        verify_tokens,
    )
    remember_enrollment(request, business.user)
    return JsonResponse({"ok": True})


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
@sensitive_post_parameters()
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
    if (
        CreatorProfile.objects.filter(user=user).exists()
        or KakaoIdentity.objects.filter(user=user, linked=True).exists()
    ):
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
        remember_enrollment(request, user)
        return error("EMAIL_NOT_VERIFIED", 403)
    record_attempt(email, BusinessAuthAttempt.Kind.LOGIN, True)
    login(request, user)
    request.session.pop(PENDING_KEY, None)
    capture_event(
        request,
        "auth_logged_in",
        {"method": "email"},
        distinct_id=identify_current(user),
        role="business",
    )
    return JsonResponse(
        {"ok": True, "stamp_url": stamp_url("business", "set", member_destination(user))}
    )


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
@sensitive_post_parameters()
@transaction.atomic
def business_password_reset_confirm(request):
    data = body(request)
    user = user_for_uid(data.get("uid", ""))
    business = (
        BusinessAccount.objects.select_for_update().filter(user=user).first() if user else None
    )
    if user:
        user.refresh_from_db()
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
    already_verified = email_is_verified(business)
    mark_verified(user, business)
    if not already_verified:
        capture_event(
            request,
            "advertiser_email_verified",
            distinct_id=identify_current(user),
            surface="advertiser",
            role="business",
        )
    queue_application(request, business)
    return JsonResponse({"ok": True})


@surface_api("business")
@require_POST
@sensitive_post_parameters()
def business_password_change(request):
    data = body(request)
    if not request.user.check_password(data.get("current_password") or ""):
        return error("INVALID_CREDENTIALS", 401)
    validate_business_password(data.get("new_password") or "", request.user)
    request.user.set_password(data["new_password"])
    request.user.save(update_fields=["password"])
    update_session_auth_hash(request, request.user)
    return JsonResponse({"ok": True})
