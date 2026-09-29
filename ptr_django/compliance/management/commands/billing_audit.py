from django.core.management.base import BaseCommand, CommandError

from billing.audit import audit_wallet
from billing.models import Wallet


class Command(BaseCommand):
    help = "원장·주문 잔량·환불 예약을 대사하고 불일치 지갑의 신규 쓰기를 중지합니다."

    def handle(self, *args, **options):
        checked, failed = 0, 0
        for wallet_id in Wallet.objects.values_list("pk", flat=True).iterator(chunk_size=200):
            checked += 1
            failed += bool(audit_wallet(wallet_id))
        self.stdout.write(f"검사 지갑 {checked}개 · 불일치 {failed}개")
        if failed:
            raise CommandError("원장 불일치가 있습니다. Admin 감사 이력과 원결제를 확인하세요.")
