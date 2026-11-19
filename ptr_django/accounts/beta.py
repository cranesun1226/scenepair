"""Public beta boundaries and opt-in release notifications; no authentication or mail send."""

import json
import re
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import DatabaseError, transaction
from django.http import HttpResponseRedirect, JsonResponse
from django.middleware.csrf import get_token
from django.utils import timezone
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from config.surfaces import host_matches_surface, is_scenepair_host

CONSENT_VERSION = "2026-10-23"
PUBLIC_DISCOVERY = re.compile(
    r"^/api/matching/(?:summary/|home/(?:topics/|rankings/)?|videos/|"
    r"advertisers/(?:[0-9a-f-]{36}/(?:logo/)?)?|discover/|companies/|company-directory/)$"
)
PUBLIC_REVIEW = re.compile(
    r"^/api/matching/video-reviews/(?:[0-9a-f-]{36}/(?:(?:files/[A-Za-z0-9-]+|exports/[a-z-]+)/)?)?$"
)


def public_review(request):
    return request.method in {"GET", "POST"} and bool(PUBLIC_REVIEW.fullmatch(request.path))


PRESERVED = {
    "/api/health/",
    "/api/auth/logout/",
    "/api/business/auth/logout/",
    "/api/account/withdraw/",
    "/api/account/support-cases/",
    "/api/auth/kakao/unlink/",
    "/api/webhooks/kakao/unlink/",
    "/api/payments/toss/webhook/",
}


def public_read(request):
    return request.method in {"GET", "HEAD"} and bool(PUBLIC_DISCOVERY.fullmatch(request.path))


def legal_read(request):
    return request.method in {"GET", "HEAD"} and (
        request.path == "/api/legal/" or request.path.startswith("/api/legal/documents/")
    )


class PublicBetaMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if settings.SCENEPAIR_SITE_URL and is_scenepair_host(request):
            if (
                request.path == "/api/health/"
                or settings.PUBLIC_BETA_ENABLED
                and (
                    public_read(request)
                    or public_review(request)
                    or request.path == "/api/beta/interest/"
                    or legal_read(request)
                )
            ):
                return self.get_response(request)
            return JsonResponse({"error": "NOT_FOUND"}, status=404)
        if not settings.PUBLIC_BETA_ENABLED or not request.path.startswith("/api/"):
            return self.get_response(request)
        from .signup import PAYMENT_RECOVERY

        if (
            public_read(request)
            or public_review(request)
            or request.path == "/api/beta/interest/"
            or request.path in PRESERVED
            or PAYMENT_RECOVERY.fullmatch(request.path)
            or legal_read(request)
        ):
            return self.get_response(request)
        if request.method == "GET" and request.path.endswith("/callback/"):
            response = HttpResponseRedirect(settings.INFLUENCER_SITE_URL + "/console?tab=channel")
        else:
            response = JsonResponse({"error": "BETA_FEATURE_UNAVAILABLE"}, status=403)
        response["Cache-Control"] = "private, no-store"
        response["Referrer-Policy"] = "no-referrer"
        return response


@require_http_methods(["GET", "POST"])
@sensitive_post_parameters("email")
def interest(request):
    if not settings.PUBLIC_BETA_ENABLED:
        return JsonResponse({"error": "NOT_FOUND"}, status=404)
    if not (
        host_matches_surface(request.get_host(), settings.INFLUENCER_SITE_URL)
        or is_scenepair_host(request)
    ):
        return JsonResponse({"error": "WRONG_SURFACE"}, status=404)
    response = _interest(request)
    response["Cache-Control"] = "private, no-store"
    response["Referrer-Policy"] = "no-referrer"
    return response


def _interest(request):
    if request.method == "GET":
        return JsonResponse({"csrf_token": get_token(request), "consent_version": CONSENT_VERSION})
    from .entry import EntryError, request_limit
    from .models import BetaSubscription

    try:
        request_limit(request, "beta-interest", limit=10)
        if len(request.body) > 4096:
            raise ValueError
        data = json.loads(request.body or b"{}")
        if not isinstance(data, dict):
            raise ValueError
        email = data.get("email")
        if not isinstance(email, str) or len(email) > 254:
            raise ValueError
        email = email.strip().lower()
        validate_email(email)
        now = timezone.now()
        with transaction.atomic():
            BetaSubscription.objects.filter(email=email, expires_at__lte=now).delete()
            BetaSubscription.objects.get_or_create(
                email=email,
                defaults={
                    "consent_version": CONSENT_VERSION,
                    "expires_at": now + timedelta(days=365),
                },
            )
        # Identical responses for new/duplicate registrations; never reveal membership.
        return JsonResponse({"ok": True})
    except EntryError:
        response = JsonResponse({"error": "BETA_RATE_LIMITED"}, status=429)
        response["Retry-After"] = "3600"
        return response
    except (ValueError, TypeError, ValidationError, UnicodeDecodeError):
        return JsonResponse({"error": "BETA_INVALID_EMAIL"}, status=400)
    except DatabaseError:
        return JsonResponse({"error": "BETA_UNAVAILABLE"}, status=503)
