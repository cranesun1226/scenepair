"""자격 증명/채널 장애를 복구한 뒤 실패한 경보만 명시적으로 재시도한다."""

import uuid

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from accounts.admin_alerts import alerts_ready
from accounts.admin_security import REASON_CODES, audit, digest
from accounts.models import AdminAuditEvent


class Command(BaseCommand):
    help = "실패한 보안 경보 하나를 동일 UUID로 재시도한다. 전체 무차별 재발송은 하지 않는다."

    def add_arguments(self, parser):
        parser.add_argument("event_id", type=uuid.UUID)
        parser.add_argument("--actor", required=True)
        parser.add_argument("--reason", required=True, choices=sorted(REASON_CODES))

    def handle(self, *args, **options):
        if not alerts_ready():
            raise CommandError("보안 알림 설정을 먼저 복구하세요.")
        with transaction.atomic():
            event = (
                AdminAuditEvent.objects.select_for_update()
                .filter(pk=options["event_id"], alert_status="FAILED")
                .first()
            )
            if event is None:
                raise CommandError("실패한 경보를 찾을 수 없습니다.")
            event.alert_status, event.alert_attempts, event.alert_after = (
                "PENDING",
                0,
                timezone.now(),
            )
            event.save(update_fields=["alert_status", "alert_attempts", "alert_after"])
            record = audit(
                "alert_retried",
                subject=event.pk,
                reason=options["reason"],
                resource="server-command",
            )
            record.actor_key = digest("cli-actor", options["actor"])
            record.save(update_fields=["actor_key"])
        self.stdout.write("보안 경보 재시도 대기열에 등록했습니다.")
