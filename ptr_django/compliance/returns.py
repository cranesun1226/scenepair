"""원장 수정 없이 한 공급 건의 반환을 보상하고 환불 예약과 묶는다."""

import uuid

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from billing import toss
from billing.access import locked_wallet_for
from billing.models import ChannelAccess, CreditEntry, PaymentOrder, Refund
from billing.services import entry, reserve_refund

from .models import SupplyPurchase, SupplyReturn, SupportCase


@transaction.atomic
def return_supply(case, actor):
    if (
        case.kind != SupportCase.Kind.BILLING
        or not case.supply_id
        or not case.resolution.strip()
        or not case.external_reference.strip()
    ):
        raise ValidationError("원공급·법정 반환 사유·검토 근거를 기록해 주세요.")
    supply = SupplyPurchase.objects.select_related("order__wallet__business").get(pk=case.supply_id)
    business = supply.order.wallet.business
    wallet = locked_wallet_for(business)
    supply = SupplyPurchase.objects.select_for_update().get(pk=supply.pk)
    if case.user_id != business.user_id:
        raise ValidationError("요청자와 구매자가 일치해야 합니다.")
    old = SupplyReturn.objects.filter(supply=supply).first()
    if old:
        return old.refund
    order = PaymentOrder.objects.select_for_update().get(pk=supply.order_id)
    if (
        order.status != PaymentOrder.Status.PAID
        or order.refunded_amount + (order.remaining + order.reserved + 1) * 1000 > order.amount
    ):
        raise ValidationError("원결제 상태·기존 반환 내역을 확인해 주세요.")
    if Refund.objects.filter(
        order=order, status__in=[Refund.Status.PENDING, Refund.Status.REVIEW]
    ).exists():
        raise ValidationError("진행 중인 환불을 먼저 확인해 주세요.")
    order.remaining += 1
    order.save(update_fields=["remaining"])
    compensation = entry(wallet, CreditEntry.Kind.COMPENSATION, 1, order=order, quote=supply.quote)
    refund = reserve_refund(business, order.pk, {"client_key": str(uuid.uuid4()), "quantity": 1})
    SupplyReturn.objects.create(
        supply=supply, case=case, entry=compensation, refund=refund, approved_by=actor
    )
    # 나중에 구매한 이용권을 취소하지 않는다.
    ChannelAccess.objects.filter(
        wallet=wallet, channel_id=supply.channel_id, expires_at=supply.expires_at
    ).update(expires_at=timezone.now())
    case.refund = refund
    case.save(update_fields=["refund"])
    return refund


def prepare_manual(case):
    """PG 확정 거절+재조회 뒤 수동 지급 전 잔액을 다시 예약한다."""
    if not case.refund_id or not case.external_reference.strip() or not case.resolution.strip():
        raise ValidationError("환불·PG 취소 불가 근거·수동 처리 계획을 기록해 주세요.")
    previous = Refund.objects.select_related("order__wallet__business").get(pk=case.refund_id)
    if case.user_id != previous.order.wallet.business.user_id:
        raise ValidationError("요청자와 주문 소유자를 확인해 주세요.")
    if previous.manual:
        return previous
    existing = Refund.objects.filter(manual_source=previous).first()
    if existing:
        case.refund = existing
        case.save(update_fields=["refund"])
        return existing
    if previous.status != Refund.Status.FAILED or previous.error_code not in toss.REFUND_REJECTIONS:
        raise ValidationError("PG 취소의 확정 거절과 재조회가 완료된 건만 이관할 수 있습니다.")
    data = toss.lookup(previous.order)  # HTTP는 지갑 잠금 밖에서 실행한다.
    with transaction.atomic():
        locked_wallet_for(previous.order.wallet.business)
        previous = Refund.objects.select_for_update().get(pk=previous.pk)
        existing = Refund.objects.filter(manual_source=previous).first()
        if existing:
            case.refund = existing
            case.save(update_fields=["refund"])
            return existing
        if (
            previous.status != Refund.Status.FAILED
            or previous.error_code not in toss.REFUND_REJECTIONS
        ):
            raise ValidationError("원환불 처리 상태가 바뀌었습니다. 다시 확인해 주세요.")
        order = PaymentOrder.objects.select_for_update().get(pk=previous.order_id)
        _, canceled = toss.validate(order, data)
        if canceled != order.refunded_amount - order.manual_refunded_amount:
            raise ValidationError("PG 취소 내역을 먼저 대사해 주세요.")
        available = reserve_refund(
            order.wallet.business,
            order.pk,
            {"client_key": str(case.pk), "quantity": previous.quantity},
        )
        available.manual, available.next_check_at, available.manual_source = True, None, previous
        available.save(update_fields=["manual", "next_check_at", "manual_source"])
        case.refund = available
        case.save(update_fields=["refund"])
        return available


def complete_manual(case):
    """운영자가 실제 지급한 뒤 지급 증빙 참조를 남긴다. 서버가 송금하지 않는다."""
    if not case.refund_id or not case.external_reference.strip() or not case.resolution.strip():
        raise ValidationError("실제 지급 증빙과 처리 결과를 기록해 주세요.")
    refund = Refund.objects.select_related("order__wallet__business").get(pk=case.refund_id)
    data = toss.lookup(refund.order)
    with transaction.atomic():
        business = refund.order.wallet.business
        wallet = locked_wallet_for(business)
        order = PaymentOrder.objects.select_for_update().get(pk=refund.order_id)
        refund = Refund.objects.select_for_update().get(pk=refund.pk)
        if refund.status == Refund.Status.DONE:
            return refund
        if (
            case.user_id != business.user_id
            or not refund.manual
            or refund.status != Refund.Status.PENDING
        ):
            raise ValidationError("예약된 수동 환불과 주문 소유자를 확인해 주세요.")
        _, canceled = toss.validate(order, data)
        if (
            canceled != order.refunded_amount - order.manual_refunded_amount
            or order.refunded_amount + refund.amount > order.amount
        ):
            raise ValidationError("외부 취소 또는 원결제 초과가 있어 대사가 필요합니다.")
        order.reserved -= refund.quantity
        order.manual_refunded_amount += refund.amount
        order.refunded_amount += refund.amount
        order.status = (
            PaymentOrder.Status.CANCELED
            if order.refunded_amount == order.amount
            else PaymentOrder.Status.PAID
        )
        order.save(
            update_fields=["reserved", "manual_refunded_amount", "refunded_amount", "status"]
        )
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
        refund.manual_reference = case.external_reference
        refund.save()
        return refund
