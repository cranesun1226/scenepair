"""카카오로 계정을 생성하고 역할별 세션과 이메일 알림을 관리한다."""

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
from django.db import IntegrityError, transaction
from django.http import HttpResponseRedirect, JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from . import kakao
from .models import KakaoAttempt, KakaoIdentity, KakaoToken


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
                terms = kakao.validate_signup_terms(identity.get("signup_terms"))
                user = get_user_model().objects.create_user(
                    username="kakao_" + uuid.uuid4().hex,
                    first_name=identity["name"],
                )
                KakaoIdentity.objects.create(
                    user=user, subject_hash=identity["subject_hash"], signup_terms=terms
                )
            if side == "creator":
                CreatorProfile.objects.get_or_create(user=user)
            else:
                BusinessAccount.objects.get_or_create(
                    user=user,
                    defaults={"login_email": identity["email"]},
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
            tokens = identity.get("talk_tokens")
            if tokens is not None:
                if "talk_message" in tokens["scope"]:
                    KakaoToken.objects.update_or_create(
                        user=user,
                        defaults={
                            "access_encrypted": kakao.encrypt(tokens["access_token"]),
                            "refresh_encrypted": kakao.encrypt(tokens["refresh_token"])
                            if tokens.get("refresh_token")
                            else "",
                            "expires_at": timezone.now()
                            + timedelta(seconds=int(tokens.get("expires_in") or 0)),
                        },
                    )
                    preference.talk_enabled = True
                    preference.save(update_fields=["talk_enabled"])
                else:
                    KakaoToken.objects.filter(user=user).delete()
                    preference.talk_enabled = False
                    preference.save(update_fields=["talk_enabled"])
        login(request, user)
        request.session.pop("kakao_browser", None)
        return bounce(side)
    except IntegrityError:
        return bounce(side, "CONNECTION_CONFLICT")
    except kakao.ProviderError as exc:
        return bounce(side, exc.code)


def body(request):
    data = json.loads(request.body or b"{}")
    if not isinstance(data, dict):
        raise ValueError
    return data


@account_api()
@require_POST
@transaction.atomic
def email_notifications(request):
    """카카오가 제공한 검증 이메일로 진행 안내를 받을지 선택한다."""
    from matching.models import ContactPreference
    from matching.services import email_ready

    preference, _ = ContactPreference.objects.select_for_update().get_or_create(
        user=request.user
    )
    enabled = body(request).get("enabled") is True
    if enabled:
        if not (preference.email and preference.email_verified):
            raise ValidationError(
                "카카오 계정에 확인된 이메일이 없어 이메일 알림을 켤 수 없습니다."
            )
        if not email_ready():
            raise ValidationError("이메일 발송을 준비 중입니다. 잠시 후 다시 시도해 주세요.")
    preference.email_enabled = enabled
    preference.save(update_fields=["email_enabled"])
    return JsonResponse({"email_enabled": preference.email_enabled})


@account_api()
@require_POST
@transaction.atomic
def talk_notifications(request):
    """카카오톡 '나에게 보내기'로 진행 안내를 받을지 선택한다."""
    from matching.models import ContactPreference

    preference, _ = ContactPreference.objects.select_for_update().get_or_create(
        user=request.user
    )
    enabled = body(request).get("enabled") is True
    if enabled:
        if not kakao.talk_configured():
            raise ValidationError("카카오톡 알림을 준비 중입니다. 잠시 후 다시 시도해 주세요.")
        if not KakaoToken.objects.filter(user=request.user).exists():
            raise ValidationError(
                "카카오 로그인에서 카카오톡 알림 동의가 필요합니다. 다시 로그인해 주세요."
            )
    preference.talk_enabled = enabled
    preference.save(update_fields=["talk_enabled"])
    return JsonResponse({"talk_enabled": preference.talk_enabled})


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
        ContactPreference.objects.filter(user=identity.user).update(
            email="",
            phone="",
            phone_source="",
            email_verified=False,
            email_enabled=False,
            talk_enabled=False,
        )
        KakaoToken.objects.filter(user=identity.user).delete()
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
