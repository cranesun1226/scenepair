from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.utils import timezone

from .errors import BillingError
from .models import ChannelAccess, Wallet


def enabled():
    return settings.ADVERTISER_MONETIZATION_ENABLED


def access_map(business, channel_ids):
    if not enabled():
        return {}
    return dict(
        ChannelAccess.objects.filter(
            wallet__business=business, channel_id__in=channel_ids
        ).values_list("channel_id", "expires_at")
    )


def access_data(channel_id, accesses, now=None):
    if not enabled():
        return {"state": "FREE", "expires_at": None}
    expiry = accesses.get(channel_id)
    now = now or timezone.now()
    return {
        "state": "ACTIVE" if expiry and expiry > now else "EXPIRED" if expiry else "LOCKED",
        "expires_at": expiry,
    }


def has_access(business, channel_id):
    return (
        not enabled()
        or ChannelAccess.objects.filter(
            wallet__business=business, channel_id=channel_id, expires_at__gt=timezone.now()
        ).exists()
    )


def require_access(business, channel_id):
    if not has_access(business, channel_id):
        raise BillingError(
            "CHANNEL_LOCKED", "채널을 1크레딧으로 해제한 뒤 새 대화를 시작해 주세요.", 403
        )


def require_writes():
    if not enabled() or not settings.PAYMENTS_WRITE_ENABLED:
        raise BillingError("BILLING_UNAVAILABLE", "현재 충전·채널 해제를 준비 중입니다.", 503)
    from compliance.services import require_live_readiness

    require_live_readiness()


def wallet_for(business):
    return Wallet.objects.get_or_create(business=business)[0]


def locked_wallet_for(business):
    # 탈퇴도 사용자 행을 먼저 잠근다. 인증 시점의 객체가 오래됐더라도
    # 탈퇴 확인과 신규 결제·사용 사이에 금융 기록을 만들지 못하게 한다.
    owner = get_user_model().objects.select_for_update().get(pk=business.user_id)
    if not owner.is_active:
        raise ValidationError("활성 광고주 계정이 필요합니다.")
    return Wallet.objects.select_for_update().get(pk=wallet_for(business).pk)


def mask_metrics(item, access):
    item["access"] = access
    if access["state"] in {"LOCKED", "EXPIRED"}:
        for key in (
            "cpv",
            "target_cpv",
            "avg_views",
            "target_share",
            "reports",
            "audience",
            "type_audience",
            "videos",
        ):
            if key in item:
                item[key] = {} if key == "reports" else [] if key == "videos" else None
        for price in item.get("prices", []):
            for key in ("cpv", "target_cpv", "avg_views", "target_share"):
                if key in price:
                    price[key] = None
    return item
