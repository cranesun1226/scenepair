import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone


class EnrollmentQuote(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    advertiser = models.ForeignKey("accounts.AdvertiserAccount", on_delete=models.PROTECT, related_name="enrollment_quotes")
    preparation = models.ForeignKey("seed_preparation.SeedPreparation", on_delete=models.PROTECT, related_name="enrollment_quotes")
    batch = models.ForeignKey("seed_preparation.SeedApprovalBatch", on_delete=models.PROTECT, related_name="enrollment_quotes")
    preparation_version = models.PositiveIntegerField()
    snapshot = models.JSONField(default=dict)
    hash = models.CharField(max_length=64)
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [models.Index(fields=["advertiser", "expires_at"], name="seed_quote_owner_expiry_idx")]


class EnrollmentContract(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    advertiser = models.ForeignKey("accounts.AdvertiserAccount", on_delete=models.PROTECT, related_name="enrollment_contracts")
    preparation = models.ForeignKey("seed_preparation.SeedPreparation", on_delete=models.PROTECT, related_name="enrollment_contracts")
    batch = models.ForeignKey("seed_preparation.SeedApprovalBatch", on_delete=models.PROTECT, related_name="enrollment_contracts")
    quote = models.OneToOneField(EnrollmentQuote, on_delete=models.PROTECT, related_name="contract")
    snapshot = models.JSONField(default=dict)
    hash = models.CharField(max_length=64)
    accepted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="enrollment_contracts")
    accepted_at = models.DateTimeField(default=timezone.now)
    notice_version = models.CharField(max_length=64)
    notice_hash = models.CharField(max_length=64)
    execution_authorized = models.BooleanField(default=False, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def clean(self):
        if self.execution_authorized:
            raise ValidationError("테스트 참가 계약은 광고 집행을 승인할 수 없습니다.")


class ContractAsset(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    contract = models.ForeignKey(EnrollmentContract, on_delete=models.PROTECT, related_name="assets")
    slot = models.PositiveSmallIntegerField()
    source_asset = models.ForeignKey("creative_agent.CreativeAsset", on_delete=models.PROTECT, related_name="contract_copies")
    private_storage_key = models.CharField(max_length=500, unique=True)
    sha256 = models.CharField(max_length=64)
    mime_type = models.CharField(max_length=80)
    byte_size = models.BigIntegerField()
    width = models.PositiveIntegerField()
    height = models.PositiveIntegerField()
    verified_at = models.DateTimeField(default=timezone.now)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["contract", "slot"], name="seed_contract_asset_slot_uniq"),
            models.CheckConstraint(condition=Q(slot__gte=1) & Q(slot__lte=3), name="seed_contract_asset_slot_range"),
        ]
        ordering = ["slot"]


class Order(models.Model):
    class Status(models.TextChoices):
        AWAITING_PAYMENT = "awaiting_payment", "테스트 결제 대기"
        CONFIRMING = "confirming", "결제 확인 중"
        PAYMENT_UNKNOWN = "payment_unknown", "결제 결과 확인 중"
        QUEUED = "queued", "테스트 참가 대기"
        CANCELLING = "cancelling", "취소 확인 중"
        REFUND_PENDING = "refund_pending", "환급 처리 중"
        MANUAL_REVIEW = "manual_review", "운영 확인 필요"
        REFUNDED = "refunded", "테스트 환급 완료"
        CANCELLED = "cancelled", "취소됨"
        EXPIRED = "expired", "결제 기한 만료"
        PAYMENT_FAILED = "payment_failed", "결제 확인 실패"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    advertiser = models.ForeignKey("accounts.AdvertiserAccount", on_delete=models.PROTECT, related_name="seed_orders")
    preparation = models.ForeignKey("seed_preparation.SeedPreparation", on_delete=models.PROTECT, related_name="seed_orders")
    contract = models.OneToOneField(EnrollmentContract, on_delete=models.PROTECT, related_name="order")
    mode = models.CharField(max_length=8, default="test", editable=False)
    currency = models.CharField(max_length=3, default="KRW", editable=False)
    total_amount = models.BigIntegerField()
    status = models.CharField(max_length=32, choices=Status, default=Status.AWAITING_PAYMENT)
    intake_lock_active = models.BooleanField(default=True)
    version = models.PositiveIntegerField(default=1)
    expires_at = models.DateTimeField()
    queued_at = models.DateTimeField(null=True, blank=True)
    cancel_requested_at = models.DateTimeField(null=True, blank=True)
    terminal_at = models.DateTimeField(null=True, blank=True)
    content_purged_at = models.DateTimeField(null=True, blank=True)
    cancellation_reason = models.CharField(max_length=64, blank=True)
    cancellation_note = models.CharField(max_length=300, blank=True)
    last_checked_at = models.DateTimeField(null=True, blank=True)
    last_error_code = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["advertiser", "created_at", "id"], name="seed_order_owner_created_idx"),
            models.Index(fields=["status", "expires_at"], name="seed_order_status_expiry_idx"),
        ]
        constraints = [
            models.UniqueConstraint(fields=["preparation"], condition=Q(intake_lock_active=True), name="seed_active_order_per_prep"),
            models.CheckConstraint(condition=Q(total_amount__in=[10000, 20000, 30000]), name="seed_order_amount_allowed"),
            models.CheckConstraint(condition=Q(mode="test"), name="seed_order_test_only"),
            models.CheckConstraint(condition=Q(currency="KRW"), name="seed_order_krw_only"),
        ]


class Enrollment(models.Model):
    class Status(models.TextChoices):
        QUEUED = "queued", "테스트 참가 대기"
        CANCELLED = "cancelled", "참가 취소"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="enrollments")
    contract = models.ForeignKey(EnrollmentContract, on_delete=models.PROTECT, related_name="enrollments")
    slot = models.PositiveSmallIntegerField()
    product = models.ForeignKey("growth.Product", on_delete=models.PROTECT, related_name="seed_enrollments")
    revision = models.ForeignKey("creative_agent.CreativeRevision", on_delete=models.PROTECT, related_name="seed_enrollments")
    cohort = models.ForeignKey("seed_preparation.SeedCohort", on_delete=models.PROTECT, related_name="enrollments")
    cohort_version = models.PositiveIntegerField()
    status = models.CharField(max_length=16, choices=Status, default=Status.QUEUED)
    amount = models.BigIntegerField(default=10_000)
    queued_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["queued_at", "id"]
        indexes = [models.Index(fields=["status", "cohort", "cohort_version", "queued_at"], name="seed_enrollment_queue_idx")]
        constraints = [
            models.UniqueConstraint(fields=["order", "slot"], name="seed_enrollment_order_slot_uniq"),
            models.CheckConstraint(condition=Q(slot__gte=1) & Q(slot__lte=3), name="seed_enrollment_slot_range"),
            models.CheckConstraint(condition=Q(amount=10000), name="seed_enrollment_amount_fixed"),
        ]


class BillingEvent(models.Model):
    class ActorKind(models.TextChoices):
        USER = "user", "사용자"
        STAFF = "staff", "운영자"
        SYSTEM = "system", "시스템"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="events")
    type = models.CharField(max_length=64)
    actor_kind = models.CharField(max_length=16, choices=ActorKind)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="billing_events")
    reason_code = models.CharField(max_length=64, blank=True)
    safe_summary = models.JSONField(default=dict, blank=True)
    dedupe_key = models.CharField(max_length=160, unique=True)
    occurred_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-occurred_at", "-id"]
