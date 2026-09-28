"""YouTube 수집·권한 철회·보관 기간 정리 worker를 실행한다."""

import time

from django.core.management.base import BaseCommand

from config.worker_progress import completed_cycle
from creators.sync import tick


class Command(BaseCommand):
    help = "YouTube 동기화 작업 큐를 처리한다"

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true")

    def handle(self, *args, **options):
        while True:
            worked = tick()
            completed_cycle()
            if options["once"]:
                return
            if not worked:
                time.sleep(10)
