"""기존 Google 콜백을 통해 기업 브라우저의 상태를 검증한다."""

import base64
import hashlib
import secrets
import uuid
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model, login
from django.db import IntegrityError, transaction
from django.http import HttpResponseRedirect
from django.utils import timezone
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables

from creators import google
from creators.models import GoogleIdentity
from creators.views import digest

from .models import BusinessAccount, BusinessOAuthAttempt, ContactPreference


def bounce(notice="", state=""):
    path = "/api/business/auth/google/finish/?state=" + state if state else "/?notice=" + notice
    response = HttpResponseRedirect(settings.ADVERTISER_SITE_URL + path)
    response["Cache-Control"] = "private, no-store"
    response["Referrer-Policy"] = "no-referrer"
    return response


@sensitive_post_parameters()
@sensitive_variables()
def begin(request):
    if not google.configured():
        return bounce("OAUTH_NOT_CONFIGURED")
    if request.POST.get("consent") != "yes":
        return bounce("CONSENT_REQUIRED")
    state, verifier, nonce, browser = [secrets.token_urlsafe(48) for _ in range(4)]
    request.session["business_oauth_browser"] = browser
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    )
    BusinessOAuthAttempt.objects.create(
        state_hash=digest(state),
        browser_hash=digest(browser),
        verifier_encrypted=google.encrypt(verifier),
        nonce=nonce,
        expires_at=timezone.now() + timedelta(minutes=10),
    )
    return HttpResponseRedirect(
        google.authorization_url(state, challenge, nonce, ["openid", "email", "profile"])
    )


@sensitive_variables()
def land_business_callback(request):
    state = request.GET.get("state", "")
    with transaction.atomic():
        attempt = (
            BusinessOAuthAttempt.objects.select_for_update()
            .filter(state_hash=digest(state), expires_at__gt=timezone.now())
            .first()
        )
        if attempt is None:
            return None
        if attempt.returned or attempt.consumed:
            return bounce("INVALID_OAUTH_STATE")
        attempt.returned = True
        attempt.cancelled = bool(request.GET.get("error")) or not request.GET.get("code")
        attempt.code_encrypted = google.encrypt(request.GET.get("code", ""))
        attempt.save()
    # 인증 코드는 서버에만 보관하고 역할 간 이동에는 임의 상태값만 전달한다.
    return bounce(state=state)


@sensitive_variables()
def finish(request):
    browser = request.session.get("business_oauth_browser", "")
    with transaction.atomic():
        attempt = (
            BusinessOAuthAttempt.objects.select_for_update()
            .filter(
                state_hash=digest(request.GET.get("state", "")),
                returned=True,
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
            return bounce("INVALID_OAUTH_STATE")
        attempt.consumed = True
        code, verifier = attempt.code_encrypted, attempt.verifier_encrypted
        attempt.code_encrypted = attempt.verifier_encrypted = ""
        attempt.save()
    if attempt.cancelled:
        return bounce("CONSENT_CANCELLED")
    try:
        _, identity = google.exchange_code(
            google.decrypt(code), google.decrypt(verifier), attempt.nonce
        )
        email = str(identity.get("email", ""))[:254]
        if not email:
            return bounce("INVALID_IDENTITY")
        with transaction.atomic():
            existing = (
                GoogleIdentity.objects.filter(subject=identity["sub"])
                .select_related("user")
                .first()
            )
            if existing:
                user = existing.user
            else:
                user = get_user_model().objects.create_user(
                    username="google_" + uuid.uuid4().hex,
                    first_name=str(identity.get("name", ""))[:150],
                )
                GoogleIdentity.objects.create(subject=identity["sub"], user=user)
            business, _ = BusinessAccount.objects.get_or_create(
                user=user, defaults={"login_email": email, "consented_at": timezone.now()}
            )
            if business.login_email != email:
                business.login_email = email
                business.save(update_fields=["login_email", "updated_at"])
            ContactPreference.objects.update_or_create(user=user, defaults={"email": email})
        if not user.is_active:
            return bounce("LOGIN_DISABLED")
        login(request, user)
        return HttpResponseRedirect(settings.ADVERTISER_SITE_URL + "/")
    except IntegrityError:
        return bounce("CONNECTION_CONFLICT")
    except google.ProviderError as exc:
        return bounce(exc.code)
