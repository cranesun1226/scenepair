"""제안 만료와 인증자료 보관 기간을 관리한다."""

import time

from django.core.management.base import BaseCommand

from matching.services import (
    housekeeping,
    refresh_publications,
)


class Command(BaseCommand):
    help = "제안 만료·인증자료 보관 기간·공개 성과 집계를 처리한다"

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true")

    def handle(self, *args, **options):
        while True:
            housekeeping()
            refresh_publications()
            if options["once"]:
                return
            time.sleep(30)
