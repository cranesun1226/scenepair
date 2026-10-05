import uuid

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q


class Wallet(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    business = models.OneToOneField(
        "matching.BusinessAccount", on_delete=models.PROTECT, related_name="credit_wallet"
    )
    balance = models.PositiveIntegerField(default=0)
    reserved = models.PositiveIntegerField(default=0)
    review_required = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.business} · {self.balance}크레딧"

    class Meta:
        verbose_name = "광고주 크레딧 지갑"
        verbose_name_plural = verbose_name


class PaymentOrder(models.Model):
    class Status(models.TextChoices):
        CREATED = "CREATED", "결제 대기"
        CONFIRMING = "CONFIRMING", "결과 확인 중"
        PAID = "PAID", "충전 완료"
        FAILED = "FAILED", "결제 실패"
        CANCELED = "CANCELED", "전액 환불"
        REVIEW = "REVIEW", "운영 확인"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    wallet = models.ForeignKey(Wallet, on_delete=models.PROTECT, related_name="orders")
    client_key = models.UUIDField()
    quantity = models.PositiveIntegerField()
    amount = models.PositiveIntegerField()
    remaining = models.PositiveIntegerField(default=0)
    reserved = models.PositiveIntegerField(default=0)
    refunded_amount = models.PositiveIntegerField(default=0)
    manual_refunded_amount = models.PositiveIntegerField(default=0, db_default=0)
    purchase_version = models.CharField(max_length=32, blank=True, db_default="")
    purchase_hash = models.CharField(max_length=64, blank=True, db_default="")
    terms_version = models.CharField(max_length=32, blank=True, db_default="")
    terms_hash = models.CharField(max_length=64, blank=True, db_default="")
    status = models.CharField(max_length=16, choices=Status, default=Status.CREATED)
    # 제공자 키는 API 응답·Admin·로그에 포함하지 않는다.
    payment_key_encrypted = models.TextField(blank=True, editable=False)
    payment_key_hash = models.CharField(max_length=64, blank=True, editable=False)
    receipt_url = models.URLField(max_length=1000, blank=True)
    error_code = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    next_check_at = models.DateTimeField(null=True, blank=True, db_index=True)
    attempts = models.PositiveIntegerField(default=0)

    class Meta:
        verbose_name = "크레딧 충전 주문"
        verbose_name_plural = verbose_name
        constraints = [
            models.UniqueConstraint(fields=["wallet", "client_key"], name="credit_order_request"),
            models.UniqueConstraint(
                fields=["payment_key_hash"],
                condition=~Q(payment_key_hash=""),
                name="credit_payment_key",
            ),
            models.CheckConstraint(
                condition=Q(quantity__gte=1, quantity__lte=1000), name="credit_order_quantity"
            ),
            models.CheckConstraint(
                condition=Q(amount=F("quantity") * 1000), name="credit_order_amount"
            ),
            models.CheckConstraint(
                condition=Q(remaining__lte=F("quantity") - F("reserved")),
                name="credit_order_remaining",
            ),
            models.CheckConstraint(
                condition=Q(refunded_amount__lte=F("amount")), name="credit_order_refunded"
            ),
            models.CheckConstraint(
                condition=Q(manual_refunded_amount__lte=F("refunded_amount")),
                name="credit_manual_refunded",
            ),
        ]
        indexes = [models.Index(fields=["wallet", "paid_at", "id"], name="credit_order_fifo")]

    def __str__(self):
        return f"{self.id} · {self.quantity}크레딧"


class ChannelAccess(models.Model):
    wallet = models.ForeignKey(Wallet, on_delete=models.PROTECT, related_name="channel_accesses")
    channel = models.ForeignKey(
        "creators.Channel", on_delete=models.CASCADE, related_name="credit_accesses"
    )
    expires_at = models.DateTimeField(db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "채널 유료 열람"
        verbose_name_plural = verbose_name
        constraints = [
            models.UniqueConstraint(fields=["wallet", "channel"], name="credit_channel_access")
        ]


class UnlockQuote(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    wallet = models.ForeignKey(Wallet, on_delete=models.PROTECT, related_name="quotes")
    client_key = models.UUIDField()
    # 채널 UUID·대표 유형·공개 보수·차감 여부만 저장한다. 분석 원문은 담지 않는다.
    selection = models.JSONField(default=list)
    filters = models.JSONField(default=dict)
    required_credits = models.PositiveIntegerField()
    advertising_total = models.PositiveBigIntegerField(default=0)
    expires_at = models.DateTimeField(db_index=True)
    consumed_at = models.DateTimeField(null=True, blank=True)
    result = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "채널 해제 견적"
        verbose_name_plural = verbose_name
        constraints = [
            models.UniqueConstraint(fields=["wallet", "client_key"], name="credit_quote_request")
        ]


class Refund(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "환불 확인 중"
        DONE = "DONE", "환불 완료"
        FAILED = "FAILED", "환불 실패"
        REVIEW = "REVIEW", "운영 확인"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.ForeignKey(PaymentOrder, on_delete=models.PROTECT, related_name="refunds")
    client_key = models.UUIDField()
    quantity = models.PositiveIntegerField()
    amount = models.PositiveIntegerField()
    status = models.CharField(max_length=16, choices=Status, default=Status.PENDING)
    error_code = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    next_check_at = models.DateTimeField(null=True, blank=True, db_index=True)
    attempts = models.PositiveIntegerField(default=0)
    manual = models.BooleanField(default=False, db_default=False)
    manual_reference = models.CharField(max_length=120, blank=True, db_default="")
    manual_source = models.OneToOneField(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="manual_replacement"
    )

    class Meta:
        verbose_name = "미사용 크레딧 환불"
        verbose_name_plural = verbose_name
        constraints = [
            models.UniqueConstraint(fields=["order", "client_key"], name="credit_refund_request"),
            models.UniqueConstraint(
                fields=["order"], condition=Q(status="PENDING"), name="credit_pending_refund"
            ),
            models.CheckConstraint(condition=Q(quantity__gte=1), name="credit_refund_quantity"),
            models.CheckConstraint(
                condition=Q(amount=F("quantity") * 1000), name="credit_refund_amount"
            ),
            models.UniqueConstraint(
                fields=["manual_reference"],
                condition=~Q(manual_reference=""),
                name="credit_manual_reference",
            ),
        ]


class AppendOnlyQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError("크레딧 원장은 수정할 수 없습니다.")

    def delete(self):
        raise ValidationError("크레딧 원장은 삭제할 수 없습니다.")


class CreditEntry(models.Model):
    class Kind(models.TextChoices):
        TOPUP = "TOPUP", "충전"
        UNLOCK = "UNLOCK", "채널 해제"
        REFUND_HOLD = "REFUND_HOLD", "환불 예약"
        REFUND_DONE = "REFUND_DONE", "환불 완료"
        REFUND_RELEASE = "REFUND_RELEASE", "환불 예약 해제"
        COMPENSATION = "COMPENSATION", "법정·예외 반환 보상"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    wallet = models.ForeignKey(Wallet, on_delete=models.PROTECT, related_name="entries")
    kind = models.CharField(max_length=20, choices=Kind)
    delta = models.IntegerField()
    reserved_delta = models.IntegerField(default=0)
    balance_after = models.PositiveIntegerField()
    reserved_after = models.PositiveIntegerField(default=0)
    order = models.ForeignKey(PaymentOrder, null=True, on_delete=models.PROTECT)
    quote = models.ForeignKey(UnlockQuote, null=True, on_delete=models.PROTECT)
    refund = models.ForeignKey(Refund, null=True, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    objects = AppendOnlyQuerySet.as_manager()

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("크레딧 원장은 수정할 수 없습니다.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("크레딧 원장은 삭제할 수 없습니다.")

    class Meta:
        verbose_name = "크레딧 원장"
        verbose_name_plural = verbose_name
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["order"], condition=Q(kind="TOPUP"), name="credit_order_topup_once"
            ),
            models.UniqueConstraint(
                fields=["quote"], condition=Q(kind="UNLOCK"), name="credit_quote_spend_once"
            ),
            models.UniqueConstraint(
                fields=["refund", "kind"],
                condition=Q(refund__isnull=False),
                name="credit_refund_entry_once",
            ),
        ]


class CreditAllocation(models.Model):
    entry = models.ForeignKey(CreditEntry, on_delete=models.PROTECT, related_name="allocations")
    order = models.ForeignKey(PaymentOrder, on_delete=models.PROTECT, related_name="allocations")
    quantity = models.PositiveIntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["entry", "order"], name="credit_spend_lot"),
            models.CheckConstraint(condition=Q(quantity__gte=1), name="credit_allocation_positive"),
        ]


class WebhookNotice(models.Model):
    event_key = models.CharField(primary_key=True, max_length=64)
    order = models.ForeignKey(PaymentOrder, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True)


class SearchLimit(models.Model):
    key = models.CharField(primary_key=True, max_length=64)
    window = models.DateTimeField(db_index=True)
    count = models.PositiveIntegerField(default=0)
