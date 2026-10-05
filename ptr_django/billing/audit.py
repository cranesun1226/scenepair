"""제공자 복구와 별도로 원장·충전 잔량·환불 예약의 일치를 확인한다."""

from django.db import transaction
from django.db.models import Sum

from matching.models import OperationLog

from .models import CreditEntry, PaymentOrder, Refund, Wallet


@transaction.atomic
def audit_wallet(wallet_id, actor=None):
    wallet = Wallet.objects.select_for_update().get(pk=wallet_id)
    totals = wallet.entries.aggregate(balance=Sum("delta"), reserved=Sum("reserved_delta"))
    lots = wallet.orders.aggregate(balance=Sum("remaining"), reserved=Sum("reserved"))
    issues = []
    if (wallet.balance, wallet.reserved) != (totals["balance"] or 0, totals["reserved"] or 0):
        issues.append("LEDGER_BALANCE")
    if (wallet.balance, wallet.reserved) != (lots["balance"] or 0, lots["reserved"] or 0):
        issues.append("LOT_BALANCE")
    for order in wallet.orders.filter(
        status__in=[
            PaymentOrder.Status.PAID,
            PaymentOrder.Status.CANCELED,
            PaymentOrder.Status.REVIEW,
        ]
    ):
        topups = (
            order.creditentry_set.filter(kind=CreditEntry.Kind.TOPUP).aggregate(total=Sum("delta"))[
                "total"
            ]
            or 0
        )
        spent = order.allocations.aggregate(total=Sum("quantity"))["total"] or 0
        restored = (
            order.creditentry_set.filter(kind=CreditEntry.Kind.COMPENSATION).aggregate(
                total=Sum("delta")
            )["total"]
            or 0
        )
        spent -= restored
        refunded = (
            order.refunds.filter(status=Refund.Status.DONE).aggregate(total=Sum("quantity"))[
                "total"
            ]
            or 0
        )
        held = (
            order.refunds.filter(
                status__in=[Refund.Status.PENDING, Refund.Status.REVIEW]
            ).aggregate(total=Sum("quantity"))["total"]
            or 0
        )
        if topups and (
            topups != order.quantity
            or topups != order.remaining + order.reserved + spent + refunded
        ):
            issues.append("LOT_LEDGER")
        if held != order.reserved or refunded * 1000 != order.refunded_amount:
            issues.append("REFUND_LEDGER")
    if issues and not wallet.review_required:
        wallet.review_required = True
        wallet.save(update_fields=["review_required", "updated_at"])
        OperationLog.objects.create(
            actor=actor,
            action="크레딧 원장 불일치",
            reason=f"{wallet.pk} {','.join(sorted(set(issues)))}",
        )
    return sorted(set(issues))
