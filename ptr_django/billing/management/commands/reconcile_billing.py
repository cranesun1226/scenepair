from django.core.management.base import BaseCommand, CommandError

from billing.services.operations import process_operation
from seed_enrollment.models import Order
from seed_enrollment.services.orders import enqueue


class Command(BaseCommand):
    help = "주문 한 건의 테스트 PG 상태를 조회하고 필요하면 반영합니다."

    def add_arguments(self, parser):
        parser.add_argument("--order", required=True)
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        try:
            order = Order.objects.select_related("payment_attempt").get(pk=options["order"], mode="test")
        except (Order.DoesNotExist, ValueError) as exc:
            raise CommandError("테스트 주문을 찾을 수 없습니다.") from exc
        attempt = order.payment_attempt
        self.stdout.write(f"order={order.id} status={order.status} payment={attempt.status} provider={attempt.provider}")
        if not options["apply"]:
            self.stdout.write("read-only: --apply 없이 외부 조회나 상태 변경을 하지 않았습니다.")
            return
        if not attempt.payment_key_hash:
            raise CommandError("저장된 결제 확인 의도가 없습니다.")
        operation = enqueue(attempt, "reconcile")
        process_operation(operation)
        order.refresh_from_db()
        self.stdout.write(f"applied status={order.status}")
