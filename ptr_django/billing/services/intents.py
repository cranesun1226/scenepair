from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from billing.models import BillingOperation, PaymentAttempt
from seed_enrollment.models import Order
from seed_enrollment.services.contracts import EnrollmentError
from seed_enrollment.services.orders import enqueue, record_event

from .crypto import encrypt_payment_key, payment_key_hash


def confirm_intent(order, data):
    with transaction.atomic():
        order = Order.objects.select_for_update(of=("self",)).select_related("payment_attempt").get(pk=order.pk)
        attempt = PaymentAttempt.objects.select_for_update().get(order=order)
        if data["provider_order_id"] != attempt.provider_order_id:
            raise EnrollmentError("INVALID_REQUEST")
        if data["amount"] != order.total_amount:
            raise EnrollmentError("AMOUNT_MISMATCH")
        digest = payment_key_hash(data["payment_key"])
        if attempt.payment_key_hash:
            if attempt.payment_key_hash != digest:
                raise EnrollmentError("PAYMENT_KEY_CONFLICT")
            operation = attempt.operations.filter(kind="confirm").order_by("sequence").first()
            if operation:
                return operation, False
        advertiser = type(order.advertiser).objects.select_for_update().get(
            pk=order.advertiser_id
        )
        if settings.BILLING_MODE != "test" or not advertiser.seed_billing_enabled:
            raise EnrollmentError("BILLING_DISABLED")
        if order.status != Order.Status.AWAITING_PAYMENT or order.expires_at <= timezone.now():
            raise EnrollmentError("INVALID_STATE")
        if PaymentAttempt.objects.exclude(pk=attempt.pk).filter(payment_key_hash=digest).exists():
            raise EnrollmentError("PAYMENT_KEY_CONFLICT")
        attempt.payment_key_ciphertext = encrypt_payment_key(data["payment_key"])
        attempt.payment_key_hash = digest
        attempt.status = PaymentAttempt.Status.CONFIRMING
        attempt.version += 1
        attempt.save()
        operation = enqueue(attempt, BillingOperation.Kind.CONFIRM, amount=order.total_amount)
        order.status = Order.Status.CONFIRMING
        order.version += 1
        order.save(update_fields=["status", "version", "updated_at"])
        record_event(order, "payment_confirmation_requested", summary={"amount": order.total_amount})
        return operation, True


def enqueue_refresh(order):
    with transaction.atomic():
        order = Order.objects.select_for_update(of=("self",)).select_related("payment_attempt").get(pk=order.pk)
        attempt = PaymentAttempt.objects.select_for_update().get(order=order)
        if not attempt.payment_key_hash:
            raise EnrollmentError("INVALID_STATE")
        active = attempt.operations.filter(
            kind__in=[BillingOperation.Kind.CONFIRM, BillingOperation.Kind.RECONCILE],
            state__in=[BillingOperation.State.QUEUED, BillingOperation.State.RUNNING, BillingOperation.State.RETRY],
        ).first()
        if active:
            return active, False
        if order.last_checked_at and order.last_checked_at > timezone.now() - timedelta(seconds=30):
            raise EnrollmentError("RATE_LIMITED")
        return enqueue(attempt, BillingOperation.Kind.RECONCILE), True
