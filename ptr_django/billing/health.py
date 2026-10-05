"""결제 복구가 진행 중인지 집계만 확인한다. 제공자 호출·금융 쓰기는 하지 않는다."""

from datetime import timedelta

from django.db.models import Count, Q
from django.utils import timezone

from .models import PaymentOrder, Refund, Wallet, WebhookNotice


def health_status():
    now = timezone.now()
    delayed = now - timedelta(minutes=30)
    overdue = now - timedelta(minutes=15)
    # 주문 생성 시각 기준이다. CONFIRMING으로 전환된 시각이나 PG 승인 시각이 아니다.
    orders = PaymentOrder.objects.aggregate(
        review_orders=Count("pk", filter=Q(status=PaymentOrder.Status.REVIEW)),
        old_confirming_orders=Count(
            "pk", filter=Q(status=PaymentOrder.Status.CONFIRMING, created_at__lt=delayed)
        ),
        overdue_order_checks=Count(
            "pk",
            filter=Q(
                status__in=[PaymentOrder.Status.CONFIRMING, PaymentOrder.Status.PAID],
                next_check_at__lt=overdue,
            ),
        ),
    )
    refunds = Refund.objects.aggregate(
        review_refunds=Count("pk", filter=Q(status=Refund.Status.REVIEW)),
        old_pending_refunds=Count(
            "pk", filter=Q(status=Refund.Status.PENDING, manual=False, created_at__lt=delayed)
        ),
        old_manual_refunds=Count(
            "pk",
            filter=Q(
                status=Refund.Status.PENDING, manual=True, created_at__lt=now - timedelta(hours=24)
            ),
        ),
        overdue_refund_checks=Count(
            "pk", filter=Q(status=Refund.Status.PENDING, manual=False, next_check_at__lt=overdue)
        ),
    )
    # 과금 OFF/긴급 중지 이후에도 남아 있는 복구·환불을 감시한다.
    return {
        "policy": "billing-health-v1",
        "review_wallets": Wallet.objects.filter(review_required=True).count(),
        **orders,
        **refunds,
        "old_webhooks": WebhookNotice.objects.filter(
            processed_at__isnull=True, created_at__lt=delayed
        ).count(),
    }
