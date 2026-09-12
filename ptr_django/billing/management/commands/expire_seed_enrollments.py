from django.core.management.base import BaseCommand

from seed_enrollment.services.orders import expire_orders


class Command(BaseCommand):
    help = "결제 대기 또는 7일 참가 대기가 만료된 테스트 주문을 정리합니다."

    def handle(self, *args, **options):
        self.stdout.write(f"processed={expire_orders()}")
