"""로그인 권한 없이 가입을 이어갈 수 있는 동일 브라우저의 임시 상태."""

from datetime import timedelta

from django.utils import timezone
from django.utils.crypto import constant_time_compare

from config.analytics import capture_event, identify_current

from .models import BusinessAccount, ContactPreference, OperatorAlert
from .services import log
from .slack import queue_business_alert

PENDING_KEY = "business_enrollment"


def remember_enrollment(request, user):
    request.session[PENDING_KEY] = {
        "user_id": user.pk,
        "expires": (timezone.now() + timedelta(hours=24)).timestamp(),
        "auth_hash": user.get_session_auth_hash(),
    }
    request.session.cycle_key()


def pending_business(request):
    pending = request.session.get(PENDING_KEY)
    if not isinstance(pending, dict) or pending.get("expires", 0) <= timezone.now().timestamp():
        return None
    business = (
        BusinessAccount.objects.select_related("user")
        .filter(user_id=pending.get("user_id"), user__is_active=True)
        .first()
    )
    if not business or not constant_time_compare(
        pending.get("auth_hash", ""), business.user.get_session_auth_hash()
    ):
        return None
    return business


def email_is_verified(business):
    return ContactPreference.objects.filter(
        user=business.user, email__iexact=business.login_email, email_verified=True
    ).exists()


def queue_application(request, business):
    """이메일 확인된 완성 신청만 심사 대기로 전환한다. 호출자는 행을 잠근다."""
    if business.status != BusinessAccount.Status.UNVERIFIED or not all(
        [
            business.name,
            business.website,
            business.representative,
            business.contact_phone,
            business.contact_email,
        ]
    ):
        return
    business.status = BusinessAccount.Status.WAITLIST
    business.waitlist_requested_at = timezone.now()
    business.save(update_fields=["status", "waitlist_requested_at", "updated_at"])
    log(business.user, "광고주 확인 신청 접수", business=business)
    capture_event(
        request,
        "advertiser_waitlist_submitted",
        distinct_id=identify_current(business.user),
        surface="advertiser",
        role="business",
    )
    queue_business_alert(
        business,
        OperatorAlert.Kind.BUSINESS_WAITLIST,
        business.waitlist_requested_at,
    )
