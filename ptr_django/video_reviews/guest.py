"""Browser-only review ownership; independent of login sessions and public discovery."""

import uuid
from datetime import timedelta

from django.conf import settings

from accounts.admin_security import client_ip
from accounts.entry import EntryError, throttle

from .errors import ReviewError

COOKIE = "porturun_review"
SALT = "video-review-guest-v1"
TTL = 7 * 86400


def enabled(side):
    return settings.PUBLIC_BETA_ENABLED and side == "creator"


def identify(request):
    value = request.get_signed_cookie(COOKIE, default="", salt=SALT, max_age=TTL)
    try:
        return uuid.UUID(value)
    except (ValueError, TypeError, AttributeError):
        return None


def limit(request):
    # DB row locks serialize submissions, including concurrent requests from one browser.
    # An IP and service-wide budget also bounds cookie-reset abuse of the paid provider.
    try:
        for key, maximum in (
            ("guest-review:global", settings.VIDEO_REVIEW_GUEST_SERVICE_DAY),
            ("guest-review:ip:" + client_ip(request), 5),
            ("guest-review:browser:" + str(request.review_guest), 3),
        ):
            throttle(key, maximum, window=timedelta(days=1))
    except EntryError:
        raise ReviewError("GUEST_REVIEW_LIMIT") from None
