import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from video_reviews.pipeline import expire, run_one


class Command(BaseCommand):
    help = "비공개 영상 검수 큐와 7일 보관 만료를 처리합니다."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true")

    def handle(self, *args, **options):
        while True:
            close_old_connections()
            expire()
            worked = run_one()
            if options["once"]:
                return
            if not worked:
                time.sleep(5)
