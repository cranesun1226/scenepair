"""관리자 보호 수준과 운영 준비 상태를 비밀값 없이 점검한다."""

import json
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.utils import timezone

from accounts.admin_alerts import alerts_ready
from accounts.models import AdminAuditEvent, AdminCredential


def security_status():
    tables = set(connection.introspection.table_names())
    if AdminCredential._meta.db_table not in tables or AdminAuditEvent._meta.db_table not in tables:
        raise CommandError("운영 인증 확장 마이그레이션이 필요합니다.")
    staff = get_user_model().objects.filter(is_staff=True, is_active=True)
    return {
        "policy": "admin-security-v1",
        "active_staff": staff.count(),
        "mfa_ready": staff.filter(admincredential__confirmed_at__isnull=False).count(),
        "emergency_ready": staff.filter(
            is_superuser=True,
            admincredential__confirmed_at__isnull=False,
            admincredential__emergency=True,
        ).count(),
        "alerts_configured": alerts_ready(),
        "failed_alerts": AdminAuditEvent.objects.filter(alert_status="FAILED").count(),
        "overdue_alerts": AdminAuditEvent.objects.filter(
            alert_status="PENDING", created_at__lt=timezone.now() - timedelta(minutes=15)
        ).count(),
    }


class Command(BaseCommand):
    help = "운영 보안 상태 JSON. --compatible은 보호 이전 버전으로의 rollback 방지용입니다."

    def add_arguments(self, parser):
        parser.add_argument("--compatible", action="store_true")
        parser.add_argument("--gate", action="store_true")

    def handle(self, *args, **options):
        if options["compatible"]:
            tables = set(connection.introspection.table_names())
            if not {AdminCredential._meta.db_table, AdminAuditEvent._meta.db_table} <= tables:
                raise CommandError("운영 인증 확장 마이그레이션이 필요합니다.")
            self.stdout.write("admin-security-v1")
            return
        data = security_status()
        self.stdout.write(json.dumps(data))
        if options["gate"] and (
            not data["active_staff"]
            or not data["alerts_configured"]
            or data["mfa_ready"] != data["active_staff"]
            or not data["emergency_ready"]
            or data["failed_alerts"]
            or data["overdue_alerts"]
        ):
            raise CommandError("운영자 MFA·비상 계정·보안 경보 준비와 전달 확인을 완료하세요.")
