import uuid
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from billing.models import (
    BillingOperation,
    BillingWebhookInbox,
    FundLot,
    LedgerAccount,
    PaymentAttempt,
    ProviderCancel,
    RefundRequest,
)
from seed_enrollment.models import Enrollment, Order
from seed_enrollment.services.contracts import EnrollmentError, verify_contract_assets
from seed_preparation.validity import SeedValidityError, validate_prepared

from .crypto import decrypt_payment_key, encrypt_payment_key, payment_key_hash
from .ledger import account_for, post
from .locking import lock_order
from .providers import ProviderError, get_provider

RETRY_DELAYS = [10, 30, 120, 600, 1800, 7200, 21600]


def claim_operation():
    now = timezone.now()
    with transaction.atomic():
        operation = (
            BillingOperation.objects.select_for_update(skip_locked=True)
            .filter(
                Q(state__in=["queued", "retry"], next_run_at__lte=now)
                | Q(state="running", lease_expires_at__lte=now)
            )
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


def _owns_lease(operation, lease_token):
    return lease_token is None or (
        operation.state == BillingOperation.State.RUNNING
        and operation.lease_token == lease_token
        and operation.lease_expires_at > timezone.now()
    )


def _lock_operation(operation):
    order = lock_order(operation.payment_attempt.order_id)
    attempt = PaymentAttempt.objects.select_for_update().get(order=order)
    operation = BillingOperation.objects.select_for_update().get(pk=operation.pk)
    return operation, order, attempt


def _finish_attempt_operations(attempt):
    now = timezone.now()
    attempt.operations.exclude(state="succeeded").update(
        state="succeeded", lease_token=None, lease_expires_at=None, updated_at=now,
    )
    BillingWebhookInbox.objects.filter(operation__payment_attempt=attempt, processed_at__isnull=True).update(processed_at=now)


def quarantine_locked(order, code):
    from seed_enrollment.services.orders import start_refund_locked

    attempt = order.payment_attempt
    if hasattr(attempt, "fund_lot"):
        if not hasattr(order, "refund"):
            start_refund_locked(order, reason="manual_review")
        if code in {"PROVIDER_RESULT_MISMATCH", "PROVIDER_INVALID_AMOUNT"}:
            FundLot.objects.filter(pk=attempt.fund_lot.pk).update(frozen=True)
        RefundRequest.objects.filter(order=order).update(status="manual_review")
    attempt.operations.filter(kind__in=["confirm", "cancel"], state__in=["queued", "running", "retry"]).update(
        state="manual_review", lease_token=None, lease_expires_at=None,
    )
    order.status = Order.Status.MANUAL_REVIEW


def _retry(operation, code, *, manual=False, lease_token=None):
    with transaction.atomic():
        operation, order, attempt = _lock_operation(operation)
        if not _owns_lease(operation, lease_token):
            return False
        age = timezone.now() - operation.created_at
        if manual or age >= timedelta(hours=24):
            operation.state = BillingOperation.State.MANUAL_REVIEW
            # 뒤늦게 확인된 결제의 계약 검증 실패는 종결 상태로 숨기지 않는다.
            if order.status not in {"refunded", "cancelled", "expired", "payment_failed"} or code == "ASSET_INVALID":
                quarantine_locked(order, code)
        else:
            operation.state = BillingOperation.State.RETRY
            delay = RETRY_DELAYS[
                min(max(operation.attempts - 1, 0), len(RETRY_DELAYS) - 1)
            ]
            operation.next_run_at = timezone.now() + timedelta(seconds=delay)
            if order.status in {"confirming", "payment_unknown"}:
                order.status = Order.Status.CANCELLING if order.cancel_requested_at else Order.Status.PAYMENT_UNKNOWN
                attempt.status = PaymentAttempt.Status.UNKNOWN
                attempt.save(update_fields=["status", "updated_at"])
        operation.last_error_code = code[:64]
        operation.lease_token = None
        operation.lease_expires_at = None
        operation.save()
        order.version += 1
        order.last_error_code = code[:64]
        order.last_checked_at = timezone.now()
        order.save()
        return True


def _validate_result(attempt, result, *, bind_key=False):
    order = attempt.order
    expected_mid = "test_fake" if attempt.provider == "fake" else settings.TOSS_TEST_MID
    if (
        (attempt.payment_key_hash and result.payment_key != decrypt_payment_key(attempt.payment_key_ciphertext))
        or not result.payment_key
        or result.order_id != attempt.provider_order_id
        or result.total_amount != order.total_amount
        or result.currency != "KRW"
        or result.mid != expected_mid
        or type(result.total_amount) is not int
    ):
        raise EnrollmentError("PROVIDER_RESULT_MISMATCH")
    if result.method != "CARD" and result.status not in {"READY", "ABORTED", "EXPIRED"}:
        raise EnrollmentError("UNSUPPORTED_PAYMENT_METHOD")
    if bind_key and not attempt.payment_key_hash:
        with transaction.atomic():
            lock_order(attempt.order_id)
            current = PaymentAttempt.objects.select_for_update().get(pk=attempt.pk)
            digest = payment_key_hash(result.payment_key)
            if current.payment_key_hash and current.payment_key_hash != digest:
                raise EnrollmentError("PROVIDER_RESULT_MISMATCH")
            if PaymentAttempt.objects.exclude(pk=current.pk).filter(payment_key_hash=digest).exists():
                raise EnrollmentError("PROVIDER_RESULT_MISMATCH")
            current.payment_key_hash = digest
            current.payment_key_ciphertext = encrypt_payment_key(result.payment_key)
            current.save(update_fields=["payment_key_hash", "payment_key_ciphertext", "updated_at"])


def _apply_confirmed(
    operation, result, *, lease_token=None, force_refund=False
):
    from seed_enrollment.services.orders import record_event, start_refund_locked

    with transaction.atomic():
        operation, order, attempt = _lock_operation(operation)
        if not _owns_lease(operation, lease_token):
            return False
        if attempt.status == attempt.Status.CONFIRMED and hasattr(attempt, "fund_lot"):
            attempt.provider_status = result.status
            attempt.last_verified_at = timezone.now()
            attempt.save(update_fields=["provider_status", "last_verified_at", "updated_at"])
            if (force_refund or order.status == Order.Status.MANUAL_REVIEW) and not hasattr(order, "refund"):
                start_refund_locked(order, reason="provider_cancelled")
            order.last_checked_at = timezone.now()
            order.last_error_code = ""
            order.save(update_fields=["last_checked_at", "last_error_code", "updated_at"])
            if not force_refund:
                operation.state = BillingOperation.State.SUCCEEDED
                operation.lease_token = None
                operation.lease_expires_at = None
                operation.save(
                    update_fields=[
                        "state",
                        "lease_token",
                        "lease_expires_at",
                        "updated_at",
                    ]
                )
            return True
        verify_contract_assets(order.contract)
        now = timezone.now()
        attempt.status = attempt.Status.CONFIRMED
        attempt.confirmed_amount = result.total_amount
        attempt.provider_status = result.status
        attempt.provider_mid = result.mid
        attempt.payment_method = result.method
        attempt.approved_at = result.approved_at or now
        attempt.last_verified_at = now
        attempt.version += 1
        attempt.save()
        lot = FundLot.objects.create(payment_attempt=attempt, advertiser=order.advertiser, confirmed_amount=order.total_amount)
        pg = account_for(advertiser=order.advertiser, kind=LedgerAccount.Kind.PG_CLEARING)
        available = account_for(advertiser=order.advertiser, kind=LedgerAccount.Kind.AVAILABLE)
        post(order=order, lot=lot, business_key=f"capture:{attempt.id}", kind="capture", changes=[(pg, -order.total_amount), (available, order.total_amount)])
        invalid_for_queue = force_refund or order.cancel_requested_at is not None or order.status in {
            Order.Status.CANCELLING,
            Order.Status.CANCELLED,
            Order.Status.EXPIRED,
            Order.Status.PAYMENT_FAILED,
            Order.Status.MANUAL_REVIEW,
        }
        invalid_for_queue = invalid_for_queue or not order.intake_lock_active or order.expires_at <= now
        if not invalid_for_queue:
            try:
                current, _verified = validate_prepared(order.preparation)
                cohort = order.contract.snapshot["cohort"]
                from seed_preparation.basis import get_preparation_basis

                current_cohort = get_preparation_basis(current).cohort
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
        if not force_refund:
            operation.state = BillingOperation.State.SUCCEEDED
            operation.lease_token = None
            operation.lease_expires_at = None
            operation.save()
        return True


def _apply_failed(operation, result, *, lease_token=None):
    with transaction.atomic():
        operation, order, attempt = _lock_operation(operation)
        if not _owns_lease(operation, lease_token):
            return False
        if attempt.confirmed_amount or hasattr(attempt, "fund_lot"):
            raise EnrollmentError("PROVIDER_RESULT_MISMATCH")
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
        operation.lease_token = None
        operation.lease_expires_at = None
        operation.save()
        _finish_attempt_operations(attempt)
        return True


def _apply_cancel_results(operation, results, *, lease_token=None):
    from seed_enrollment.services.orders import record_event

    if not results:
        raise EnrollmentError("CANCEL_NOT_CONFIRMED")
    with transaction.atomic():
        operation, order, attempt = _lock_operation(operation)
        if not _owns_lease(operation, lease_token):
            return False
        try:
            refund = RefundRequest.objects.select_for_update().get(order=order)
        except RefundRequest.DoesNotExist as exc:
            raise EnrollmentError("INVALID_STATE") from exc
        lot = FundLot.objects.select_for_update().get(pk=refund.lot_id)
        pending = account_for(
            advertiser=order.advertiser, kind=LedgerAccount.Kind.REFUND_PENDING
        )
        pg = account_for(
            advertiser=order.advertiser, kind=LedgerAccount.Kind.PG_CLEARING
        )
        mismatch = False
        for result in results:
            existing = ProviderCancel.objects.filter(
                provider=attempt.provider,
                mode=order.mode,
                provider_transaction_id=result.transaction_id,
            ).first()
            if existing:
                if existing.payment_attempt_id != attempt.id or existing.amount != result.amount:
                    raise EnrollmentError("PROVIDER_RESULT_MISMATCH")
                continue
            remaining = refund.requested_amount - refund.settled_amount
            if type(result.amount) is not int or result.amount <= 0 or result.amount > remaining:
                mismatch = True
                lot.frozen = True
                continue
            ledger, _ = post(
                order=order,
                lot=lot,
                business_key=f"refund-settle:{result.transaction_id}",
                kind="refund_settle",
                changes=[(pending, -result.amount), (pg, result.amount)],
            )
            ProviderCancel.objects.create(
                payment_attempt=attempt,
                provider=attempt.provider,
                mode=order.mode,
                provider_transaction_id=result.transaction_id,
                amount=result.amount,
                canceled_at=result.canceled_at,
                ledger_transaction=ledger,
            )
            refund.settled_amount += result.amount
            attempt.refunded_amount += result.amount
            lot.refunded_amount += result.amount
        attempt.save(update_fields=["refunded_amount", "updated_at"])
        lot.save(update_fields=["refunded_amount", "frozen", "updated_at"])
        completed = (
            not mismatch
            and refund.settled_amount == refund.requested_amount
        )
        if completed and lot.frozen:
            completed = False
            mismatch = True
        if completed:
            refund.status = refund.Status.SUCCEEDED
            refund.completed_at = timezone.now()
            order.status = Order.Status.REFUNDED
            order.intake_lock_active = False
            order.terminal_at = timezone.now()
            order.last_error_code = ""
            record_event(
                order,
                "refund_completed",
                summary={"amount": refund.settled_amount},
            )
            operation.state = BillingOperation.State.SUCCEEDED
        else:
            refund.status = refund.Status.MANUAL_REVIEW
            order.status = Order.Status.MANUAL_REVIEW
            order.last_error_code = (
                "PROVIDER_RESULT_MISMATCH" if mismatch else "PARTIAL_REFUND"
            )
            operation.state = BillingOperation.State.MANUAL_REVIEW
        refund.save()
        order.version += 1
        order.last_checked_at = timezone.now()
        order.save()
        operation.lease_token = None
        operation.lease_expires_at = None
        operation.save()
        if completed:
            _finish_attempt_operations(attempt)
        sibling_state = (
            BillingOperation.State.SUCCEEDED
            if completed
            else BillingOperation.State.MANUAL_REVIEW
        )
        attempt.operations.filter(
            kind=BillingOperation.Kind.CANCEL,
            state__in=[
                BillingOperation.State.QUEUED,
                BillingOperation.State.RUNNING,
                BillingOperation.State.RETRY,
            ],
        ).exclude(pk=operation.pk).update(
            state=sibling_state,
            lease_token=None,
            lease_expires_at=None,
        )
        return True


def lookup_payment(attempt):
    provider = get_provider(attempt.provider)
    if attempt.payment_key_hash:
        return provider.lookup_by_payment(
            decrypt_payment_key(attempt.payment_key_ciphertext),
            provider_order_id=attempt.provider_order_id,
            amount=attempt.order.total_amount,
        )
    return provider.lookup_by_order(attempt.provider_order_id, amount=attempt.order.total_amount)


def _validate_cancels(result):
    identifiers = set()
    total = 0
    for cancel in result.cancels:
        if (not cancel.transaction_id or cancel.transaction_id in identifiers
                or type(cancel.amount) is not int or cancel.amount <= 0
                or cancel.canceled_at is None):
            raise EnrollmentError("PROVIDER_RESULT_MISMATCH")
        identifiers.add(cancel.transaction_id)
        total += cancel.amount
    if total > result.total_amount or (
        result.balance_amount is not None and result.balance_amount != result.total_amount - total
    ):
        raise EnrollmentError("PROVIDER_RESULT_MISMATCH")
    if result.status == "CANCELED" and total != result.total_amount:
        raise ProviderError("CANCEL_NOT_CONFIRMED", retryable=True)
    if result.status == "PARTIAL_CANCELED" and not 0 < total < result.total_amount:
        raise EnrollmentError("PROVIDER_RESULT_MISMATCH")


def _may_confirm(operation):
    with transaction.atomic():
        current, order, attempt = _lock_operation(operation)
        if not _owns_lease(current, operation.lease_token):
            return False
        if (current.kind != BillingOperation.Kind.CONFIRM
                or timezone.now() - current.created_at >= timedelta(hours=24)
                or order.status not in {"confirming", "payment_unknown"}
                or order.cancel_requested_at or order.expires_at <= timezone.now()
                or not order.intake_lock_active):
            return False
        # 외부 승인 직전에 현재 계약·계정·파일을 다시 확인한다.
        try:
            preparation, _ = validate_prepared(order.preparation)
            verify_contract_assets(order.contract)
            if (preparation.current_batch_id != order.contract.batch_id
                    or order.advertiser.owner_user.account_profile.status != "ACTIVE"):
                return False
        except (SeedValidityError, EnrollmentError):
            return False
        return True


def _process_confirm(operation, *, lease_token=None):
    attempt = operation.payment_attempt
    try:
        result = lookup_payment(attempt)
    except ProviderError as exc:
        # 조회 실패는 승인 근거가 아니다. 미확인 주문은 정기 대사로 재조회한다.
        if exc.code in {"NOT_FOUND_PAYMENT", "PAYMENT_NOT_FOUND"} and not attempt.payment_key_hash:
            with transaction.atomic():
                current, order, _attempt = _lock_operation(operation)
                if _owns_lease(current, lease_token):
                    current.state = BillingOperation.State.SUCCEEDED
                    current.lease_token = None
                    current.lease_expires_at = None
                    current.save()
                    order.last_checked_at = timezone.now()
                    order.save(update_fields=["last_checked_at", "updated_at"])
            return
        raise
    _validate_result(attempt, result)
    if result.status == "IN_PROGRESS" and _may_confirm(operation):
        result = get_provider(attempt.provider).confirm(
            result.payment_key, attempt.provider_order_id,
            attempt.order.total_amount, operation.idempotency_key,
        )
        _validate_result(attempt, result)
    if result.status in {"DONE", "CANCELED", "PARTIAL_CANCELED"}:
        _validate_result(attempt, result, bind_key=True)
        if result.status != "DONE":
            _validate_cancels(result)
        if _apply_confirmed(operation, result, lease_token=lease_token, force_refund=result.status != "DONE"):
            if result.status != "DONE":
                _apply_cancel_results(operation, result.cancels, lease_token=lease_token)
    elif result.status in {"ABORTED", "EXPIRED"}:
        _apply_failed(operation, result, lease_token=lease_token)
    else:
        raise ProviderError("PAYMENT_NOT_FINAL", uncertain=True, retryable=True)


def _process_cancel(operation, *, lease_token=None):
    attempt = operation.payment_attempt
    result = lookup_payment(attempt)
    _validate_result(attempt, result)
    if result.status in {"CANCELED", "PARTIAL_CANCELED"}:
        _validate_cancels(result)
        # 운영자가 확인한 잔여액 작업은 이미 반영한 취소 이력이 같을 때만 진행한다.
        settled = ProviderCancel.objects.filter(payment_attempt=attempt)
        known = {row.provider_transaction_id: row.amount for row in settled}
        reported = {row.transaction_id: row.amount for row in result.cancels}
        if result.status == "CANCELED" or known != reported:
            _apply_cancel_results(operation, result.cancels, lease_token=lease_token)
            return
    elif result.status != "DONE":
        raise ProviderError("PAYMENT_NOT_FINAL", retryable=True)
    with transaction.atomic():
        current, order, attempt = _lock_operation(operation)
        if not _owns_lease(current, lease_token):
            return
        refund = RefundRequest.objects.select_for_update().get(order=order)
        lot = FundLot.objects.select_for_update().get(pk=refund.lot_id)
        remaining = refund.requested_amount - refund.settled_amount
        if (lot.frozen or refund.status == "manual_review"
                or timezone.now() - current.created_at >= timedelta(days=15)
                or remaining != current.intended_amount or remaining <= 0):
            raise EnrollmentError("REFUND_REVIEW_REQUIRED")
        if result.balance_amount is not None and result.balance_amount != remaining:
            raise EnrollmentError("PROVIDER_RESULT_MISMATCH")
        refund.status = RefundRequest.Status.PROCESSING
        refund.save(update_fields=["status", "updated_at"])
    result = get_provider(attempt.provider).cancel_full(
        decrypt_payment_key(attempt.payment_key_ciphertext),
        "Seed 테스트 참가 전체 취소", operation.idempotency_key,
        amount=remaining, provider_order_id=attempt.provider_order_id,
        total_amount=order.total_amount,
    )
    _validate_result(attempt, result)
    _validate_cancels(result)
    _apply_cancel_results(operation, result.cancels, lease_token=lease_token)


def process_operation(operation):
    lease_token = operation.lease_token
    current = BillingOperation.objects.select_related("payment_attempt__order").get(pk=operation.pk)
    if current.state not in {"queued", "running", "retry"} or not _owns_lease(current, lease_token):
        return
    operation = current
    try:
        if operation.kind in {BillingOperation.Kind.CONFIRM, BillingOperation.Kind.RECONCILE}:
            _process_confirm(operation, lease_token=lease_token)
        else:
            _process_cancel(operation, lease_token=lease_token)
    except ProviderError as exc:
        _retry(operation, exc.code, manual=not exc.retryable, lease_token=lease_token)
    except EnrollmentError as exc:
        _retry(operation, exc.code, manual=True, lease_token=lease_token)
    except Exception:
        # 한 작업의 장애가 다른 주문의 환급 worker를 종료시키지 않는다.
        _retry(operation, "INTERNAL_ERROR", lease_token=lease_token)
    finally:
        if BillingOperation.objects.filter(pk=operation.pk, state="succeeded").exists():
            operation.webhooks.filter(processed_at__isnull=True).update(processed_at=timezone.now())
