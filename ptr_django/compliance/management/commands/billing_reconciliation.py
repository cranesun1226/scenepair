import csv

from django.core.management.base import BaseCommand
from django.db.models import Sum

from billing.models import CreditEntry, PaymentOrder
from compliance.models import SettlementRecord


class Command(BaseCommand):
    help = "주문별 충전·공급·환불·수수료·실정산·미사용 잔액 대사 CSV. 비밀키와 회원 연락처는 포함하지 않습니다."

    def handle(self, *args, **options):
        writer = csv.writer(self.stdout)
        writer.writerow(
            [
                "order_id",
                "topup_krw",
                "used_credits",
                "returned_credits",
                "unused_credits",
                "reserved_credits",
                "pg_refund_krw",
                "manual_refund_krw",
                "fee_krw",
                "pg_settlement_krw",
                "bank_deposit_krw",
                "settlement_difference_krw",
            ]
        )
        for order in PaymentOrder.objects.filter(paid_at__isnull=False).iterator(chunk_size=500):
            used = order.allocations.aggregate(n=Sum("quantity"))["n"] or 0
            returned = (
                order.creditentry_set.filter(kind=CreditEntry.Kind.COMPENSATION).aggregate(
                    n=Sum("delta")
                )["n"]
                or 0
            )
            totals = SettlementRecord.objects.filter(order=order).aggregate(
                fee=Sum("fee"), net=Sum("net_amount"), bank=Sum("bank_amount")
            )
            net, bank = totals["net"], totals["bank"]
            writer.writerow(
                [
                    str(order.pk),
                    order.amount,
                    used,
                    returned,
                    order.remaining,
                    order.reserved,
                    order.refunded_amount - order.manual_refunded_amount,
                    order.manual_refunded_amount,
                    totals["fee"],
                    net,
                    bank,
                    bank - net if bank is not None and net is not None else None,
                ]
            )
