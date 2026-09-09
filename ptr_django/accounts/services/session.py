from datetime import timedelta

from django.contrib.auth import logout
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from accounts.models import AccountProfile


def authenticated_profile(request):
    if not request.user.is_authenticated:
        return None
    try:
        profile = request.user.account_profile
    except AccountProfile.DoesNotExist:
        return None
    if request.session.get("auth_version") != profile.auth_version:
        logout(request)
        return None
    authenticated_at = parse_datetime(request.session.get("authenticated_at", ""))
    last_seen_at = parse_datetime(request.session.get("last_seen_at", ""))
    now = timezone.now()
    if not authenticated_at or not last_seen_at:
        logout(request)
        return None
    absolute_expiry = authenticated_at + timedelta(days=30)
    idle_expiry = last_seen_at + timedelta(days=7)
    if now >= min(absolute_expiry, idle_expiry):
        logout(request)
        return None
    if now - last_seen_at >= timedelta(minutes=5):
        request.session["last_seen_at"] = now.isoformat()
    request.session.set_expiry(int((min(now + timedelta(days=7), absolute_expiry) - now).total_seconds()))
    return profile


def next_path_for(profile, has_consents):
    if profile.status == AccountProfile.Status.PENDING_SIGNUP:
        return "/signup"
    if profile.status == AccountProfile.Status.ACTIVE:
        return "/advertiser" if has_consents else "/consents"
    if profile.status == AccountProfile.Status.REAUTH_REQUIRED:
        return "/account/reconnect"
    return "/account/restricted"
