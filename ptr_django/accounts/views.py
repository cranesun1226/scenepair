"""카카오로 계정을 생성하고 역할별 세션과 이메일 알림을 관리한다."""

import hashlib
import json
import re
import secrets
import uuid
from datetime import timedelta
from functools import wraps
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from django.conf import settings
from django.contrib.auth import get_user_model, login, logout
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.http import HttpResponseRedirect, JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from config.analytics import capture_event, identify_current
from config.surfaces import host_matches_surface

from . import kakao
from .models import KakaoAttempt, KakaoIdentity
from .services import apply_kakao_unlink, withdraw_user


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def surface(request):
    if host_matches_surface(request.get_host(), settings.INFLUENCER_SITE_URL):
        return "creator"
    if host_matches_surface(request.get_host(), settings.ADVERTISER_SITE_URL):
        return "business"
    return None


def has_surface_role(user, side):
    """해당 진입점의 역할 프로필을 가진 활성 사용자인지 확인한다."""
    if not user.is_authenticated or not user.is_active:
        return False
    # The signup gate and the API decorator both ask within one request; only a
    # confirmed role is remembered, so a profile created mid-request is still seen.
    known = getattr(user, "_surface_roles", None)
    if known is None:
        known = user._surface_roles = set()
    if side in known:
        return True
    if side == "creator":
        from creators.models import CreatorProfile

        found = CreatorProfile.objects.filter(user=user).exists()
    elif side == "business":
        from matching.models import BusinessAccount

        found = BusinessAccount.objects.filter(user=user).exists()
    else:
        return False
    if found:
        known.add(side)
    return found


def authenticated_surface_user(request, side):
    """Return a valid role user and clear stale sessions before OAuth starts."""
    if not request.user.is_authenticated or not request.user.is_active:
        return None
    if has_surface_role(request.user, side):
        return request.user
    logout(request)
    return None


def bounce_path(side, path):
    base = settings.ADVERTISER_SITE_URL if side == "business" else settings.INFLUENCER_SITE_URL
    response = HttpResponseRedirect(base + path)
    response["Cache-Control"] = "private, no-store"
    response["Referrer-Policy"] = "no-referrer"
    return response


def bounce(side, notice=""):
    return bounce_path(side, "/" + ("?notice=" + notice if notice else ""))


def stamp_url(side, action, target="/"):
    """메인 스탬프 경유 주소. 역할 쿠키를 찍고·지운 뒤 콘솔로 복귀한다."""
    base = settings.ADVERTISER_SITE_URL if side == "business" else settings.INFLUENCER_SITE_URL
    role = "business" if side == "business" else "creator"
    params = urlencode({"role": role, "action": action, "next": base + target})
    return settings.PUBLIC_SITE_URL + "/stamp?" + params


def stamped(side, action, target="/"):
    response = HttpResponseRedirect(stamp_url(side, action, target))
    response["Cache-Control"] = "private, no-store"
    response["Referrer-Policy"] = "no-referrer"
    return response


def sanitize_next(value):
    """로그인 복귀 경로를 같은 진입점의 상대 경로로 제한하고 낡은 notice를 뺀다."""
    if not isinstance(value, str):
        return ""
    value = value.strip()
    if not value or len(value) > 500:
        return ""
    if "\\" in value or re.search(r"%(?:5c|0a|0d)", value, re.IGNORECASE):
        return ""
    if not re.fullmatch(r"/(?!/)[^\r\n]*", value):
        return ""
    parts = urlsplit(value)
    if parts.netloc:
        return ""
    pairs = [
        (key, item)
        for key, item in parse_qsl(parts.query, keep_blank_values=True)
        if key != "notice"
    ]
    return urlunsplit(("", "", parts.path or "/", urlencode(pairs), ""))


def csrf_failure(request, reason=""):
    """CSRF 실패를 진입점에 맞게 돌려보낸다. fetch에는 JSON, 폼에는 홈 바운스."""
    if request.path.startswith("/api/matching/video-reviews/"):
        response = JsonResponse({"error": "CSRF_EXPIRED"}, status=403)
        response["Cache-Control"] = "private, no-store"
        return response
    if request.path == "/api/beta/interest/":
        response = JsonResponse({"error": "BETA_CSRF_REQUIRED"}, status=403)
        response["Cache-Control"] = "private, no-store"
        return response
    from django.views.csrf import csrf_failure as default_failure

    from config.admin_route import is_admin_path

    side = surface(request)
    if side is None or is_admin_path(request.path):
        return default_failure(request, reason)
    if request.headers.get("X-CSRFToken") or (
        request.path.startswith("/api/entry/") and request.path != "/api/entry/kakao/start/"
    ):
        response = JsonResponse({"error": "CSRF_EXPIRED"}, status=403)
        response["Cache-Control"] = "private, no-store"
        return response
    return bounce(side, "INVALID_OAUTH_STATE")


def account_api(auth=True):
    def decorator(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if not surface(request):
                return JsonResponse({"error": "WRONG_SURFACE"}, status=404)
            if auth and not has_surface_role(request.user, surface(request)):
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
    if side == "business":
        return bounce(side, "EMAIL_LOGIN_REQUIRED")
    if not kakao.configured():
        return bounce(side, "KAKAO_NOT_CONFIGURED")
    user = authenticated_surface_user(request, side)
    state, browser = secrets.token_urlsafe(48), secrets.token_urlsafe(48)
    request.session["kakao_browser"] = browser
    request.session["kakao_next"] = sanitize_next(request.POST.get("next", ""))
    request.session.pop("kakao_legal", None)
    if request.POST.get("legal_acceptances"):
        from compliance.content import REQUIRED
        from compliance.services import validate_acceptances

        try:
            consent = validate_acceptances(json.loads(request.POST["legal_acceptances"]), REQUIRED)
        except (ValueError, ValidationError):
            return bounce(side, "LEGAL_REQUIRED")
        request.session["kakao_legal"] = {"state": digest(state), "documents": consent}
    KakaoAttempt.objects.create(
        state_hash=digest(state),
        browser_hash=digest(browser),
        surface=side,
        user=user,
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
    if side == "business":
        return bounce(side, "EMAIL_LOGIN_REQUIRED")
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
            # 로그인 상태에서 뒤로가기로 소비된 콜백에 돌아오면 에러 대신 홈으로 보낸다.
            if has_surface_role(request.user, side):
                return bounce(side)
            return bounce(side, "INVALID_OAUTH_STATE")
        if attempt.user_id and (
            not request.user.is_authenticated or request.user.pk != attempt.user_id
        ):
            if has_surface_role(request.user, side):
                return bounce(side)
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
            from compliance.content import REQUIRED
            from compliance.services import save_acceptances, validate_acceptances

            legal = request.session.get("kakao_legal", {})
            consent = None
            if not existing or legal:
                if legal.get("state") != attempt.state_hash:
                    return bounce(side, "LEGAL_REQUIRED")
                try:
                    consent = validate_acceptances(legal.get("documents"), REQUIRED)
                except ValidationError:
                    return bounce(side, "LEGAL_REQUIRED")
            if existing:
                user = existing.user
                if not user.is_active:
                    return bounce(side, "LOGIN_DISABLED")
                if BusinessAccount.objects.filter(user=user).exists():
                    return bounce(side, "ACCOUNT_SEPARATED")
                if existing.unlinked_at and attempt.created_at <= existing.unlinked_at:
                    return bounce(side, "INVALID_OAUTH_STATE")
                if not existing.linked:
                    existing.linked = True
                    existing.unlinked_at = None
                    existing.save(update_fields=["linked", "unlinked_at"])
            else:
                if settings.UNIFIED_AUTH_ENABLED:
                    return HttpResponseRedirect(settings.PUBLIC_SITE_URL + "/?notice=AUTH_RETRY")
                terms = kakao.validate_signup_terms(identity.get("signup_terms"))
                # 표시 이름은 최초 가입 때만 저장하고 이후 로그인에서 갱신하지 않는다.
                user = get_user_model().objects.create_user(
                    username="kakao_" + uuid.uuid4().hex,
                    first_name=identity["name"],
                )
                KakaoIdentity.objects.create(
                    user=user, subject_hash=identity["subject_hash"], signup_terms=terms
                )
            # 기존 회원도 이 로그인 요청에서 명시적으로 수락한 문서만 저장한다.
            if consent is not None:
                save_acceptances(user, consent, REQUIRED)
            if side == "creator":
                CreatorProfile.objects.get_or_create(user=user)
            else:
                BusinessAccount.objects.get_or_create(
                    user=user,
                    defaults={"login_email": identity["email"]},
                )
            preference, _ = ContactPreference.objects.get_or_create(user=user)
            # 저장된 연락처는 유지하고 비어 있을 때만 카카오 확인값으로 채운다.
            if identity["email"] and not preference.email:
                preference.email, preference.email_verified = identity["email"], True
            elif identity["email"] and preference.email.lower() == identity["email"].lower():
                preference.email_verified = True
            if identity["phone"] and not preference.phone:
                preference.phone, preference.phone_source = identity["phone"], "kakao"
            preference.save()
            # 카카오가 이메일을 주지 않은 로그인은 기존 광고주 연락 이메일을 유지한다.
            if identity["email"]:
                BusinessAccount.objects.filter(user=user).update(login_email=preference.email)
        login(request, user)
        request.session.pop("kakao_browser", None)
        request.session.pop("kakao_legal", None)
        target = sanitize_next(request.session.pop("kakao_next", "")) or "/"
        distinct_id = identify_current(user)
        capture_event(
            request,
            "auth_signed_up" if existing is None else "auth_logged_in",
            {"method": "kakao"},
            distinct_id=distinct_id,
        )
        from .signup import member_destination

        return stamped(side, "set", member_destination(user, target))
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

    side = surface(request)
    if side == "creator":
        from creators.models import Channel

        if not Channel.objects.filter(user=request.user, status="CONNECTED").exists():
            return JsonResponse({"error": "VERIFICATION_REQUIRED"}, status=403)
    else:
        from matching.models import BusinessAccount

        business = BusinessAccount.objects.filter(user=request.user).first()
        if not business or not business.verified:
            return JsonResponse({"error": "VERIFICATION_REQUIRED"}, status=403)
    preference, _ = ContactPreference.objects.select_for_update().get_or_create(user=request.user)
    enabled = body(request).get("enabled") is True
    if enabled:
        if not (preference.email and preference.email_verified):
            if side == "business":
                raise ValidationError("확인된 로그인 이메일이 없어 이메일 알림을 켤 수 없습니다.")
            raise ValidationError(
                "카카오 계정에 확인된 이메일이 없어 이메일 알림을 켤 수 없습니다."
            )
        if not email_ready():
            raise ValidationError("이메일 발송을 준비 중입니다. 잠시 후 다시 시도해 주세요.")
    preference.email_enabled = enabled
    preference.save(update_fields=["email_enabled"])
    return JsonResponse({"email_enabled": preference.email_enabled})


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
        apply_kakao_unlink(identity.pk)
    response = JsonResponse({"ok": True})
    response["Cache-Control"] = "no-store"
    return response


@account_api()
@require_POST
def withdraw(request):
    """회원 탈퇴를 즉시 확정한다. 재가입은 새 계정으로 시작한다."""
    data = body(request)
    if data.get("confirm") is not True:
        raise ValidationError("탈퇴 확인에 동의해 주세요.")
    withdraw_user(request.user.pk, str(data.get("reason", "")))
    capture_event(request, "auth_withdrawn")
    logout(request)
    return JsonResponse({"ok": True, "unstamp_url": stamp_url(surface(request), "remove")})


@account_api()
@require_POST
def removed_feature(request):
    return JsonResponse({"error": "FEATURE_REMOVED"}, status=410)
