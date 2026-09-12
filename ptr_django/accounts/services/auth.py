import hashlib
import hmac
import re
import secrets
import uuid
from datetime import timedelta
from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth import get_user_model, login
from django.db import connection, transaction
from django.utils import timezone

from accounts.models import (
    AccountProfile,
    IdentityDeletionLock,
    OAuthAttempt,
    OAuthBrowser,
    ReauthProof,
    SocialIdentity,
)
from accounts.services.consents import has_current_consents

OAUTH_TTL = timedelta(minutes=10)


class AuthFlowError(Exception):
    def __init__(self, code, path="/login?reason=invalid"):
        super().__init__(code)
        self.code = code
        self.path = path


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def session_digest(request):
    if not request.session.session_key:
        request.session.create()
    return digest(request.session.session_key)


def identity_hmac(subject):
    key = settings.KAKAO_IDENTITY_HMAC_KEY.encode()
    message = f"kakao:{settings.KAKAO_APP_ID}:{subject}".encode()
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def validate_return_to(value):
    if value is None:
        return "/advertiser"
    if value in {
        "/advertiser", "/advertiser/products/new", "/account",
        "/advertiser/seed", "/advertiser/seed/new",
        "/advertiser/seed/enrollments", "/advertiser/billing",
    }:
        return value
    seed_path = re.fullmatch(
        r"/advertiser/seed/(?:(?P<order>orders)/)?(?P<id>[0-9a-fA-F-]{36})"
        r"(?:/(?P<step>checkout|pay|payment-return|payment-fail))?", value,
    )
    if seed_path:
        step = seed_path.group("step")
        allowed_steps = {None, "pay", "payment-return", "payment-fail"} if seed_path.group("order") else {None, "checkout"}
        try:
            uuid.UUID(seed_path.group("id"))
            if step in allowed_steps:
                return value
        except ValueError:
            pass
    prefix = "/advertiser/products/"
    if value.startswith(prefix) and "?" not in value and "#" not in value:
        try:
            uuid.UUID(value.removeprefix(prefix))
            return value
        except ValueError:
            pass
    raise AuthFlowError("INVALID_RETURN_TO")


def begin_oauth(request, intent, return_to=None):
    now = timezone.now()
    if intent in {OAuthAttempt.Intent.WITHDRAW, OAuthAttempt.Intent.RECONNECT}:
        if not request.user.is_authenticated:
            raise AuthFlowError("AUTH_REQUIRED")
        bound_user = request.user
    else:
        bound_user = request.user if request.user.is_authenticated else None

    raw_browser = request.COOKIES.get("ptr_oauth_browser") or secrets.token_urlsafe(32)
    browser_hash = digest(raw_browser)
    browser, _ = OAuthBrowser.objects.get_or_create(
        browser_hash=browser_hash,
        defaults={"generation": uuid.uuid4(), "expires_at": now + OAUTH_TTL},
    )
    if browser.expires_at <= now:
        browser.accepted_user = None
        browser.generation = uuid.uuid4()
    browser.expires_at = now + OAUTH_TTL
    browser.save(update_fields=["accepted_user", "generation", "expires_at"])
    if browser.attempts.filter(consumed_at__isnull=True, expires_at__gt=now).count() >= 5:
        raise AuthFlowError("TOO_MANY_OAUTH_ATTEMPTS")

    raw_state = secrets.token_urlsafe(32)
    OAuthAttempt.objects.create(
        state_hash=digest(raw_state),
        browser=browser,
        browser_generation=browser.generation,
        intent=intent,
        bound_user=bound_user,
        bound_session_hash=session_digest(request) if bound_user else "",
        return_to=validate_return_to(return_to),
        expires_at=now + OAUTH_TTL,
    )
    parameters = {
        "response_type": "code",
        "client_id": settings.KAKAO_REST_API_KEY,
        "redirect_uri": f"{settings.PUBLIC_SITE_URL}/api/auth/kakao/callback/",
        "state": raw_state,
    }
    if intent in {OAuthAttempt.Intent.SWITCH, OAuthAttempt.Intent.WITHDRAW}:
        parameters["prompt"] = "login"
    return f"https://kauth.kakao.com/oauth/authorize?{urlencode(parameters)}", raw_browser


def consume_attempt(raw_state, raw_browser):
    if not raw_state or not raw_browser:
        raise AuthFlowError("OAUTH_CONTEXT_MISSING", "/login?reason=oauth_expired")
    now = timezone.now()
    with transaction.atomic():
        attempt = (
            OAuthAttempt.objects.select_for_update()
            .select_related("browser")
            .filter(state_hash=digest(raw_state))
            .first()
        )
        if (
            not attempt
            or attempt.consumed_at
            or attempt.expires_at <= now
            or attempt.browser_id != digest(raw_browser)
            or attempt.browser_generation != attempt.browser.generation
        ):
            raise AuthFlowError("OAUTH_CONTEXT_INVALID", "/login?reason=oauth_expired")
        attempt.consumed_at = now
        attempt.save(update_fields=["consumed_at"])
        return attempt


def _identity_lock(subject):
    if connection.vendor != "postgresql":
        return
    lock_bytes = hashlib.sha256(
        f"kakao:{settings.KAKAO_APP_ID}:{subject}".encode()
    ).digest()[:8]
    lock_id = int.from_bytes(lock_bytes, byteorder="big", signed=True)
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [lock_id])


def _get_or_create_user(subject):
    _identity_lock(subject)
    if IdentityDeletionLock.objects.filter(
        identity_hmac=identity_hmac(subject), expires_at__gt=timezone.now()
    ).exists():
        raise AuthFlowError(
            "IDENTITY_DELETION_IN_PROGRESS",
            "/account/restricted?reason=deletion_in_progress",
        )
    identity = (
        SocialIdentity.objects.select_related("user__account_profile")
        .filter(
            provider=SocialIdentity.Provider.KAKAO,
            provider_app_id=settings.KAKAO_APP_ID,
            provider_subject=subject,
        )
        .first()
    )
    if identity:
        return identity.user, identity
    user = get_user_model()(username=f"adv_{uuid.uuid4().hex}")
    user.set_unusable_password()
    user.save()
    AccountProfile.objects.create(user=user)
    identity = SocialIdentity.objects.create(
        user=user,
        provider=SocialIdentity.Provider.KAKAO,
        provider_app_id=settings.KAKAO_APP_ID,
        provider_subject=subject,
    )
    return user, identity


def _destination(profile, user, return_to):
    if profile.status == AccountProfile.Status.PENDING_SIGNUP:
        return "/signup"
    if profile.status == AccountProfile.Status.ACTIVE:
        return return_to if has_current_consents(user) else "/consents"
    if profile.status == AccountProfile.Status.REAUTH_REQUIRED:
        return "/account/reconnect"
    return "/account/restricted"


def complete_oauth(request, attempt, subject):
    with transaction.atomic():
        browser = OAuthBrowser.objects.select_for_update().get(pk=attempt.browser_id)
        if browser.generation != attempt.browser_generation:
            raise AuthFlowError("OAUTH_CONTEXT_INVALID")
        user, identity = _get_or_create_user(subject)
        profile = AccountProfile.objects.select_for_update().get(user=user)
        if attempt.bound_user_id and attempt.bound_user_id != user.id:
            raise AuthFlowError("ACCOUNT_MISMATCH", "/account/withdraw?reason=account_mismatch")
        if (
            not attempt.bound_user_id
            and request.user.is_authenticated
            and request.user.id != user.id
        ):
            raise AuthFlowError("ACCOUNT_SWITCH_REQUIRED", "/login?reason=account_switch_required")
        if browser.accepted_user_id and browser.accepted_user_id != user.id:
            raise AuthFlowError("ACCOUNT_SWITCH_REQUIRED", "/login?reason=account_switch_required")
        browser.accepted_user = user
        browser.save(update_fields=["accepted_user"])
        profile.last_authenticated_at = timezone.now()
        profile.save(update_fields=["last_authenticated_at", "updated_at"])
        attempt.result_user = user

        purpose = None
        if attempt.intent == OAuthAttempt.Intent.WITHDRAW:
            purpose = ReauthProof.Purpose.WITHDRAW
        elif attempt.intent == OAuthAttempt.Intent.RECONNECT or (
            attempt.intent == OAuthAttempt.Intent.LOGIN
            and profile.status == AccountProfile.Status.REAUTH_REQUIRED
        ):
            purpose = ReauthProof.Purpose.RECONNECT

        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        request.session.cycle_key()
        request.session["auth_version"] = profile.auth_version
        request.session["authenticated_at"] = timezone.now().isoformat()
        request.session["last_seen_at"] = timezone.now().isoformat()
        request.session["next_path"] = attempt.return_to
        request.session.set_expiry(600 if profile.status != AccountProfile.Status.ACTIVE else 2_592_000)

        if purpose:
            raw_proof = secrets.token_urlsafe(32)
            ReauthProof.objects.create(
                token_hash=digest(raw_proof),
                user=user,
                session_hash=session_digest(request),
                purpose=purpose,
                authenticated_at=timezone.now(),
                oauth_started_at=attempt.created_at,
                auth_version=profile.auth_version,
                expires_at=timezone.now() + timedelta(minutes=5),
            )
            request.session[f"reauth_{purpose}"] = raw_proof
        if purpose == ReauthProof.Purpose.WITHDRAW:
            path = "/account/withdraw"
        elif purpose == ReauthProof.Purpose.RECONNECT:
            path = "/account/reconnect"
        else:
            path = _destination(profile, user, attempt.return_to)
        attempt.result_path = path
        attempt.save(update_fields=["result_user", "result_path"])
        if identity.unlinked_at and purpose == ReauthProof.Purpose.RECONNECT:
            request.session["reconnect_identity"] = str(identity.id)
        return path
