from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from billing.services.locking import lock_order
from billing.services.operations import _validate_result, lookup_payment, process_operation
from billing.services.providers import ProviderError
from seed_enrollment.models import Order
from seed_enrollment.services.contracts import EnrollmentError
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
            try:
                result = lookup_payment(attempt)
                _validate_result(attempt, result)
            except (ProviderError, EnrollmentError) as exc:
                raise CommandError(f"조회 확인 필요: {exc.code}") from exc
            self.stdout.write(f"read-only: provider_status={result.status} total={result.total_amount} cancelled={sum(item.amount for item in result.cancels)}")
            return
        with transaction.atomic():
            order = lock_order(order.id)
            operation = attempt.operations.filter(kind="reconcile", state__in=["queued", "running", "retry"]).first()
            operation = operation or enqueue(attempt, "reconcile")
        process_operation(operation)
        order.refresh_from_db()
        self.stdout.write(f"applied status={order.status}")
