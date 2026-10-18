import signal

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from video_reviews import pipeline
from video_reviews.pipeline import expire, run_one
from video_reviews.worker import reset, stop, wait_released


class Command(BaseCommand):
    help = "비공개 영상 검수 큐와 7일 보관 만료를 처리합니다."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true")

    def handle(self, *args, **options):
        previous = None
        if not options["once"]:
            reset()
            previous = signal.signal(signal.SIGTERM, stop)
        try:
            while not pipeline.stopping.is_set():
                close_old_connections()
                expire()
                worked = run_one()
                if options["once"]:
                    return
                if not worked:
                    pipeline.stopping.wait(5)
        finally:
            if not options["once"]:
                wait_released()
                signal.signal(signal.SIGTERM, previous or signal.SIG_DFL)
