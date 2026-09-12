from django.db import transaction

from billing.models import BillingOperation, RefundRequest
from seed_enrollment.services.contracts import EnrollmentError
from seed_enrollment.services.orders import enqueue, record_event, request_cancellation

from .locking import lock_order


def is_billing_operator(user):
    return user.is_active and user.is_staff and (
        user.is_superuser or user.groups.filter(name="billing_operator").exists()
    )


def operator_action(order_id, *, actor, action, expected_version, reason, expected_remaining=None):
    if not is_billing_operator(actor) or not 10 <= len(reason.strip()) <= 500:
        raise EnrollmentError("INVALID_REQUEST")
    with transaction.atomic():
        order = lock_order(order_id)
        if order.advertiser.owner_user_id == actor.id:
            raise EnrollmentError("INVALID_REQUEST")
        if order.version != expected_version:
            raise EnrollmentError("VERSION_CONFLICT")
        attempt = order.payment_attempt
        if action == "cancel":
            order, _ = request_cancellation(order, actor=actor, reason="operator_cancelled", note=reason[:300])
        elif action in {"refresh", "refund_remaining"}:
            if attempt.operations.filter(state__in=["queued", "running", "retry"]).exists():
                raise EnrollmentError("REQUEST_IN_PROGRESS")
            if action == "refund_remaining":
                refund = RefundRequest.objects.select_for_update().filter(order=order).first()
                if not refund or refund.lot.frozen or order.last_error_code != "PARTIAL_REFUND":
                    raise EnrollmentError("REFUND_REVIEW_REQUIRED")
                remaining = refund.requested_amount - refund.settled_amount
                if remaining <= 0 or remaining != expected_remaining:
                    raise EnrollmentError("VERSION_CONFLICT")
                # 이전 취소는 조회로 확인된 부분까지 종결하고 별도 잔여액 작업을 만든다.
                refund.status = RefundRequest.Status.PENDING
                refund.save(update_fields=["status", "updated_at"])
                enqueue(attempt, "cancel", refund=refund, amount=remaining)
                order.status = "refund_pending"
            else:
                enqueue(attempt, BillingOperation.Kind.RECONCILE)
            order.version += 1
            order.save()
        else:
            raise EnrollmentError("INVALID_REQUEST")
        record_event(order, f"operator_{action}", actor=actor, actor_kind="staff", summary={"reason": reason})
        return order
