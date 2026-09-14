import logging
import signal
import time

from django.core.management.base import BaseCommand

from creative_agent.services.deletion import process_next_deletion
from creative_agent.services.pipeline import process_next_job
from meta_ads.services.publishing import process_next_registration
from seed_preparation.retention import purge_due_preparations

logger = logging.getLogger(__name__)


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
        next_retention = 0.0
        while running:
            if options["queue"] == "generation" and time.monotonic() >= next_retention:
                try:
                    purge_due_preparations()
                    for _ in range(100):
                        if not process_next_deletion():
                            break
                except Exception:
                    logger.exception("광고 휴지통 정리 실패: 다음 주기에 재시도합니다.")
                next_retention = time.monotonic() + 60

            processed = (
                process_next_deletion()
                if options["queue"] == "deletion"
                else process_next_job()
                if options["queue"] == "generation"
                else process_next_registration()
            )
            if not options["loop"] or not processed:
                if not options["loop"]:
                    break
                time.sleep(2)
