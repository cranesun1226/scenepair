from datetime import timedelta

from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from billing.models import BillingOperation, RefundRequest
from billing.services.ledger import account_for, post
from creative_agent.services.common import content_hash

from ..models import BillingEvent, Enrollment, Order
from .contracts import EnrollmentError

TERMINAL = {Order.Status.REFUNDED, Order.Status.CANCELLED, Order.Status.EXPIRED, Order.Status.PAYMENT_FAILED}


def record_event(order, event_type, *, actor=None, actor_kind="system", reason="", summary=None):
    return BillingEvent.objects.get_or_create(
        dedupe_key=f"{order.id}:{event_type}:{order.version}",
        defaults={
            "order": order,
            "type": event_type,
            "actor_kind": actor_kind,
            "actor": actor,
            "reason_code": reason,
            "safe_summary": summary or {},
        },
    )[0]


def enqueue(attempt, kind, *, refund=None, amount=None):
    sequence = (attempt.operations.aggregate(value=Max("sequence"))["value"] or 0) + 1
    request = {"attempt_id": str(attempt.id), "kind": kind, "amount": amount}
    return BillingOperation.objects.create(
        payment_attempt=attempt,
        refund=refund,
        kind=kind,
        sequence=sequence,
        request_hash=content_hash(request),
        intended_amount=amount,
    )


def start_refund_locked(order, *, reason, actor=None):
    attempt = order.payment_attempt
    lot = attempt.fund_lot
    existing = getattr(order, "refund", None)
    if existing:
        return existing
    now = timezone.now()
    enrollments = list(order.enrollments.select_for_update().order_by("id"))
    available = account_for(advertiser=order.advertiser, kind="available")
    refund_pending = account_for(advertiser=order.advertiser, kind="refund_pending")
    if enrollments:
        changes = []
        released = 0
        for enrollment in enrollments:
            reserved = account_for(advertiser=order.advertiser, kind="reserved", enrollment=enrollment)
            if reserved.balance:
                changes.append((reserved, -reserved.balance))
                released += reserved.balance
            enrollment.status = Enrollment.Status.CANCELLED
            enrollment.cancelled_at = now
            enrollment.cancel_reason = reason
            enrollment.save(update_fields=["status", "cancelled_at", "cancel_reason", "updated_at"])
        if released:
            changes.append((available, released))
            post(order=order, lot=lot, business_key=f"release:{order.id}", kind="release", changes=changes)
    refundable = lot.confirmed_amount - lot.refunded_amount
    if refundable <= 0:
        raise EnrollmentError("INVALID_STATE")
    post(
        order=order,
        lot=lot,
        business_key=f"refund-hold:{order.id}",
        kind="refund_hold",
        changes=[(available, -refundable), (refund_pending, refundable)],
    )
    refund = RefundRequest.objects.create(
        order=order,
        lot=lot,
        requested_amount=refundable,
        reason=reason,
        requested_by=actor,
    )
    enqueue(attempt, BillingOperation.Kind.CANCEL, refund=refund, amount=refundable)
    order.status = Order.Status.REFUND_PENDING
    order.version += 1
    order.cancel_requested_at = order.cancel_requested_at or now
    order.cancellation_reason = reason
    order.save(update_fields=["status", "version", "cancel_requested_at", "cancellation_reason", "updated_at"])
    record_event(order, "refund_requested", actor=actor, actor_kind="user" if actor else "system", reason=reason, summary={"amount": refundable})
    return refund


def request_cancellation(order, *, actor, reason, note=""):
    with transaction.atomic():
        order = Order.objects.select_for_update(of=("self",)).select_related("payment_attempt").get(pk=order.pk)
        if order.status in TERMINAL or order.status in {Order.Status.REFUND_PENDING, Order.Status.MANUAL_REVIEW}:
            return order, False
        now = timezone.now()
        attempt = order.payment_attempt
        if order.status == Order.Status.AWAITING_PAYMENT and attempt.status == "created" and not attempt.payment_key_hash:
            order.status = Order.Status.CANCELLED
            order.intake_lock_active = False
            order.terminal_at = now
            order.cancel_requested_at = now
            order.cancellation_reason = reason
            order.cancellation_note = note
            order.version += 1
            order.save()
            record_event(
                order,
                "cancelled_without_charge",
                actor=actor,
                actor_kind="user" if actor else "system",
                reason=reason,
            )
            return order, True
        order.cancel_requested_at = order.cancel_requested_at or now
        order.cancellation_reason = reason
        order.cancellation_note = note
        if order.status == Order.Status.QUEUED:
            start_refund_locked(order, reason=reason, actor=actor)
        else:
            order.status = Order.Status.CANCELLING
            order.version += 1
            order.save()
            active = attempt.operations.filter(kind__in=["confirm", "reconcile"], state__in=["queued", "running", "retry"]).first()
            if not active:
                enqueue(attempt, BillingOperation.Kind.RECONCILE)
            record_event(
                order,
                "cancel_requested",
                actor=actor,
                actor_kind="user" if actor else "system",
                reason=reason,
            )
        order.refresh_from_db()
        return order, True


def request_system_cancellations(advertiser, reason="account_withdrawal"):
    changed = 0
    order_ids = list(
        Order.objects.filter(advertiser=advertiser, intake_lock_active=True)
        .order_by("id")
        .values_list("id", flat=True)
    )
    for order_id in order_ids:
        order = Order.objects.get(pk=order_id)
        _current, did_change = request_cancellation(
            order,
            actor=None,
            reason=reason,
        )
        changed += int(did_change)
    return changed


def expire_orders(now=None):
    now = now or timezone.now()
    expired = 0
    for order in Order.objects.filter(status=Order.Status.AWAITING_PAYMENT, expires_at__lte=now):
        with transaction.atomic():
            locked = Order.objects.select_for_update().get(pk=order.pk)
            if locked.status != Order.Status.AWAITING_PAYMENT or locked.payment_attempt.payment_key_hash:
                continue
            locked.status = Order.Status.EXPIRED
            locked.intake_lock_active = False
            locked.terminal_at = now
            locked.version += 1
            locked.save()
            expired += 1
    waiting_cutoff = now - timedelta(seconds=604_800)
    for order in Order.objects.filter(status=Order.Status.QUEUED, queued_at__lte=waiting_cutoff):
        with transaction.atomic():
            locked = Order.objects.select_for_update().get(pk=order.pk)
            if locked.status == Order.Status.QUEUED:
                start_refund_locked(locked, reason="waiting_expired")
                expired += 1
    return expired
