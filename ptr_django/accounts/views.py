"""카카오로 계정을 생성하고 역할별 세션과 연락처를 관리한다."""

import hashlib
import json
import secrets
import uuid
from datetime import timedelta
from functools import wraps
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth import get_user_model, login, logout
from django.contrib.sessions.models import Session
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.http import HttpResponseRedirect, JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from . import kakao
from .models import ContactEmailChallenge, KakaoAttempt, KakaoIdentity


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def surface(request):
    host = request.get_host().lower()
    if host == urlsplit(settings.INFLUENCER_SITE_URL).netloc.lower():
        return "creator"
    if host == urlsplit(settings.ADVERTISER_SITE_URL).netloc.lower():
        return "business"
    return None


def bounce(side, notice=""):
    base = settings.ADVERTISER_SITE_URL if side == "business" else settings.INFLUENCER_SITE_URL
    response = HttpResponseRedirect(base + "/" + ("?notice=" + notice if notice else ""))
    response["Cache-Control"] = "private, no-store"
    response["Referrer-Policy"] = "no-referrer"
    return response


def account_api(auth=True):
    def decorator(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if not surface(request):
                return JsonResponse({"error": "WRONG_SURFACE"}, status=404)
            if auth and (not request.user.is_authenticated or not request.user.is_active):
                return JsonResponse({"error": "LOGIN_REQUIRED"}, status=401)
            try:
                response = view(request, *args, **kwargs)
            except ValidationError as exc:
                response = JsonResponse(
                    {"error": "VALIDATION_ERROR", "detail": " ".join(exc.messages)}, status=400
                )
            except (ValueError, TypeError, json.JSONDecodeError):
                response = JsonResponse({"error": "INVALID_REQUEST"}, status=400)
            except Exception:
                response = JsonResponse({"error": "INTERNAL_ERROR"}, status=503)
            response["Cache-Control"] = "private, no-store"
            return response

        return wrapped

    return decorator


@account_api(auth=False)
@require_POST
@sensitive_post_parameters()
def start(request):
    side = surface(request)
    if not kakao.configured():
        return bounce(side, "KAKAO_NOT_CONFIGURED")
    if request.POST.get("consent") != "yes":
        return bounce(side, "CONSENT_REQUIRED")
    state, browser = secrets.token_urlsafe(48), secrets.token_urlsafe(48)
    request.session["kakao_browser"] = browser
    KakaoAttempt.objects.create(
        state_hash=digest(state),
        browser_hash=digest(browser),
        surface=side,
        user=request.user if request.user.is_authenticated else None,
        expires_at=timezone.now() + timedelta(minutes=10),
    )
    return HttpResponseRedirect(kakao.authorization_url(state, side))


@account_api(auth=False)
@require_GET
@sensitive_variables()
def callback(request):
    from creators.models import CreatorProfile
    from matching.models import BusinessAccount, ContactPreference

    side = surface(request)
    browser = request.session.get("kakao_browser", "")
    with transaction.atomic():
        attempt = (
            KakaoAttempt.objects.select_for_update()
            .filter(
                state_hash=digest(request.GET.get("state", "")),
                surface=side,
                consumed=False,
                expires_at__gt=timezone.now(),
            )
            .first()
        )
        if (
            not attempt
            or not browser
            or not secrets.compare_digest(attempt.browser_hash, digest(browser))
        ):
            return bounce(side, "INVALID_OAUTH_STATE")
        if attempt.user_id and (
            not request.user.is_authenticated or request.user.pk != attempt.user_id
        ):
            return bounce(side, "INVALID_OAUTH_STATE")
        attempt.consumed = True
        attempt.save(update_fields=["consumed"])
    if request.GET.get("error"):
        return bounce(side, "KAKAO_CANCELLED")
    if not request.GET.get("code"):
        return bounce(side, "INVALID_OAUTH_RESPONSE")
    try:
        identity = kakao.exchange_code(request.GET["code"], side)
        with transaction.atomic():
            existing = (
                KakaoIdentity.objects.select_for_update()
                .select_related("user")
                .filter(subject_hash=identity["subject_hash"])
                .first()
            )
            if attempt.user_id and (not existing or existing.user_id != attempt.user_id):
                return bounce(side, "KAKAO_ACCOUNT_MISMATCH")
            if existing:
                user = existing.user
                if not user.is_active:
                    return bounce(side, "LOGIN_DISABLED")
                if existing.unlinked_at and attempt.created_at <= existing.unlinked_at:
                    return bounce(side, "INVALID_OAUTH_STATE")
                if not existing.linked:
                    existing.linked = True
                    existing.save(update_fields=["linked"])
            else:
                user = get_user_model().objects.create_user(
                    username="kakao_" + uuid.uuid4().hex,
                    first_name=identity["name"],
                )
                KakaoIdentity.objects.create(user=user, subject_hash=identity["subject_hash"])
            if side == "creator":
                CreatorProfile.objects.get_or_create(
                    user=user, defaults={"consented_at": timezone.now()}
                )
            else:
                BusinessAccount.objects.get_or_create(
                    user=user,
                    defaults={"consented_at": timezone.now(), "login_email": identity["email"]},
                )
            preference, _ = ContactPreference.objects.get_or_create(user=user)
            if identity["email"] and not preference.email:
                preference.email, preference.email_verified = identity["email"], True
            elif identity["email"] and preference.email.lower() == identity["email"].lower():
                preference.email_verified = True
            if identity["phone"] and not preference.phone:
                preference.phone, preference.phone_source = identity["phone"], "kakao"
            preference.save()
            BusinessAccount.objects.filter(user=user).update(login_email=preference.email)
        login(request, user)
        request.session.pop("kakao_browser", None)
        return bounce(side)
    except IntegrityError:
        return bounce(side, "CONNECTION_CONFLICT")
    except kakao.ProviderError as exc:
        return bounce(side, exc.code)


def contact_data(user):
    from matching.models import ContactPreference
    from matching.services import email_ready

    preference, _ = ContactPreference.objects.get_or_create(user=user)
    return {
        "email": preference.email,
        "email_verified": preference.email_verified,
        "email_enabled": preference.email_enabled,
        "email_available": email_ready(),
        "phone": preference.phone,
        "phone_source": preference.phone_source,
    }


def body(request):
    data = json.loads(request.body or b"{}")
    if not isinstance(data, dict):
        raise ValueError
    return data


@account_api()
@require_GET
def contact(request):
    return JsonResponse(contact_data(request.user))


@account_api()
@require_POST
@sensitive_post_parameters()
@transaction.atomic
def save_contact(request):
    from matching.models import BusinessAccount, ContactPreference, MatchOffer

    data = body(request)
    preference, _ = ContactPreference.objects.get_or_create(user=request.user)
    preference = ContactPreference.objects.select_for_update().get(pk=preference.pk)
    email = str(data.get("email", "")).strip().lower()
    phone = kakao.normalize_phone(data.get("phone", ""))
    if email:
        validate_email(email)
        if len(email) > 254:
            raise ValidationError("이메일 주소를 확인해 주세요.")
    changed = (email, phone) != (preference.email, preference.phone)
    if changed and (email or phone) and data.get("consent") is not True:
        raise ValidationError("연락처를 저장하려면 서비스 진행 연락을 위한 이용에 동의해 주세요.")
    if email != preference.email:
        preference.email_verified = False
        preference.email_enabled = False
        ContactEmailChallenge.objects.filter(user=request.user).delete()
        MatchOffer.objects.filter(channel__user=request.user).update(creator_contact_consent=False)
        MatchOffer.objects.filter(campaign__business__user=request.user).update(
            business_contact_consent=False
        )
    if phone != preference.phone:
        preference.phone_source = "manual" if phone else ""
    preference.email, preference.phone = email, phone
    if data.get("email_enabled") is True and not preference.email_verified:
        raise ValidationError("이메일 수신 확인을 완료한 뒤 알림을 켜 주세요.")
    preference.email_enabled = data.get("email_enabled") is True
    if changed:
        preference.consented_at = timezone.now() if email or phone else None
    preference.save()
    BusinessAccount.objects.filter(user=request.user).update(login_email=email)
    return JsonResponse(contact_data(request.user))


@account_api()
@require_POST
@sensitive_variables()
@transaction.atomic
def request_email(request):
    from matching.models import ContactPreference
    from matching.services import email_ready

    preference = ContactPreference.objects.select_for_update().get(user=request.user)
    if not preference.email:
        raise ValidationError("연락 이메일을 먼저 저장해 주세요.")
    if not email_ready():
        raise ValidationError("이메일 발송을 준비 중입니다. 서비스 내 알림을 확인해 주세요.")
    if ContactEmailChallenge.objects.filter(
        user=request.user, created_at__gt=timezone.now() - timedelta(minutes=2)
    ).exists():
        raise ValidationError("인증 메일은 2분 간격으로 요청할 수 있습니다.")
    token = secrets.token_urlsafe(48)
    ContactEmailChallenge.objects.filter(user=request.user).delete()
    ContactEmailChallenge.objects.create(
        user=request.user,
        email=preference.email,
        token_hash=digest(token),
        expires_at=timezone.now() + timedelta(minutes=30),
    )
    base = (
        settings.ADVERTISER_SITE_URL
        if surface(request) == "business"
        else settings.INFLUENCER_SITE_URL
    )
    try:
        sent = send_mail(
            "[포투런] 연락 이메일을 확인해 주세요",
            "요청한 계정으로 로그인한 브라우저에서 아래 링크를 열어 주세요. 30분간 유효합니다.\n"
            + base
            + "/?verify_contact=1#"
            + token,
            settings.DEFAULT_FROM_EMAIL,
            [preference.email],
        )
        if sent != 1:
            raise ValueError
    except Exception:
        raise ValidationError(
            "인증 메일을 보내지 못했습니다. 잠시 후 다시 요청해 주세요."
        ) from None
    return JsonResponse({"sent": True})


@account_api()
@require_POST
@sensitive_variables()
@transaction.atomic
def confirm_email(request):
    from matching.models import ContactPreference

    preference = ContactPreference.objects.select_for_update().get(user=request.user)
    challenge = (
        ContactEmailChallenge.objects.select_for_update()
        .filter(
            user=request.user,
            email=preference.email,
            token_hash=digest(str(body(request).get("token", ""))),
            expires_at__gt=timezone.now(),
        )
        .first()
    )
    if not challenge:
        raise ValidationError(
            "인증 링크가 만료되었거나 요청한 계정이 다릅니다. 다시 요청해 주세요."
        )
    preference.email_verified = True
    preference.save(update_fields=["email_verified"])
    challenge.delete()
    return JsonResponse({"ok": True})


def invalidate_sessions(user_id):
    for session in Session.objects.all().iterator():
        if str(session.get_decoded().get("_auth_user_id", "")) == str(user_id):
            session.delete()


def webhook_api(view):
    @wraps(view)
    def wrapped(request):
        try:
            response = view(request)
        except Exception:
            response = JsonResponse({"error": "INTERNAL_ERROR"}, status=503)
        response["Cache-Control"] = "no-store"
        return response

    return wrapped


@csrf_exempt
@webhook_api
@require_http_methods(["GET", "POST"])
@sensitive_variables()
@transaction.atomic
def unlink(request):
    from creators.models import Channel, PendingConnection
    from creators.services import remove_channel
    from matching.models import ContactPreference

    expected = "KakaoAK " + settings.KAKAO_ADMIN_KEY
    if not settings.KAKAO_ADMIN_KEY or not secrets.compare_digest(
        request.headers.get("Authorization", ""), expected
    ):
        return JsonResponse({"error": "WEBHOOK_UNAUTHORIZED"}, status=401)
    data = request.GET if request.method == "GET" else request.POST
    if not kakao.configured() or data.get("app_id") != settings.KAKAO_APP_ID:
        return JsonResponse({"error": "INVALID_REQUEST"}, status=400)
    subject = data.get("user_id", "")
    if not subject.isdigit() or int(subject) <= 0:
        return JsonResponse({"error": "INVALID_REQUEST"}, status=400)
    identity = (
        KakaoIdentity.objects.select_for_update()
        .filter(subject_hash=kakao.subject_hash(int(subject)))
        .first()
    )
    if identity:
        identity.linked = False
        identity.unlinked_at = timezone.now()
        identity.save(update_fields=["linked", "unlinked_at"])
        invalidate_sessions(identity.user_id)
        for channel in Channel.objects.filter(user=identity.user):
            remove_channel(channel.pk, identity.user)
        PendingConnection.objects.filter(user=identity.user).delete()
        ContactEmailChallenge.objects.filter(user=identity.user).delete()
        ContactPreference.objects.filter(user=identity.user).update(
            email="",
            phone="",
            phone_source="",
            email_verified=False,
            email_enabled=False,
        )
        from matching.models import BusinessAccount

        BusinessAccount.objects.filter(user=identity.user).update(login_email="")
    response = JsonResponse({"ok": True})
    response["Cache-Control"] = "no-store"
    return response


@account_api()
@require_POST
def signout(request):
    logout(request)
    return JsonResponse({"ok": True})
