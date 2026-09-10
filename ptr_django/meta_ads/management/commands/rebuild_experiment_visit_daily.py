from datetime import date, timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from meta_ads.services.aggregates import rebuild_visit_daily


class Command(BaseCommand):
    help = "실험 방문 코호트의 일별 익명 집계를 다시 계산합니다."

    def add_arguments(self, parser):
        parser.add_argument("--since", type=date.fromisoformat)
        parser.add_argument("--until", type=date.fromisoformat)

    def handle(self, *args, **options):
        until = options["until"] or timezone.localdate()
        since = options["since"] or until - timedelta(days=2)
        if since > until:
            raise ValueError("시작일은 종료일보다 늦을 수 없습니다.")
        rebuild_visit_daily(since, until)
        self.stdout.write(self.style.SUCCESS(f"{since}~{until} 집계를 갱신했습니다."))
