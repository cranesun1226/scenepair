import json

from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from billing.health import health_status


class Command(BaseCommand):
    help = "결제·환불 검토/지연 건수만 JSON으로 조회합니다. 제공자 호출·금융 상태 변경은 하지 않습니다."

    def handle(self, *args, **options):
        try:
            data = health_status()
        except DatabaseError:
            raise CommandError("결제 상태 집계를 조회할 수 없습니다.") from None
        self.stdout.write(json.dumps(data))
