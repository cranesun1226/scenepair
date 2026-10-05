"""계정·지갑을 고정 순서로 잠그며 외부 HTTP 호출은 트랜잭션 밖에서 수행한다."""

import time
import uuid
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from . import toss
from .access import locked_wallet_for, require_writes
from .errors import BillingError
from .models import CreditEntry, PaymentOrder, Refund, SearchLimit, Wallet, WebhookNotice


def request_key(value):
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        raise ValidationError("요청 키를 확인해 주세요.") from None


def quantity(value, maximum=1000):
    if type(value) is not int or not 1 <= value <= maximum:
        raise ValidationError(f"크레딧 수량을 1~{maximum}개로 입력해 주세요.")
    return value


def entry(wallet, kind, delta=0, reserved_delta=0, **links):
    wallet.balance += delta
    wallet.reserved += reserved_delta
    if wallet.balance < 0 or wallet.reserved < 0:
        raise BillingError("LEDGER_MISMATCH", "잔액 확인이 필요합니다.", 503)
    wallet.save(update_fields=["balance", "reserved", "updated_at"])
    return CreditEntry.objects.create(
        wallet=wallet,
        kind=kind,
        delta=delta,
        reserved_delta=reserved_delta,
        balance_after=wallet.balance,
        reserved_after=wallet.reserved,
        **links,
    )


def available(wallet):
    if wallet.review_required:
        raise BillingError("WALLET_REVIEW", "결제 내역을 확인 중입니다.", 409)


@transaction.atomic
def create_order(business, data):
    require_writes()
    wallet = locked_wallet_for(business)
    available(wallet)
    qty, key = quantity(data.get("quantity")), request_key(data.get("client_key"))
    old = PaymentOrder.objects.filter(wallet=wallet, client_key=key).first()
    if old:
        if old.quantity != qty:
            raise ValidationError("같은 요청 키의 수량을 변경할 수 없습니다.")
        return old
    from compliance.content import DOCUMENTS
    from compliance.services import require_business_legal, validate_purchase

    require_business_legal(business)
    validate_purchase(data.get("purchase"))
    order, created = PaymentOrder.objects.get_or_create(
        wallet=wallet,
        client_key=key,
        defaults={
            "quantity": qty,
            "amount": qty * 1000,
            "next_check_at": timezone.now() + timedelta(minutes=1),
            "purchase_version": DOCUMENTS["purchase"]["version"],
            "purchase_hash": DOCUMENTS["purchase"]["hash"],
            "terms_version": DOCUMENTS["terms"]["version"],
            "terms_hash": DOCUMENTS["terms"]["hash"],
        },
    )
    if not created and order.quantity != qty:
        raise ValidationError("같은 요청 키의 수량을 변경할 수 없습니다.")
    return order


def review(wallet, order, code):
    wallet.review_required = True
    wallet.save(update_fields=["review_required", "updated_at"])
    order.status, order.error_code, order.next_check_at = PaymentOrder.Status.REVIEW, code, None
    order.save(update_fields=["status", "error_code", "next_check_at"])


@transaction.atomic
def apply_payment(order_id, data, *, observed_refunded_amount=None):
    wallet_id = PaymentOrder.objects.values_list("wallet_id", flat=True).get(pk=order_id)
    wallet = Wallet.objects.select_for_update().get(pk=wallet_id)
    order = PaymentOrder.objects.select_for_update().get(pk=order_id)
    try:
        key, canceled = toss.validate(order, data)
    except toss.ProviderFailure as exc:
        if (
            exc.code == "CANCEL_UNCONFIRMED"
            and Refund.objects.filter(order=order, status=Refund.Status.PENDING).exists()
        ):
            order.error_code, order.next_check_at = exc.code, timezone.now() + timedelta(minutes=1)
            order.save(update_fields=["error_code", "next_check_at"])
            return order
        review(wallet, order, exc.code)
        return order
    paid = CreditEntry.objects.filter(order=order, kind=CreditEntry.Kind.TOPUP).exists()
    if paid:
        receipt = toss.safe_receipt_url(data)
        if receipt and order.receipt_url != receipt:
            order.receipt_url = receipt
            order.save(update_fields=["receipt_url"])
        pending = Refund.objects.filter(order=order, status=Refund.Status.PENDING).first()
        expected = order.refunded_amount - order.manual_refunded_amount
        if (
            observed_refunded_amount is not None
            and observed_refunded_amount < expected
            and canceled < expected
        ):
            # 외부 조회 중 다른 요청이 환불을 확정할 수 있다. 더 오래된
            # 응답은 이미 검증한 취소 금액을 되돌리거나 지갑을 동결하지 않는다.
            order.next_check_at = timezone.now() + timedelta(minutes=1)
            order.save(update_fields=["next_check_at"])
            return order
        if canceled != expected and (not pending or canceled != expected + pending.amount):
            review(wallet, order, "EXTERNAL_CANCEL_MISMATCH")
        elif order.status != PaymentOrder.Status.REVIEW:
            order.next_check_at = (
                timezone.now() + timedelta(days=1)
                if order.status == PaymentOrder.Status.PAID
                else None
            )
            order.error_code = ""
            order.save(update_fields=["next_check_at", "error_code"])
        return order
    # 부분취소 또는 미승인 응답으로 새 크레딧을 적립하지 않는다.
    if data.get("status") != "DONE" or canceled:
        if data.get("status") in {"CANCELED", "PARTIAL_CANCELED"}:
            review(wallet, order, "CANCEL_BEFORE_TOPUP")
        elif data.get("status") in {"ABORTED", "EXPIRED"}:
            order.status, order.next_check_at = PaymentOrder.Status.FAILED, None
            order.save(update_fields=["status", "next_check_at"])
        else:
            order.next_check_at = timezone.now() + timedelta(minutes=1)
            order.save(update_fields=["next_check_at"])
        return order
    # 제공자 키가 다른 주문에 재사용되면 DB 고유 제약 전에도 명시적으로 검토한다.
    hashed = toss.key_hash(key)
    if PaymentOrder.objects.exclude(pk=order.pk).filter(payment_key_hash=hashed).exists():
        review(wallet, order, "PAYMENT_KEY_REUSED")
        return order
    order.payment_key_encrypted, order.payment_key_hash = toss.encrypt(key), hashed
    order.status, order.remaining, order.paid_at = (
        PaymentOrder.Status.PAID,
        order.quantity,
        timezone.now(),
    )
    from .toss import safe_receipt_url

    order.receipt_url = safe_receipt_url(data)
    order.next_check_at, order.error_code = timezone.now() + timedelta(days=1), ""
    order.save()
    entry(wallet, CreditEntry.Kind.TOPUP, order.quantity, order=order)
    return order


def has_purchase_evidence(order):
    """주문 생성 때 기록한 구매·약관 문서가 현재 또는 보존된 공개본과 일치한다."""
    from compliance.content import DOCUMENTS
    from compliance.models import LegalDocumentRevision

    for document in ("purchase", "terms"):
        version, content_hash = (
            getattr(order, document + "_version"),
            getattr(order, document + "_hash"),
        )
        if not version or not content_hash:
            return False
        current = DOCUMENTS[document]
        if version == current["version"] and content_hash == current["hash"]:
            continue
        if not LegalDocumentRevision.objects.filter(
            document=document, version=version, content_hash=content_hash
        ).exists():
            return False
    return True


def confirm_order(business, order_id, key, amount):
    order = PaymentOrder.objects.get(pk=order_id, wallet__business=business)
    if type(amount) is not int or amount != order.amount or not toss.valid_key(key):
        raise ValidationError("결제 금액과 주문 정보를 확인해 주세요.")
    with transaction.atomic():
        wallet = locked_wallet_for(business)
        order = PaymentOrder.objects.select_for_update().get(pk=order.pk)
        if order.payment_key_hash and order.payment_key_hash != toss.key_hash(key):
            raise ValidationError("결제 키가 주문과 일치하지 않습니다.")
        if CreditEntry.objects.filter(order=order, kind=CreditEntry.Kind.TOPUP).exists():
            return order
        available(wallet)
        recovery_only = not has_purchase_evidence(order)
        if recovery_only:
            if not (
                order.payment_key_hash
                or order.payment_key_encrypted
                or order.paid_at
                or order.status in {PaymentOrder.Status.PAID, PaymentOrder.Status.CANCELED}
            ):
                raise BillingError(
                    "PURCHASE_CONFIRMATION_REQUIRED",
                    "가입과 구매 확인 후 새 주문으로 진행해 주세요.",
                    403,
                )
            # 구형 주문의 승인 시도·결제 기록은 조회로만 복구한다. 새 키를
            # 저장하거나 POST 승인을 재시도해 빠진 구매 확인을 대신하지 않는다.
        else:
            # 실제 구매 확인을 거친 주문은 가입 보완·긴급 중지 중에도 마무리한다.
            order.payment_key_encrypted, order.payment_key_hash = (
                toss.encrypt(key),
                toss.key_hash(key),
            )
            order.status, order.next_check_at = (
                PaymentOrder.Status.CONFIRMING,
                timezone.now() + timedelta(minutes=1),
            )
            order.save()
        observed_refunded_amount = order.refunded_amount - order.manual_refunded_amount
    if recovery_only:
        return recover_order(order.pk)
    try:
        response = toss.confirm(order, key)
    except toss.ProviderFailure:
        # 승인 응답 유실·중복 승인도 GET으로 실제 상태를 확인한다.
        return recover_order(order.pk)
    return apply_payment(order.pk, response, observed_refunded_amount=observed_refunded_amount)


def recover_order(order_id):
    order = PaymentOrder.objects.get(pk=order_id)
    try:
        data = toss.lookup(order)
    except toss.ProviderFailure as exc:
        with transaction.atomic():
            Wallet.objects.select_for_update().get(pk=order.wallet_id)
            order = PaymentOrder.objects.select_for_update().get(pk=order.pk)
            order.attempts += 1
            order.error_code = exc.code
            # 브라우저 이탈 주문은 제공자에 없을 수 있다. 하루 동안 복구 가능하게 둔다.
            expired = (
                order.created_at < timezone.now() - timedelta(days=1) and not order.payment_key_hash
            )
            order.next_check_at = (
                None
                if expired
                else timezone.now() + timedelta(minutes=min(60, 2 ** min(order.attempts, 6)))
            )
            if expired:
                order.status = PaymentOrder.Status.FAILED
            order.save(update_fields=["attempts", "error_code", "next_check_at", "status"])
        return order
    recovered = apply_payment(
        order.pk,
        data,
        observed_refunded_amount=order.refunded_amount - order.manual_refunded_amount,
    )
    WebhookNotice.objects.filter(order=recovered, processed_at__isnull=True).update(
        processed_at=timezone.now()
    )
    return recovered


@transaction.atomic
def reserve_refund(business, order_id, data):
    from django.conf import settings

    if settings.TOSS_MODE == "off":
        raise BillingError("PAYMENT_UNAVAILABLE", "환불 연결을 확인 중입니다.", 503)
    order = PaymentOrder.objects.get(pk=order_id, wallet__business=business)
    wallet = locked_wallet_for(business)
    order = PaymentOrder.objects.select_for_update().get(pk=order.pk)
    key, qty = request_key(data.get("client_key")), quantity(data.get("quantity"))
    old = Refund.objects.filter(order=order, client_key=key).first()
    if old:
        if old.quantity != qty:
            raise ValidationError("같은 요청 키의 수량을 변경할 수 없습니다.")
        return old
    available(wallet)
    if order.status != PaymentOrder.Status.PAID or order.remaining < qty or wallet.balance < qty:
        raise BillingError("REFUND_UNAVAILABLE", "이 주문의 미사용 크레딧만 환불할 수 있습니다.")
    if order.refunded_amount + (order.reserved + qty) * 1000 > order.amount:
        raise BillingError("REFUND_UNAVAILABLE", "원결제 금액을 초과할 수 없습니다.")
    if Refund.objects.filter(order=order, status=Refund.Status.PENDING).exists():
        raise BillingError("REFUND_PENDING", "진행 중인 환불이 있습니다.")
    refund = Refund.objects.create(
        order=order,
        client_key=key,
        quantity=qty,
        amount=qty * 1000,
        next_check_at=timezone.now() + timedelta(minutes=1),
    )
    order.remaining -= qty
    order.reserved += qty
    order.save(update_fields=["remaining", "reserved"])
    entry(wallet, CreditEntry.Kind.REFUND_HOLD, -qty, qty, order=order, refund=refund)
    return refund


@transaction.atomic
def finish_refund(refund_id, data, *, failure_code=""):
    refund = Refund.objects.select_related("order").get(pk=refund_id)
    wallet = Wallet.objects.select_for_update().get(pk=refund.order.wallet_id)
    order = PaymentOrder.objects.select_for_update().get(pk=refund.order_id)
    refund = Refund.objects.select_for_update().get(pk=refund_id)
    if refund.status != Refund.Status.PENDING or refund.manual:
        return refund
    try:
        _, canceled = toss.validate(order, data)
    except toss.ProviderFailure as exc:
        if exc.code == "CANCEL_UNCONFIRMED":
            refund.error_code, refund.next_check_at = (
                exc.code,
                timezone.now() + timedelta(minutes=1),
            )
            refund.save(update_fields=["error_code", "next_check_at"])
            return refund
        review(wallet, order, exc.code)
        refund.status, refund.error_code = Refund.Status.REVIEW, exc.code
        refund.save(update_fields=["status", "error_code"])
        return refund
    expected = order.refunded_amount - order.manual_refunded_amount
    if canceled == expected + refund.amount and data.get("status") in {
        "CANCELED",
        "PARTIAL_CANCELED",
    }:
        order.reserved -= refund.quantity
        order.refunded_amount = canceled + order.manual_refunded_amount
        order.status = (
            PaymentOrder.Status.CANCELED
            if order.refunded_amount == order.amount
            else PaymentOrder.Status.PAID
        )
        order.save(update_fields=["reserved", "refunded_amount", "status"])
        entry(
            wallet,
            CreditEntry.Kind.REFUND_DONE,
            reserved_delta=-refund.quantity,
            order=order,
            refund=refund,
        )
        refund.status, refund.completed_at, refund.next_check_at = (
            Refund.Status.DONE,
            timezone.now(),
            None,
        )
        refund.save()
    elif (
        failure_code in toss.REFUND_REJECTIONS
        and canceled == expected
        and data.get("status") in {"DONE", "PARTIAL_CANCELED"}
    ):
        # 취소의 확정 거절 뒤 서버 조회까지 같은 취소 금액을 확인했을 때만
        # 예약을 해제한다. 타임아웃·불확실한 응답에서는 이 경로를 호출하지 않는다.
        order.reserved -= refund.quantity
        order.remaining += refund.quantity
        order.save(update_fields=["reserved", "remaining"])
        entry(
            wallet,
            CreditEntry.Kind.REFUND_RELEASE,
            refund.quantity,
            -refund.quantity,
            order=order,
            refund=refund,
        )
        refund.status, refund.error_code, refund.next_check_at = (
            Refund.Status.FAILED,
            failure_code,
            None,
        )
        refund.save(update_fields=["status", "error_code", "next_check_at"])
    elif canceled != expected:
        review(wallet, order, "EXTERNAL_CANCEL_MISMATCH")
        refund.status, refund.error_code = Refund.Status.REVIEW, "EXTERNAL_CANCEL_MISMATCH"
        refund.save(update_fields=["status", "error_code"])
    return refund


def process_refund(refund_id):
    refund = Refund.objects.select_related("order").get(pk=refund_id)
    if refund.status != Refund.Status.PENDING or refund.manual:
        return refund
    try:
        # 복구 시 먼저 조회하여 취소 응답이 유실된 경우 재취소하지 않는다.
        data = toss.lookup(refund.order)
        _, canceled = toss.validate(refund.order, data)
        if canceled == refund.order.refunded_amount - refund.order.manual_refunded_amount:
            try:
                data = toss.cancel(refund.order, refund)
            except toss.ProviderFailure as exc:
                if exc.uncertain or exc.code not in toss.REFUND_REJECTIONS:
                    raise
                # 거절 응답만으로 잔액을 돌려주지 않는다. 실제 결제를 재조회한다.
                return finish_refund(refund.pk, toss.lookup(refund.order), failure_code=exc.code)
        return finish_refund(refund.pk, data)
    except toss.ProviderFailure as exc:
        # 확정 실패도 조회 복구까지 예약을 유지한다. 임의 예약 해제 금지.
        Refund.objects.filter(pk=refund.pk, status=Refund.Status.PENDING).update(
            error_code=exc.code,
            next_check_at=timezone.now() + timedelta(minutes=5),
            attempts=refund.attempts + 1,
        )
        return Refund.objects.get(pk=refund.pk)


def reconcile():
    from django.conf import settings
    from django.core.cache import cache

    from .audit import audit_wallet

    if settings.TOSS_MODE == "off":
        return
    now = timezone.now()
    deadline = time.monotonic() + 60
    orders = (
        PaymentOrder.objects.filter(next_check_at__lte=now)
        .order_by("next_check_at")
        .values_list("next_check_at", "pk")[:50]
    )
    refunds = (
        Refund.objects.filter(status=Refund.Status.PENDING, next_check_at__lte=now)
        .order_by("next_check_at")
        .values_list("next_check_at", "pk")[:50]
    )
    due = [(at, "order", pk) for at, pk in orders] + [(at, "refund", pk) for at, pk in refunds]
    # 두 종류를 오래된 예약 순서로 처리한다. 제공자 장애에서 HTTP 타임아웃이
    # 누적되어 같은 워커의 알림·만료 처리를 수십 분씩 막지 않게 한다.
    for _, kind, pk in sorted(due):
        if time.monotonic() >= deadline:
            break
        (recover_order if kind == "order" else process_refund)(pk)
    if cache.add("billing-ledger-audit", True, timeout=3600):
        for wallet_id in Wallet.objects.values_list("pk", flat=True).iterator():
            audit_wallet(wallet_id)
        SearchLimit.objects.filter(window__lt=now - timedelta(days=1)).delete()
