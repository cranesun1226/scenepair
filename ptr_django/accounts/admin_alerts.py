"""보안 경보는 요청 밖에서 발송하며 인증 값·계정명·IP·관리자 URL을 포함하지 않는다."""

from datetime import timedelta

import requests
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import AdminAuditEvent, AdminAuthLimit


def alerts_ready():
    return bool(
        settings.ADMIN_SECURITY_ALERTS_ENABLED
        and settings.SLACK_BOT_TOKEN
        and settings.SLACK_SECURITY_CHANNEL_ID
    )


def dispatch_security_alerts():
    now = timezone.now()
    AdminAuthLimit.objects.filter(window_at__lt=now - timedelta(days=1)).delete()
    AdminAuditEvent.objects.filter(
        created_at__lt=now - timedelta(days=settings.ADMIN_AUDIT_RETENTION_DAYS)
    ).exclude(alert_status="PENDING").delete()
    if not alerts_ready():
        return
    with transaction.atomic():
        events = list(
            AdminAuditEvent.objects.select_for_update(skip_locked=True)
            .filter(
                alert_status="PENDING",
                alert_after__lte=now,
            )
            .order_by("created_at")[:10]
        )
        for event in events:
            event.alert_attempts += 1
            event.alert_after = now + timedelta(minutes=2)
            event.save(update_fields=["alert_attempts", "alert_after"])
    for event in events:
        succeeded = False
        try:
            response = requests.post(
                "https://slack.com/api/chat.postMessage",
                headers={"Authorization": f"Bearer {settings.SLACK_BOT_TOKEN}"},
                json={
                    "channel": settings.SLACK_SECURITY_CHANNEL_ID,
                    "client_msg_id": str(event.pk),
                    "text": f"Porturun 운영 보안 경보: {event.event}. 발생 {event.created_at.isoformat()}. 감사 참조 {event.pk}. 운영 센터의 보안 감사를 확인해 주세요.",
                },
                timeout=10,
            )
            result = response.json()
            succeeded = (
                response.status_code == 200
                and isinstance(result, dict)
                and result.get("ok") is True
            )
        except (requests.RequestException, ValueError):
            pass  # 외부 응답·토큰·요청 객체를 오류 추적에 넘기지 않는다.
        AdminAuditEvent.objects.filter(pk=event.pk).update(
            alert_status="SENT"
            if succeeded
            else ("FAILED" if event.alert_attempts >= 5 else "PENDING"),
            alert_after=timezone.now() + timedelta(seconds=min(3600, 60 * 2**event.alert_attempts)),
        )
