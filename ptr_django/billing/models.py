import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone


class PaymentAttempt(models.Model):
    class Status(models.TextChoices):
        CREATED = "created", "생성"
        CONFIRMING = "confirming", "확인 중"
        UNKNOWN = "unknown", "결과 불명확"
        CONFIRMED = "confirmed", "확정"
        FAILED = "failed", "미청구 종결"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.OneToOneField("seed_enrollment.Order", on_delete=models.PROTECT, related_name="payment_attempt")
    provider = models.CharField(max_length=16, default="fake")
    provider_order_id = models.CharField(max_length=64, unique=True)
    payment_key_ciphertext = models.TextField(blank=True)
    payment_key_hash = models.CharField(max_length=64, null=True, blank=True, unique=True)
    status = models.CharField(max_length=16, choices=Status, default=Status.CREATED)
    version = models.PositiveIntegerField(default=1)
    confirmed_amount = models.BigIntegerField(default=0)
    refunded_amount = models.BigIntegerField(default=0)
    provider_status = models.CharField(max_length=32, blank=True)
    provider_mid = models.CharField(max_length=64, blank=True)
    payment_method = models.CharField(max_length=32, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    last_verified_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(confirmed_amount__gte=0), name="billing_confirmed_nonnegative"),
            models.CheckConstraint(condition=Q(refunded_amount__gte=0), name="billing_refunded_nonnegative"),
        ]


class FundLot(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    payment_attempt = models.OneToOneField(PaymentAttempt, on_delete=models.PROTECT, related_name="fund_lot")
    advertiser = models.ForeignKey("accounts.AdvertiserAccount", on_delete=models.PROTECT, related_name="fund_lots")
    mode = models.CharField(max_length=8, default="test")
    currency = models.CharField(max_length=3, default="KRW")
    confirmed_amount = models.BigIntegerField()
    refunded_amount = models.BigIntegerField(default=0)
    frozen = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(confirmed_amount__gte=0), name="billing_lot_confirmed_nonneg"),
            models.CheckConstraint(condition=Q(refunded_amount__gte=0), name="billing_lot_refunded_nonneg"),
        ]


class LedgerAccount(models.Model):
    class Kind(models.TextChoices):
        PG_CLEARING = "pg_clearing", "PG 대응"
        AVAILABLE = "available", "사용 가능"
        RESERVED = "reserved", "참가 예약"
        REFUND_PENDING = "refund_pending", "환급 처리 중"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    advertiser = models.ForeignKey("accounts.AdvertiserAccount", on_delete=models.PROTECT, null=True, blank=True, related_name="ledger_accounts")
    enrollment = models.OneToOneField("seed_enrollment.Enrollment", on_delete=models.PROTECT, null=True, blank=True, related_name="reserved_account")
    mode = models.CharField(max_length=8, default="test")
    currency = models.CharField(max_length=3, default="KRW")
    kind = models.CharField(max_length=24, choices=Kind)
    balance = models.BigIntegerField(default=0)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(kind="pg_clearing") | Q(balance__gte=0), name="billing_user_balance_nonnegative"),
            models.UniqueConstraint(fields=["mode", "currency", "kind"], condition=Q(kind="pg_clearing", advertiser__isnull=True, enrollment__isnull=True), name="billing_pg_account_uniq"),
            models.UniqueConstraint(fields=["advertiser", "mode", "currency", "kind"], condition=Q(enrollment__isnull=True) & ~Q(kind="pg_clearing"), name="billing_owner_account_uniq"),
            models.UniqueConstraint(fields=["enrollment", "mode", "currency", "kind"], condition=Q(kind="reserved"), name="billing_reserved_account_uniq"),
        ]


class LedgerTransaction(models.Model):
    class Kind(models.TextChoices):
        CAPTURE = "capture", "결제 확인"
        RESERVE = "reserve", "참가 예약"
        RELEASE = "release", "예약 해제"
        REFUND_HOLD = "refund_hold", "환급 요청"
        REFUND_SETTLE = "refund_settle", "환급 완료"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    business_key = models.CharField(max_length=160, unique=True)
    kind = models.CharField(max_length=24, choices=Kind)
    order = models.ForeignKey("seed_enrollment.Order", on_delete=models.PROTECT, related_name="ledger_transactions")
    mode = models.CharField(max_length=8, default="test")
    currency = models.CharField(max_length=3, default="KRW")
    posted_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-posted_at", "-id"]


class LedgerEntry(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    transaction = models.ForeignKey(LedgerTransaction, on_delete=models.PROTECT, related_name="entries")
    account = models.ForeignKey(LedgerAccount, on_delete=models.PROTECT, related_name="entries")
    lot = models.ForeignKey(FundLot, on_delete=models.PROTECT, null=True, blank=True, related_name="entries")
    delta = models.BigIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["account", "created_at"], name="billing_entry_account_idx")]
        constraints = [models.CheckConstraint(condition=~Q(delta=0), name="billing_entry_nonzero")]


class RefundRequest(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "대기"
        PROCESSING = "processing", "처리 중"
        UNKNOWN = "unknown", "결과 확인 중"
        SUCCEEDED = "succeeded", "완료"
        MANUAL_REVIEW = "manual_review", "운영 확인 필요"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.OneToOneField("seed_enrollment.Order", on_delete=models.PROTECT, related_name="refund")
    lot = models.ForeignKey(FundLot, on_delete=models.PROTECT, related_name="refunds")
    requested_amount = models.BigIntegerField()
    settled_amount = models.BigIntegerField(default=0)
    status = models.CharField(max_length=24, choices=Status, default=Status.PENDING)
    reason = models.CharField(max_length=64)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="refund_requests")
    requested_at = models.DateTimeField(default=timezone.now)
    completed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(requested_amount__gt=0), name="billing_refund_amount_positive"),
            models.CheckConstraint(condition=Q(settled_amount__gte=0), name="billing_refund_settled_nonneg"),
        ]


class BillingOperation(models.Model):
    class Kind(models.TextChoices):
        CONFIRM = "confirm", "결제 확인"
        CANCEL = "cancel", "전체 취소"
        RECONCILE = "reconcile", "상태 대사"

    class State(models.TextChoices):
        QUEUED = "queued", "대기"
        RUNNING = "running", "실행 중"
        RETRY = "retry", "재시도"
        SUCCEEDED = "succeeded", "완료"
        MANUAL_REVIEW = "manual_review", "운영 확인"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    payment_attempt = models.ForeignKey(PaymentAttempt, on_delete=models.PROTECT, related_name="operations")
    refund = models.ForeignKey(RefundRequest, on_delete=models.PROTECT, null=True, blank=True, related_name="operations")
    kind = models.CharField(max_length=16, choices=Kind)
    sequence = models.PositiveIntegerField()
    idempotency_key = models.UUIDField(default=uuid.uuid4, unique=True)
    request_hash = models.CharField(max_length=64)
    intended_amount = models.BigIntegerField(null=True, blank=True)
    state = models.CharField(max_length=24, choices=State, default=State.QUEUED)
    attempts = models.PositiveIntegerField(default=0)
    next_run_at = models.DateTimeField(default=timezone.now)
    lease_token = models.UUIDField(null=True, blank=True)
    lease_expires_at = models.DateTimeField(null=True, blank=True)
    last_error_code = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [models.Index(fields=["state", "next_run_at"], name="billing_operation_due_idx")]
        constraints = [models.UniqueConstraint(fields=["payment_attempt", "kind", "sequence"], name="billing_operation_sequence_uniq")]


class ProviderCancel(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    payment_attempt = models.ForeignKey(PaymentAttempt, on_delete=models.PROTECT, related_name="provider_cancels")
    provider = models.CharField(max_length=16)
    mode = models.CharField(max_length=8, default="test")
    provider_transaction_id = models.CharField(max_length=200)
    amount = models.BigIntegerField()
    canceled_at = models.DateTimeField()
    verified_at = models.DateTimeField(default=timezone.now)
    ledger_transaction = models.OneToOneField(LedgerTransaction, on_delete=models.PROTECT, related_name="provider_cancel")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["provider", "mode", "provider_transaction_id"], name="billing_provider_cancel_uniq")]


class BillingWebhookInbox(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    dedupe_hash = models.CharField(max_length=64, unique=True)
    provider = models.CharField(max_length=16)
    mode = models.CharField(max_length=8, default="test")
    event_type = models.CharField(max_length=64)
    payment_key_hash = models.CharField(max_length=64, blank=True)
    order_id = models.CharField(max_length=64, blank=True)
    provider_status = models.CharField(max_length=32, blank=True)
    transaction_key = models.CharField(max_length=200, blank=True)
    body_hash = models.CharField(max_length=64)
    received_at = models.DateTimeField(default=timezone.now)
    processed_at = models.DateTimeField(null=True, blank=True)
    operation = models.ForeignKey(BillingOperation, on_delete=models.SET_NULL, null=True, blank=True, related_name="webhooks")

    class Meta:
        indexes = [models.Index(fields=["processed_at", "received_at"], name="billing_webhook_pending_idx")]


class BillingWorkerHeartbeat(models.Model):
    name = models.CharField(max_length=32, primary_key=True)
    last_seen_at = models.DateTimeField(default=timezone.now)
