import signal
import time

from django.core.management.base import BaseCommand

from creative_agent.services.pipeline import process_next_job


class Command(BaseCommand):
    help = "AI 광고 소재 생성 작업을 처리합니다."

    def add_arguments(self, parser):
        parser.add_argument("--loop", action="store_true")
        parser.add_argument("--queue", choices=["generation", "registration", "deletion"], default="generation")

    def handle(self, *args, **options):
        running = True

        def stop(*_args):
            nonlocal running
            running = False

        signal.signal(signal.SIGTERM, stop)
        if options["queue"] != "generation":
            self.stdout.write("선택한 큐에는 처리할 구현이 없습니다.")
            return
        while running:
            processed = process_next_job()
            if not options["loop"] or not processed:
                if not options["loop"]:
                    break
                time.sleep(2)
