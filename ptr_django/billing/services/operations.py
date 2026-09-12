import uuid
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from billing.models import BillingOperation, FundLot, LedgerAccount, ProviderCancel
from seed_enrollment.models import Enrollment, Order
from seed_enrollment.services.contracts import EnrollmentError, verify_contract_assets
from seed_preparation.validity import SeedValidityError, validate_prepared

from .crypto import decrypt_payment_key
from .ledger import account_for, post
from .providers import ProviderError, get_provider

RETRY_DELAYS = [10, 30, 120, 600, 1800, 7200, 21600]


def claim_operation():
    now = timezone.now()
    with transaction.atomic():
        operation = (
            BillingOperation.objects.select_for_update()
            .filter(state__in=["queued", "retry"], next_run_at__lte=now)
            .order_by("next_run_at", "created_at")
            .first()
        )
        if not operation:
            return None
        operation.state = BillingOperation.State.RUNNING
        operation.attempts += 1
        operation.lease_token = uuid.uuid4()
        operation.lease_expires_at = now + timedelta(seconds=60)
        operation.save(update_fields=["state", "attempts", "lease_token", "lease_expires_at", "updated_at"])
        return operation


def _retry(operation, code, *, manual=False):
    operation.refresh_from_db()
    age = timezone.now() - operation.created_at
    if manual or age >= timedelta(hours=24):
        operation.state = BillingOperation.State.MANUAL_REVIEW
        order_status = Order.Status.MANUAL_REVIEW
    else:
        operation.state = BillingOperation.State.RETRY
        delay = RETRY_DELAYS[min(operation.attempts - 1, len(RETRY_DELAYS) - 1)]
        operation.next_run_at = timezone.now() + timedelta(seconds=delay)
        order_status = Order.Status.PAYMENT_UNKNOWN if operation.kind != "cancel" else Order.Status.REFUND_PENDING
    operation.last_error_code = code[:64]
    operation.lease_token = None
    operation.lease_expires_at = None
    operation.save()
    Order.objects.filter(pk=operation.payment_attempt.order_id).update(status=order_status, last_error_code=code[:64], last_checked_at=timezone.now())


def _validate_result(attempt, result):
    order = attempt.order
    expected_mid = "test_fake" if attempt.provider == "fake" else settings.TOSS_TEST_MID
    if (
        result.payment_key != decrypt_payment_key(attempt.payment_key_ciphertext)
        or result.order_id != attempt.provider_order_id
        or result.total_amount != order.total_amount
        or result.currency != "KRW"
        or result.method != "CARD"
        or result.mid != expected_mid
    ):
        raise EnrollmentError("PROVIDER_RESULT_MISMATCH")


def _apply_confirmed(operation, result):
    from seed_enrollment.services.orders import record_event, start_refund_locked

    with transaction.atomic():
        operation = BillingOperation.objects.select_for_update().select_related("payment_attempt__order__contract").get(pk=operation.pk)
        attempt = operation.payment_attempt
        order = Order.objects.select_for_update(of=("self",)).select_related(
            "contract",
            "preparation__current_batch",
            "advertiser__owner_user__account_profile",
        ).get(pk=attempt.order_id)
        attempt = type(attempt).objects.select_for_update().get(pk=attempt.pk)
        if attempt.status == attempt.Status.CONFIRMED and hasattr(attempt, "fund_lot"):
            operation.state = BillingOperation.State.SUCCEEDED
            operation.save(update_fields=["state", "updated_at"])
            return
        verify_contract_assets(order.contract)
        now = timezone.now()
        attempt.status = attempt.Status.CONFIRMED
        attempt.confirmed_amount = result.total_amount
        attempt.provider_status = result.status
        attempt.provider_mid = result.mid
        attempt.payment_method = result.method
        attempt.approved_at = now
        attempt.last_verified_at = now
        attempt.version += 1
        attempt.save()
        lot = FundLot.objects.create(payment_attempt=attempt, advertiser=order.advertiser, confirmed_amount=order.total_amount)
        pg = account_for(advertiser=order.advertiser, kind=LedgerAccount.Kind.PG_CLEARING)
        available = account_for(advertiser=order.advertiser, kind=LedgerAccount.Kind.AVAILABLE)
        post(order=order, lot=lot, business_key=f"capture:{attempt.id}", kind="capture", changes=[(pg, -order.total_amount), (available, order.total_amount)])
        invalid_for_queue = order.cancel_requested_at is not None or order.status in {
            Order.Status.CANCELLING,
            Order.Status.CANCELLED,
            Order.Status.EXPIRED,
        }
        if not invalid_for_queue:
            try:
                current, _verified = validate_prepared(order.preparation)
                cohort = order.contract.snapshot["cohort"]
                current_cohort = current.current_product_review.cohort
                invalid_for_queue = (
                    current.current_batch_id != order.contract.batch_id
                    or str(current_cohort.id) != str(cohort["id"])
                    or current_cohort.version != cohort["version"]
                    or order.advertiser.owner_user.account_profile.status != "ACTIVE"
                )
            except (SeedValidityError, KeyError):
                invalid_for_queue = True
        if not invalid_for_queue:
            enrollments = []
            cohort_id = order.contract.snapshot["cohort"]["id"]
            cohort_version = order.contract.snapshot["cohort"]["version"]
            for item in order.contract.snapshot["items"]:
                enrollment = Enrollment.objects.create(
                    order=order,
                    contract=order.contract,
                    slot=item["slot"],
                    product_id=order.preparation.product_id,
                    revision_id=item["revision_id"],
                    cohort_id=cohort_id,
                    cohort_version=cohort_version,
                    amount=item["amount"],
                    queued_at=now,
                    expires_at=now + timedelta(seconds=604_800),
                )
                enrollments.append(enrollment)
            changes = [(available, -order.total_amount)]
            for enrollment in enrollments:
                reserved = account_for(advertiser=order.advertiser, kind=LedgerAccount.Kind.RESERVED, enrollment=enrollment)
                changes.append((reserved, enrollment.amount))
            post(order=order, lot=lot, business_key=f"reserve:{order.id}", kind="reserve", changes=changes)
            order.status = Order.Status.QUEUED
            order.queued_at = now
            record_event(order, "payment_confirmed_and_reserved", summary={"amount": order.total_amount, "item_count": len(enrollments)})
        else:
            start_refund_locked(order, reason=order.cancellation_reason or "late_payment")
        order.version += 1
        order.last_checked_at = now
        order.last_error_code = ""
        order.save()
        operation.state = BillingOperation.State.SUCCEEDED
        operation.lease_token = None
        operation.lease_expires_at = None
        operation.save()


def _apply_failed(operation, result):
    with transaction.atomic():
        operation = BillingOperation.objects.select_for_update().select_related("payment_attempt__order").get(pk=operation.pk)
        attempt = operation.payment_attempt
        order = attempt.order
        attempt.status = attempt.Status.FAILED
        attempt.provider_status = result.status
        attempt.last_verified_at = timezone.now()
        attempt.save()
        order.status = Order.Status.CANCELLED if order.cancel_requested_at else Order.Status.PAYMENT_FAILED
        order.intake_lock_active = False
        order.terminal_at = timezone.now()
        order.version += 1
        order.last_checked_at = timezone.now()
        order.save()
        operation.state = BillingOperation.State.SUCCEEDED
        operation.save()


def _process_confirm(operation):
    attempt = operation.payment_attempt
    payment_key = decrypt_payment_key(attempt.payment_key_ciphertext)
    provider = get_provider(attempt.provider)
    try:
        result = provider.lookup_by_payment(payment_key, provider_order_id=attempt.provider_order_id, amount=attempt.order.total_amount)
    except ProviderError as lookup_error:
        if lookup_error.code != "PAYMENT_NOT_FOUND" and lookup_error.uncertain:
            raise
        result = provider.confirm(payment_key, attempt.provider_order_id, attempt.order.total_amount, operation.idempotency_key)
    else:
        if result.status not in {"DONE", "ABORTED", "EXPIRED"}:
            result = provider.confirm(
                payment_key,
                attempt.provider_order_id,
                attempt.order.total_amount,
                operation.idempotency_key,
            )
    _validate_result(attempt, result)
    if result.status == "DONE":
        _apply_confirmed(operation, result)
    elif result.status in {"ABORTED", "EXPIRED"}:
        _apply_failed(operation, result)
    else:
        raise ProviderError("PAYMENT_NOT_FINAL", uncertain=True, retryable=True)


def _process_cancel(operation):
    from seed_enrollment.services.orders import record_event

    attempt = operation.payment_attempt
    refund = operation.refund
    payment_key = decrypt_payment_key(attempt.payment_key_ciphertext)
    result = get_provider(attempt.provider).cancel_full(
        payment_key,
        "Seed 테스트 참가 전체 취소",
        operation.idempotency_key,
        amount=refund.requested_amount,
    )
    with transaction.atomic():
        operation = BillingOperation.objects.select_for_update(of=("self",)).select_related("payment_attempt__order", "refund__lot").get(pk=operation.pk)
        refund = operation.refund
        attempt = operation.payment_attempt
        order = attempt.order
        if ProviderCancel.objects.filter(provider=attempt.provider, mode="test", provider_transaction_id=result.transaction_id).exists():
            operation.state = BillingOperation.State.SUCCEEDED
            operation.save(update_fields=["state", "updated_at"])
            return
        pending = account_for(advertiser=order.advertiser, kind=LedgerAccount.Kind.REFUND_PENDING)
        pg = account_for(advertiser=order.advertiser, kind=LedgerAccount.Kind.PG_CLEARING)
        amount = min(result.amount, refund.requested_amount - refund.settled_amount)
        ledger, _ = post(order=order, lot=refund.lot, business_key=f"refund-settle:{result.transaction_id}", kind="refund_settle", changes=[(pending, -amount), (pg, amount)])
        ProviderCancel.objects.create(payment_attempt=attempt, provider=attempt.provider, provider_transaction_id=result.transaction_id, amount=amount, canceled_at=result.canceled_at, ledger_transaction=ledger)
        refund.settled_amount += amount
        attempt.refunded_amount += amount
        refund.lot.refunded_amount += amount
        attempt.save(update_fields=["refunded_amount", "updated_at"])
        refund.lot.save(update_fields=["refunded_amount", "updated_at"])
        if refund.settled_amount == refund.requested_amount:
            refund.status = refund.Status.SUCCEEDED
            refund.completed_at = timezone.now()
            order.status = Order.Status.REFUNDED
            order.intake_lock_active = False
            order.terminal_at = timezone.now()
            record_event(order, "refund_completed", summary={"amount": refund.settled_amount})
        else:
            refund.status = refund.Status.MANUAL_REVIEW
            order.status = Order.Status.MANUAL_REVIEW
            order.last_error_code = "PARTIAL_REFUND"
        refund.save()
        order.version += 1
        order.last_checked_at = timezone.now()
        order.save()
        operation.state = BillingOperation.State.SUCCEEDED if refund.status == refund.Status.SUCCEEDED else BillingOperation.State.MANUAL_REVIEW
        operation.lease_token = None
        operation.lease_expires_at = None
        operation.save()


def process_operation(operation):
    try:
        if operation.kind in {BillingOperation.Kind.CONFIRM, BillingOperation.Kind.RECONCILE}:
            _process_confirm(operation)
        else:
            _process_cancel(operation)
    except ProviderError as exc:
        _retry(operation, exc.code, manual=not exc.retryable)
    except EnrollmentError as exc:
        _retry(operation, exc.code, manual=True)
    except Exception:
        _retry(operation, "INTERNAL_ERROR")
        raise
    finally:
        completed = BillingOperation.objects.filter(pk=operation.pk, state="succeeded").exists()
        if completed:
            operation.webhooks.filter(processed_at__isnull=True).update(processed_at=timezone.now())
