"""Read-only numeric operations status with independent probe failures."""

import json
from time import monotonic

from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from accounts.management.commands.admin_security_check import security_status
from billing.health import health_status


class Command(BaseCommand):
    help = "관리자 보안·결제 집계를 한 번에 조회합니다. 외부 발송·금융 쓰기는 없습니다."

    def handle(self, *args, **options):
        result = {"policy": "operations-health-v1", "probes": {}}
        for name, probe in (("admin_security", security_status), ("billing_health", health_status)):
            started = monotonic()
            status = "ok"
            try:
                result[name] = probe()
            except (DatabaseError, CommandError):
                result[name] = {}
                status = "error"
            result["probes"][name] = {
                "status": status,
                "duration_ms": round((monotonic() - started) * 1000),
            }
        self.stdout.write(json.dumps(result))
