import time

from django.core.management.base import BaseCommand

from billing.services.operations import claim_operation, process_operation
from seed_enrollment.services.orders import expire_orders

EXPIRY_INTERVAL_SECONDS = 60


class Command(BaseCommand):
    help = "테스트 결제 확인·환급·대사 작업을 처리합니다."

    def add_arguments(self, parser):
        parser.add_argument("--loop", action="store_true")

    def handle(self, *args, **options):
        next_expiry_at = 0.0
        while True:
            now = time.monotonic()
            if now >= next_expiry_at:
                expire_orders()
                next_expiry_at = now + EXPIRY_INTERVAL_SECONDS
            operation = claim_operation()
            if operation:
                process_operation(operation)
                continue
            if not options["loop"]:
                return
            time.sleep(2)
