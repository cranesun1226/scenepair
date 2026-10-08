"""홈에서 인증한 뒤 역할별 host-only 세션으로 일회성 인계한다."""

import json
import re
import secrets
import uuid
from datetime import timedelta
from functools import wraps
from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth import get_user_model, login, logout
from django.contrib.auth.hashers import make_password
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.http import HttpResponseRedirect, JsonResponse
from django.middleware.csrf import get_token
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_GET, require_POST

from config.surfaces import entry_role, host_matches_surface, influencer_main_enabled
from creators.models import CreatorProfile
from matching.business_auth import mark_verified, normalize_email, validate_business_password
from matching.business_enrollment import email_is_verified, queue_application
from matching.models import BusinessAccount, ContactPreference
from matching.services import email_ready

from . import kakao, sms
from .models import (
    ConsoleTicket,
    EmailIdentity,
    EntryAttempt,
    EntryLimit,
    KakaoAttempt,
    KakaoIdentity,
    VerifiedPhone,
)
from .product_routes import product_return_target
from .signup import member_destination
from .views import body, digest, has_surface_role, stamped, surface

PENDING = "entry_attempt"
TTL = timedelta(minutes=15)
CODE_TTL = timedelta(minutes=5)


class EntryError(Exception):
    def __init__(self, detail, status=400):
        self.detail, self.status = detail, status


def protected(main=True):
    def decorate(view):
        @wraps(view)
        @sensitive_post_parameters()
        def wrapped(request, *args, **kwargs):
            if not settings.UNIFIED_AUTH_ENABLED:
                return JsonResponse({"error": "NOT_FOUND"}, status=404)
            if main and not (
                host_matches_surface(request.get_host(), settings.PUBLIC_SITE_URL)
                or entry_role(request) == "business"
            ):
                return JsonResponse({"error": "WRONG_SURFACE"}, status=404)
            try:
                role = entry_role(request)
                email_views = {
                    "email_start",
                    "email_continue",
                    "create_password",
                    "email_resend",
                    "email_verify",
                    "password_reset",
                    "reset_confirm",
                }
                if (role == "creator" and view.__name__ in email_views) or (
                    role == "business" and view.__name__ in {"kakao_start", "kakao_callback"}
                ):
                    raise EntryError("이 서비스에서 사용할 수 없는 로그인 방식입니다.", 403)
                response = view(request, *args, **kwargs)
            except EntryError as exc:
                response = JsonResponse(
                    {"error": "ENTRY_ERROR", "detail": exc.detail}, status=exc.status
                )
            except ValidationError as exc:
                response = JsonResponse(
                    {"error": "VALIDATION_ERROR", "detail": " ".join(exc.messages)}, status=400
                )
            except (ValueError, TypeError, json.JSONDecodeError):
                response = JsonResponse({"error": "INVALID_REQUEST"}, status=400)
            response["Cache-Control"] = "private, no-store"
            response["Referrer-Policy"] = "no-referrer"
            return response

        return wrapped

    return decorate


def fingerprint(value):
    return salted_hmac("entry-verification", value, algorithm="sha256").hexdigest()


def throttle(key, limit, window=timedelta(hours=1)):
    # 독립된 짧은 트랜잭션으로 실패·외부 발송 오류에도 예산을 소비한다.
    with transaction.atomic():
        row, _ = EntryLimit.objects.select_for_update().get_or_create(key=fingerprint(key))
        now = timezone.now()
        if row.window_at + window <= now:
            row.window_at, row.count = now, 0
        if row.count >= limit:
            raise EntryError("요청이 많습니다. 잠시 후 다시 시도해 주세요.", 429)
        row.count += 1
        row.save()


def request_limit(request, operation, limit=30):
    from .admin_security import client_ip

    # 운영의 비공개 앱 포트에서는 Caddy가 덮어쓴 주소만 사용한다.
    throttle(operation + ":ip:" + client_ip(request), limit)


def user_roles(user):
    return [role for role in ("creator", "business") if has_surface_role(user, role)]


def has_entry_identity(user):
    if user.has_usable_password() and (
        EmailIdentity.objects.filter(user=user).exists()
        or BusinessAccount.objects.filter(user=user).exclude(login_email="").exists()
    ):
        return True
    return KakaoIdentity.objects.filter(user=user, linked=True).exists()


def console_base(role):
    return settings.ADVERTISER_SITE_URL if role == "business" else settings.INFLUENCER_SITE_URL


def destinations(user, request):
    return [
        {"role": role, "url": console_base(role) + "/api/auth/entry/start/"}
        for role in user_roles(user)
        if not entry_role(request) or role == entry_role(request)
    ]


def require_entry_role(request, user):
    role = entry_role(request)
    if role and not has_surface_role(user, role):
        service = "광고주" if role == "creator" else "인플루언서"
        raise EntryError(f"이 계정은 {service} 서비스에서 로그인해 주세요.", 403)


def entry_base(request):
    return (
        settings.ADVERTISER_SITE_URL
        if entry_role(request) == "business"
        else settings.PUBLIC_SITE_URL
    )


def entry_kakao_surface(request):
    return "entry-business" if entry_role(request) == "business" else "main"


def resolve_email(email):
    identity = EmailIdentity.objects.select_related("user").filter(email=email).first()
    if identity:
        return identity.user, True
    business = (
        BusinessAccount.objects.select_related("user").filter(login_email__iexact=email).first()
    )
    return (business.user, email_is_verified(business)) if business else (None, False)


def attempt_for(request, lock=False):
    key = request.session.get(PENDING)
    if not key:
        raise EntryError("인증 시간이 지났습니다. 처음부터 다시 시작해 주세요.")
    query = EntryAttempt.objects.select_for_update() if lock else EntryAttempt.objects
    attempt = query.filter(pk=key, consumed=False, expires_at__gt=timezone.now()).first()
    if not attempt:
        raise EntryError("인증 시간이 지났습니다. 처음부터 다시 시작해 주세요.")
    return attempt


def remember(request, attempt):
    old = request.session.get(PENDING)
    if old:
        EntryAttempt.objects.filter(pk=old).delete()
    request.session.cycle_key()
    request.session[PENDING] = str(attempt.pk)


def attempt_state(attempt):
    if attempt.purpose == "login":
        step = "password"
    elif not attempt.email_verified and not attempt.kakao_subject:
        step = "email_code"
    elif attempt.purpose == "reset":
        step = "new_password"
    elif not attempt.kakao_subject and not attempt.password_hash:
        step = "create_password"
    elif not attempt.role:
        step = "role"
    else:
        step = "signup"
    now = timezone.now()

    def seconds(sent, duration):
        return max(0, int((sent + duration - now).total_seconds())) if sent else 0

    return {
        "step": step,
        "email": attempt.email,
        "phone": attempt.phone,
        "role": attempt.role,
        "phone_verified": bool(attempt.phone_verified_at),
        "phone_sent": bool(attempt.phone_code),
        "email_retry_after": seconds(attempt.email_sent_at, timedelta(seconds=60)),
        "phone_retry_after": seconds(attempt.phone_sent_at, timedelta(seconds=60)),
        "email_expires_in": seconds(attempt.email_sent_at, CODE_TTL),
        "phone_expires_in": seconds(attempt.phone_sent_at, CODE_TTL),
        "purpose": attempt.purpose,
    }


def authenticated(request, user):
    if not user.is_active or not user_roles(user):
        raise EntryError("이 계정으로 로그인할 수 없습니다.", 403)
    require_entry_role(request, user)
    login(request, user)
    pending = request.session.pop(PENDING, None)
    if pending:
        EntryAttempt.objects.filter(pk=pending).delete()
    return JsonResponse(
        {
            "step": "authenticated",
            "destinations": destinations(user, request),
            "csrf_token": get_token(request),
        }
    )


@protected()
@require_GET
def me(request):
    pending = None
    try:
        pending = attempt_state(attempt_for(request))
    except EntryError:
        pass
    return JsonResponse(
        {
            "csrf_token": get_token(request),
            "kakao_configured": entry_role(request) != "business" and kakao.configured(),
            "sms_configured": sms.configured(),
            "pending": pending,
            "destinations": destinations(request.user, request)
            if request.user.is_authenticated
            else [],
        }
    )


@sensitive_variables()
def send_email_code(attempt):
    code = f"{secrets.randbelow(1000000):06d}"
    attempt.email_code = fingerprint(str(attempt.pk) + ":email:" + code)
    attempt.email_sent_at = timezone.now()
    attempt.email_tries = 0
    attempt.save()
    try:
        send_mail(
            "[포투런] 이메일 인증번호",
            f"인증번호는 {code}입니다. 5분 안에 입력해 주세요.\n본인이 요청하지 않았다면 무시해 주세요.",
            settings.DEFAULT_FROM_EMAIL,
            [attempt.email],
        )
    except Exception:
        raise EntryError(
            "인증 메일을 보내지 못했습니다. 잠시 후 다시 시도해 주세요.", 503
        ) from None


@protected()
@require_POST
def email_start(request):
    email = normalize_email(body(request).get("email"))
    request_limit(request, "email-start", 60)
    throttle("email-start:" + email, 10, timedelta(minutes=10))
    user, _ = resolve_email(email)
    if user and user.has_usable_password():
        attempt = EntryAttempt.objects.create(
            email=email, purpose="login", expires_at=timezone.now() + TTL
        )
        remember(request, attempt)
        return JsonResponse(attempt_state(attempt))
    if not email_ready():
        raise EntryError("이메일 인증을 준비 중입니다. 잠시 후 다시 시도해 주세요.", 503)
    throttle("email-send:" + email, 5)
    attempt = EntryAttempt.objects.create(
        email=email,
        role=entry_role(request) or "",
        user=user if user and user.is_active else None,
        auth_hash=user.get_session_auth_hash() if user else "",
        purpose="reset" if user else "signup",
        expires_at=timezone.now() + TTL,
    )
    remember(request, attempt)
    if not user or user.is_active:
        send_email_code(attempt)
    return JsonResponse(attempt_state(attempt))


@protected()
@require_POST
@sensitive_variables()
def create_password(request):
    password = body(request).get("password")
    if not isinstance(password, str) or len(password) > 128:
        raise EntryError("비밀번호를 확인해 주세요.")
    validate_business_password(password, get_user_model()())
    with transaction.atomic():
        attempt = attempt_for(request, lock=True)
        if (
            attempt.purpose != "signup"
            or not attempt.email_verified
            or attempt.kakao_subject
            or attempt.user_id
        ):
            raise EntryError("이메일 인증을 먼저 완료해 주세요.")
        attempt.password_hash = make_password(password)
        attempt.save(update_fields=["password_hash"])
    return JsonResponse(attempt_state(attempt))


@protected()
@require_POST
def select_role(request):
    role = body(request).get("role")
    if role not in ("creator", "business"):
        raise EntryError("이용할 역할을 선택해 주세요.")
    if entry_role(request) and role != entry_role(request):
        raise EntryError("가입할 서비스에서 다시 시작해 주세요.")
    with transaction.atomic():
        attempt = attempt_for(request, lock=True)
        if (
            attempt.purpose != "signup"
            or attempt.user_id
            or not (attempt.kakao_subject or (attempt.email_verified and attempt.password_hash))
        ):
            raise EntryError("계정 인증을 먼저 완료해 주세요.")
        attempt.role = role
        attempt.save(update_fields=["role"])
    return JsonResponse(attempt_state(attempt))


@protected()
@require_POST
@sensitive_variables()
def email_continue(request):
    data = body(request)
    email = normalize_email(data.get("email"))
    password = data.get("password")
    if not isinstance(password, str) or not 1 <= len(password) <= 128:
        raise EntryError("이메일과 비밀번호를 확인해 주세요.")
    request_limit(request, "login", 100)
    throttle("login:" + email, 15, timedelta(minutes=10))
    user, verified = resolve_email(email)
    if user:
        if not user.is_active or not user.check_password(password):
            raise EntryError("이메일과 비밀번호를 확인해 주세요.", 401)
        require_entry_role(request, user)
        if verified:
            return authenticated(request, user)
    else:
        raise EntryError("이메일부터 다시 입력해 주세요.", 401)
    if not email_ready():
        raise EntryError("이메일 인증을 준비 중입니다. 잠시 후 다시 시도해 주세요.", 503)
    throttle("email-send:" + email, 5)
    attempt = EntryAttempt.objects.create(
        email=email,
        password_hash=make_password(password),
        user=user,
        auth_hash=user.get_session_auth_hash() if user else "",
        expires_at=timezone.now() + TTL,
    )
    remember(request, attempt)
    send_email_code(attempt)
    return JsonResponse(attempt_state(attempt))


@protected()
@require_POST
@sensitive_variables()
def password_reset(request):
    data = body(request)
    email = normalize_email(data.get("email"))
    request_limit(request, "reset")
    throttle("email-send:" + email, 5)
    if not email_ready():
        raise EntryError("이메일 인증을 준비 중입니다.", 503)
    user, _ = resolve_email(email)
    # 등록 여부에 관계없이 같은 단계와 응답. 알 수 없는 주소로는 발송하지 않는다.
    attempt = EntryAttempt.objects.create(
        email=email,
        role=entry_role(request) or "",
        user=user if user and user.is_active else None,
        auth_hash=user.get_session_auth_hash() if user else "",
        purpose="reset",
        expires_at=timezone.now() + TTL,
    )
    remember(request, attempt)
    if user and user.is_active:
        send_email_code(attempt)
    return JsonResponse(attempt_state(attempt))


@protected()
@require_POST
def email_resend(request):
    request_limit(request, "email-resend")
    with transaction.atomic():
        attempt = attempt_for(request, lock=True)
        if attempt.email_verified or attempt.kakao_subject:
            raise EntryError("이미 이메일 확인을 마쳤습니다.")
        if attempt.email_sent_at and attempt.email_sent_at + timedelta(seconds=60) > timezone.now():
            raise EntryError("1분 후에 인증번호를 다시 요청해 주세요.", 429)
        throttle("email-send:" + attempt.email, 5)
        if attempt.purpose != "reset" or attempt.user_id:
            send_email_code(attempt)
    return JsonResponse(attempt_state(attempt))


def verify_code(attempt, kind, code):
    sent = getattr(attempt, kind + "_sent_at")
    tries = getattr(attempt, kind + "_tries")
    expected = getattr(attempt, kind + "_code")
    if not expected or not sent or sent + CODE_TTL <= timezone.now() or tries >= 5:
        return False
    setattr(attempt, kind + "_tries", tries + 1)
    attempt.save(update_fields=[kind + "_tries"])
    return (
        isinstance(code, str)
        and bool(re.fullmatch(r"\d{6}", code))
        and constant_time_compare(expected, fingerprint(str(attempt.pk) + ":" + kind + ":" + code))
    )


@protected()
@require_POST
@sensitive_variables()
def email_verify(request):
    data = body(request)
    with transaction.atomic():
        attempt = attempt_for(request, lock=True)
        valid = not attempt.email_verified and verify_code(attempt, "email", data.get("code"))
        if valid:
            attempt.email_verified = True
            attempt.email_code = ""
            attempt.save()
    if not valid:
        raise EntryError("인증번호가 올바르지 않거나 만료됐습니다. 다시 확인해 주세요.")
    if attempt.user_id:
        user = attempt.user
        if not user.is_active or not constant_time_compare(
            attempt.auth_hash, user.get_session_auth_hash()
        ):
            raise EntryError("계정 정보가 변경됐습니다. 처음부터 다시 시작해 주세요.")
        if attempt.purpose == "reset":
            return JsonResponse({"step": "new_password"})
        require_entry_role(request, user)
        business = BusinessAccount.objects.filter(user=user).first()
        if business:
            with transaction.atomic():
                business = BusinessAccount.objects.select_for_update().get(pk=business.pk)
                if business.login_email.lower() != attempt.email:
                    raise EntryError("이메일이 변경됐습니다. 다시 시작해 주세요.")
                mark_verified(user, business)
                queue_application(request, business)
        attempt.delete()
        return authenticated(request, user)
    return JsonResponse(attempt_state(attempt))


@protected()
@require_POST
@sensitive_variables()
def reset_confirm(request):
    data = body(request)
    with transaction.atomic():
        attempt = attempt_for(request, lock=True)
        if attempt.purpose != "reset" or not attempt.email_verified or not attempt.user_id:
            raise EntryError("이메일 인증을 먼저 완료해 주세요.")
        user = get_user_model().objects.select_for_update().get(pk=attempt.user_id)
        require_entry_role(request, user)
        if not user.is_active or not constant_time_compare(
            attempt.auth_hash, user.get_session_auth_hash()
        ):
            raise EntryError("계정 정보가 변경됐습니다. 다시 시작해 주세요.")
        current_user, _ = resolve_email(attempt.email)
        if not current_user or current_user.pk != user.pk:
            raise EntryError("이메일이 변경됐습니다. 다시 시작해 주세요.")
        password = data.get("password")
        if not isinstance(password, str) or len(password) > 128:
            raise EntryError("비밀번호를 확인해 주세요.")
        validate_business_password(password, user)
        user.set_password(password)
        user.save(update_fields=["password"])
        business = BusinessAccount.objects.filter(user=user).first()
        if business and business.login_email.lower() == attempt.email:
            mark_verified(user, business)
        attempt.delete()
    return authenticated(request, user)


@protected()
@require_POST
@sensitive_variables()
def phone_send(request):
    data = body(request)
    phone = kakao.normalize_phone(data.get("phone"))
    if not re.fullmatch(r"\+8210\d{8}", phone):
        raise EntryError("국내 휴대폰 번호(010)를 입력해 주세요.")
    if not sms.configured():
        raise EntryError("휴대폰 인증을 준비 중입니다. 잠시 후 다시 시도해 주세요.", 503)
    request_limit(request, "sms", 10)
    with transaction.atomic():
        attempt = attempt_for(request, lock=True)
        if (
            attempt.purpose != "signup"
            or not attempt.role
            or not (attempt.kakao_subject or (attempt.email_verified and attempt.password_hash))
        ):
            raise EntryError("계정 인증을 먼저 완료해 주세요.")
        if attempt.phone_sent_at and attempt.phone_sent_at + timedelta(seconds=60) > timezone.now():
            raise EntryError("1분 후에 인증번호를 다시 요청해 주세요.", 429)
        throttle("sms:" + phone, 5)
        throttle(
            "sms:daily:" + timezone.now().strftime("%Y-%m-%d"),
            settings.SMS_DAILY_LIMIT,
            timedelta(days=1),
        )
        code = f"{secrets.randbelow(1000000):06d}"
        attempt.phone = phone
        attempt.phone_code = fingerprint(str(attempt.pk) + ":phone:" + code)
        attempt.phone_sent_at = timezone.now()
        attempt.phone_verified_at = None
        attempt.phone_tries = 0
        attempt.save()
        # 타임아웃은 재발송하지 않는다. 다음 명시적인 요청만 새 인증번호를 발급한다.
        sent = sms.send_code(phone, code)
        if not sent:
            attempt.phone_code = ""
            attempt.save(update_fields=["phone_code"])
    if not sent:
        raise EntryError("문자를 보내지 못했습니다. 1분 후 다시 요청해 주세요.", 503)
    return JsonResponse(attempt_state(attempt))


@protected()
@require_POST
def phone_verify(request):
    data = body(request)
    with transaction.atomic():
        attempt = attempt_for(request, lock=True)
        valid = not attempt.phone_verified_at and verify_code(attempt, "phone", data.get("code"))
        if valid:
            attempt.phone_verified_at = timezone.now()
            attempt.phone_code = ""
            attempt.save()
    if not valid:
        raise EntryError("인증번호가 올바르지 않거나 만료됐습니다. 다시 확인해 주세요.")
    return JsonResponse(attempt_state(attempt))


@protected()
@require_POST
@sensitive_variables()
def complete(request):
    from compliance.content import REQUIRED
    from compliance.services import save_acceptances, validate_acceptances

    data = body(request)
    legal = validate_acceptances(data.get("legal_acceptances"), REQUIRED)
    try:
        with transaction.atomic():
            attempt = attempt_for(request, lock=True)
            role = attempt.role
            if (
                attempt.phone_verified_at
                and data.get("phone")
                and kakao.normalize_phone(data["phone"]) != attempt.phone
            ):
                raise EntryError("변경한 휴대폰 번호를 다시 인증해 주세요.")
            if (
                role not in ("creator", "business")
                or (entry_role(request) and role != entry_role(request))
                or (entry_role(request) == "creator" and not attempt.kakao_subject)
                or (entry_role(request) == "business" and attempt.kakao_subject)
                or attempt.purpose != "signup"
                or attempt.user_id
                or not (attempt.kakao_subject or (attempt.email_verified and attempt.password_hash))
            ):
                raise EntryError("계정 인증을 먼저 완료해 주세요.")
            # 이메일 연락처가 같다는 이유로 다른 인증 수단의 계정을 자동 연결하지 않는다.
            if not attempt.kakao_subject and resolve_email(attempt.email)[0]:
                raise EntryError("이미 가입된 이메일입니다. 처음부터 다시 로그인해 주세요.", 409)
            # 이전 가입 화면에서 완료한 SMS 확인만 보존한다. 미확인 번호는 저장하지 않는다.
            phone = attempt.phone if attempt.phone_verified_at else ""
            user = get_user_model().objects.create(
                username="member_" + uuid.uuid4().hex,
                first_name=attempt.name,
                password=attempt.password_hash or make_password(None),
            )
            if attempt.kakao_subject:
                KakaoIdentity.objects.create(
                    user=user, subject_hash=attempt.kakao_subject, signup_terms=attempt.signup_terms
                )
            else:
                EmailIdentity.objects.create(user=user, email=attempt.email)
            if role == "creator":
                CreatorProfile.objects.create(user=user)
            else:
                # 기존 광고주 이메일 로그인과의 호환성은 이메일 가입일 때만 유지한다.
                BusinessAccount.objects.create(
                    user=user,
                    login_email=attempt.email if not attempt.kakao_subject else "",
                    contact_email=attempt.email,
                    contact_phone=phone,
                )
            ContactPreference.objects.create(
                user=user,
                email=attempt.email,
                email_verified=attempt.email_verified,
                phone=phone,
                phone_source="sms" if phone else "",
            )
            if phone:
                VerifiedPhone.objects.create(
                    user=user, phone=phone, verified_at=attempt.phone_verified_at
                )
            save_acceptances(user, legal, REQUIRED)
            attempt.delete()
    except IntegrityError:
        raise EntryError("이미 가입된 계정입니다. 처음부터 다시 로그인해 주세요.", 409) from None
    return authenticated(request, user)


@protected()
@require_POST
def restart(request):
    key = request.session.pop(PENDING, None)
    if key:
        EntryAttempt.objects.filter(pk=key).delete()
    logout(request)
    return JsonResponse({"ok": True, "csrf_token": get_token(request)})


@protected()
@require_POST
def kakao_start(request):
    if not kakao.configured():
        raise EntryError("카카오 로그인을 준비 중입니다.", 503)
    request_limit(request, "kakao", 60)
    state, browser = secrets.token_urlsafe(48), secrets.token_urlsafe(48)
    request.session["entry_kakao_browser"] = browser
    if "next" in request.POST:
        request.session["entry_kakao_next"] = product_return_target("creator", request.POST["next"])
    else:
        request.session.pop("entry_kakao_next", None)
    request.session.cycle_key()
    KakaoAttempt.objects.create(
        state_hash=digest(state),
        browser_hash=digest(browser),
        surface=entry_kakao_surface(request),
        expires_at=timezone.now() + timedelta(minutes=10),
    )
    return HttpResponseRedirect(kakao.authorization_url(state, entry_kakao_surface(request)))


@protected()
@require_GET
@sensitive_variables()
def kakao_callback(request):
    target = request.session.pop("entry_kakao_next", None)

    def failed(code="AUTH_RETRY"):
        path = (
            "/login?" + urlencode({"next": target, "notice": code})
            if target
            else "/?notice=" + code
        )
        return HttpResponseRedirect(entry_base(request) + path)

    with transaction.atomic():
        attempt = (
            KakaoAttempt.objects.select_for_update()
            .filter(
                state_hash=digest(request.GET.get("state", "")),
                surface=entry_kakao_surface(request),
                consumed=False,
                expires_at__gt=timezone.now(),
            )
            .first()
        )
        browser = request.session.pop("entry_kakao_browser", "")
        if (
            not attempt
            or not browser
            or not constant_time_compare(attempt.browser_hash, digest(browser))
        ):
            return failed()
        attempt.consumed = True
        attempt.save(update_fields=["consumed"])
    if request.GET.get("error"):
        return failed(
            "KAKAO_CANCELLED" if request.GET["error"] == "access_denied" else "KAKAO_UNAVAILABLE"
        )
    if not request.GET.get("code"):
        return failed("INVALID_OAUTH_RESPONSE")
    try:
        identity = kakao.exchange_code(request.GET["code"], entry_kakao_surface(request))
        with transaction.atomic():
            existing = (
                KakaoIdentity.objects.select_for_update()
                .select_related("user")
                .filter(subject_hash=identity["subject_hash"])
                .first()
            )
            if existing:
                if not existing.user.is_active or (
                    existing.unlinked_at and attempt.created_at <= existing.unlinked_at
                ):
                    return failed("ACCOUNT_UNAVAILABLE")
                require_entry_role(request, existing.user)
                existing.linked, existing.unlinked_at = True, None
                existing.save(update_fields=["linked", "unlinked_at"])
                authenticated(request, existing.user)
            else:
                pending = EntryAttempt.objects.create(
                    role=entry_role(request) or "",
                    kakao_subject=identity["subject_hash"],
                    name=identity["name"],
                    email=identity["email"],
                    email_verified=bool(identity["email"]),
                    signup_terms=kakao.validate_signup_terms(identity["signup_terms"]),
                    expires_at=timezone.now() + TTL,
                )
                remember(request, pending)
    except kakao.ProviderError as error:
        allowed = {
            "KAKAO_UNAVAILABLE",
            "KAKAO_TERMS_REQUIRED",
            "KAKAO_SIGNUP_NOT_CONFIGURED",
            "INVALID_KAKAO_IDENTITY",
        }
        return failed(error.code if error.code in allowed else "KAKAO_UNAVAILABLE")
    except EntryError as error:
        return failed("ENTRY_ROLE_MISMATCH" if error.status == 403 else "AUTH_RETRY")
    except IntegrityError:
        return failed()
    path = "/login?" + urlencode({"next": target}) if target else "/?auth=continue"
    return HttpResponseRedirect(entry_base(request) + path)


@protected(main=False)
@require_GET
def bridge_start(request):
    role = surface(request)
    if role not in ("creator", "business"):
        raise EntryError("올바른 콘솔에서 다시 시작해 주세요.", 404)
    state = secrets.token_urlsafe(48)
    request.session["entry_bridge"] = {
        "state": state,
        "next": product_return_target(role, request.GET["next"]) if "next" in request.GET else "/",
        "expires": (timezone.now() + timedelta(minutes=2)).timestamp(),
    }
    return HttpResponseRedirect(
        (console_base(role) if influencer_main_enabled() else settings.PUBLIC_SITE_URL)
        + "/api/entry/bridge/?"
        + urlencode({"role": role, "state": state})
    )


@protected()
@require_GET
def bridge_issue(request):
    role, state = request.GET.get("role"), request.GET.get("state", "")
    if role not in ("creator", "business") or not re.fullmatch(r"[A-Za-z0-9_-]{64}", state):
        raise EntryError("다시 로그인해 주세요.")
    if entry_role(request) and role != entry_role(request):
        raise EntryError("로그인할 서비스를 확인해 주세요.", 403)
    if not has_surface_role(request.user, role) or not has_entry_identity(request.user):
        return HttpResponseRedirect(entry_base(request) + "/")
    token = secrets.token_urlsafe(48)
    ConsoleTicket.objects.create(
        token_hash=digest(token),
        state_hash=digest(state),
        user=request.user,
        auth_hash=request.user.get_session_auth_hash(),
        role=role,
        expires_at=timezone.now() + timedelta(minutes=2),
    )
    # 로그인 허브 세션을 남겨 콘솔 로그아웃을 우회하지 않는다.
    logout(request)
    return HttpResponseRedirect(
        console_base(role) + "/api/auth/entry/finish/?" + urlencode({"token": token})
    )


@protected(main=False)
@require_GET
def bridge_finish(request):
    role = surface(request)
    pending = request.session.get("entry_bridge", {})
    if (
        role not in ("creator", "business")
        or pending.get("expires", 0) <= timezone.now().timestamp()
    ):
        raise EntryError("로그인 시간이 지났습니다. 홈에서 다시 시작해 주세요.")
    with transaction.atomic():
        ticket = (
            ConsoleTicket.objects.select_for_update()
            .select_related("user")
            .filter(
                token_hash=digest(request.GET.get("token", "")),
                role=role,
                consumed=False,
                expires_at__gt=timezone.now(),
            )
            .first()
        )
        if (
            not ticket
            or not constant_time_compare(ticket.state_hash, digest(pending.get("state", "")))
            or not has_surface_role(ticket.user, role)
            or not has_entry_identity(ticket.user)
            or not constant_time_compare(ticket.auth_hash, ticket.user.get_session_auth_hash())
        ):
            raise EntryError("로그인 정보를 확인할 수 없습니다. 홈에서 다시 시작해 주세요.")
        ticket.consumed = True
        ticket.save(update_fields=["consumed"])
        request.session.pop("entry_bridge", None)
        login(request, ticket.user)
    return stamped(role, "set", member_destination(ticket.user, pending.get("next", "/")))
