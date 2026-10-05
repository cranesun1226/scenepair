from django.db.models import Q
from django.utils import timezone

from .content import DOCUMENTS
from .models import ReleaseApproval, SharingGrant
from .services import approval_valid, business_verified


def private_channels(user, scope):
    from matching.models import BusinessAccount

    business = (
        BusinessAccount.objects.filter(user=user).first()
        if user and user.is_authenticated
        else None
    )
    if (
        not business
        or not business_verified(business)
        or not approval_valid(ReleaseApproval.Kind.YOUTUBE)
    ):
        return SharingGrant.objects.none().values("channel_id")
    return allowed_grants(business, scope).values("channel_id")


def allowed_grants(business, scope=None):
    doc = DOCUMENTS["privacy"]
    grants = SharingGrant.objects.filter(
        Q(recipient=business) | Q(all_verified_businesses=True),
        revoked_at__isnull=True,
        expires_at__gt=timezone.now(),
        channel__status="CONNECTED",
        channel__grant__active=True,
        channel__grant__scopes__contains=["https://www.googleapis.com/auth/yt-analytics.readonly"],
        document_version=doc["version"],
        content_hash=doc["hash"],
    )
    return grants.filter(scopes__contains=[scope]) if scope else grants


def allowed_scope_map(user, channel_ids):
    """목록 한 페이지의 권한을 한 번에 읽는다. 요청 밖으로 캐시하지 않는다."""
    from matching.models import BusinessAccount

    if not channel_ids or not user or not user.is_authenticated:
        return {}
    business = BusinessAccount.objects.filter(user=user).first()
    if (
        not business
        or not business_verified(business)
        or not approval_valid(ReleaseApproval.Kind.YOUTUBE)
    ):
        return {}
    result = {}
    for channel_id, scopes in (
        allowed_grants(business)
        .filter(channel_id__in=channel_ids)
        .values_list("channel_id", "scopes")
    ):
        result.setdefault(channel_id, set()).update(scopes)
    return result


def sharing_allowed(channel, user, scope):
    if user and channel.user_id == user.pk:
        return True
    from matching.models import BusinessAccount

    business = (
        BusinessAccount.objects.filter(user=user).first()
        if user and user.is_authenticated
        else None
    )
    if (
        not business
        or not business_verified(business)
        or not approval_valid(ReleaseApproval.Kind.YOUTUBE)
    ):
        return False
    return allowed_grants(business, scope).filter(channel=channel).exists()
