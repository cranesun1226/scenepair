from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from billing.models import BillingOperation, BillingWorkerHeartbeat
from seed_enrollment.models import Order
from seed_enrollment.services.orders import enqueue, start_refund_locked
from seed_preparation.validity import SeedValidityError, validate_prepared

from .locking import lock_order


def schedule_reconciliation(now=None):
    """웹훅과 브라우저가 없어도 기존 테스트 주문을 주기적으로 복구한다."""
    now = now or timezone.now()
    BillingWorkerHeartbeat.objects.update_or_create(name="billing", defaults={"last_seen_at": now})
    for order_id in Order.objects.filter(status="queued").values_list("id", flat=True).iterator():
        with transaction.atomic():
            order = lock_order(order_id)
            if order.status != "queued":
                continue
            valid = order.advertiser.owner_user.account_profile.status == "ACTIVE"
            try:
                current, _ = validate_prepared(order.preparation, verify_files=False)
                valid = valid and current.current_batch_id == order.contract.batch_id
            except SeedValidityError:
                valid = False
            if not valid:
                start_refund_locked(order, reason="contract_invalidated")
    terminal = ["refunded", "cancelled", "expired", "payment_failed"]
    recent = Q(last_checked_at__isnull=True)
    due = (
        (Q(status="queued") & (recent | Q(last_checked_at__lte=now - timedelta(hours=1))))
        | (Q(status="manual_review") & (recent | Q(last_checked_at__lte=now - timedelta(days=1))))
        | (Q(status__in=terminal, terminal_at__gte=now - timedelta(days=7))
           & (recent | Q(last_checked_at__lte=now - timedelta(days=1))))
        | (~Q(status__in=terminal + ["queued", "manual_review"])
           & (recent | Q(last_checked_at__lte=now - timedelta(minutes=1))))
    )
    scheduled = 0
    for order_id in Order.objects.filter(mode="test", content_purged_at__isnull=True).filter(due).values_list("id", flat=True)[:100]:
        with transaction.atomic():
            order = lock_order(order_id)
            attempt = order.payment_attempt
            if attempt.operations.filter(state__in=["queued", "running", "retry"]).exists():
                continue
            operation = enqueue(attempt, BillingOperation.Kind.RECONCILE)
            # 복구 가능한 미처리 inbox를 새 조회 작업에 연결한다.
            from billing.models import BillingWebhookInbox

            BillingWebhookInbox.objects.filter(
                order_id=attempt.provider_order_id, processed_at__isnull=True,
            ).update(operation=operation)
            scheduled += 1
    return scheduled
