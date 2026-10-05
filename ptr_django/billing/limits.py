import hashlib
import hmac
import ipaddress
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .errors import BillingError
from .models import SearchLimit


def observed_ip(request):
    current = request.META.get("REMOTE_ADDR", "")
    networks = [ipaddress.ip_network(value) for value in settings.DISCOVERY_TRUSTED_PROXY_CIDRS]
    try:
        for candidate in reversed(request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")):
            if not any(ipaddress.ip_address(current) in network for network in networks):
                break
            current = str(ipaddress.ip_address(candidate.strip()))
    except ValueError:
        pass
    return current


def check_search_limit(request, query=None):
    if not settings.ADVERTISER_MONETIZATION_ENABLED:
        return
    now = timezone.now()
    # 값은 저장하지 않는다. 동일 구조의 정밀 필터 반복은 값이 달라도 별도로 제한한다.
    precise = sorted(
        k
        for k in (query if query is not None else request.GET)
        if k.startswith(("cpv_", "target_cpv_", "target_share_"))
    )
    limits = [
        ("account", request.user.pk, settings.DISCOVERY_ACCOUNT_RATE),
        ("ip", observed_ip(request), settings.DISCOVERY_IP_RATE),
    ]
    if precise:
        limits.append(
            (
                "precise",
                str(request.user.pk) + ":" + ",".join(precise),
                settings.DISCOVERY_REPEAT_RATE,
            )
        )
    for scope, identity, maximum in limits:
        key = hmac.new(
            settings.SECRET_KEY.encode(), f"discovery:{scope}:{identity}".encode(), hashlib.sha256
        ).hexdigest()
        with transaction.atomic():
            row, _ = SearchLimit.objects.get_or_create(key=key, defaults={"window": now})
            row = SearchLimit.objects.select_for_update().get(pk=row.pk)
            if row.window <= now - timedelta(minutes=1):
                row.window, row.count = now, 0
            if row.count >= maximum:
                raise BillingError(
                    "SEARCH_RATE_LIMIT", "조회가 많습니다. 잠시 후 다시 시도해 주세요.", 429
                )
            row.count += 1
            row.save(update_fields=["window", "count"])
