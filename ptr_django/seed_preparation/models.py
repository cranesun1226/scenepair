import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone


class SeedCohort(models.Model):
    class ConversionDifficulty(models.TextChoices):
        LOW = "low", "즉시 사용"
        MEDIUM = "medium", "가입·시험"
        HIGH = "high", "상담·심사"
        UNKNOWN = "unknown", "미정"

    class Status(models.TextChoices):
        ACTIVE = "active", "활성"
        INACTIVE = "inactive", "비활성"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    slug = models.SlugField(max_length=80, unique=True)
    name = models.CharField(max_length=80)
    stage = models.CharField(max_length=16, default="seed", editable=False)
    target_customer = models.CharField(max_length=500)
    problem = models.CharField(max_length=500)
    purchase_context = models.CharField(max_length=500)
    conversion_difficulty = models.CharField(max_length=16, choices=ConversionDifficulty)
    include_examples = models.CharField(max_length=1000)
    exclude_examples = models.CharField(max_length=1000)
    status = models.CharField(max_length=16, choices=Status, default=Status.INACTIVE)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def clean(self):
        if self.status == self.Status.ACTIVE and self.conversion_difficulty == self.ConversionDifficulty.UNKNOWN:
            raise ValidationError("전환 난이도를 확정한 경쟁군만 활성화할 수 있습니다.")
        if self.status == self.Status.ACTIVE:
            active = type(self).objects.filter(status=self.Status.ACTIVE).exclude(pk=self.pk).count()
            if active >= 100:
                raise ValidationError("활성 경쟁군은 최대 100개입니다.")
        if self.pk:
            original = type(self).objects.filter(pk=self.pk).values("slug").first()
            if original and original["slug"] != self.slug:
                raise ValidationError("경쟁군 slug는 생성 후 변경할 수 없습니다.")

    def save(self, *args, **kwargs):
        if self.pk:
            original = type(self).objects.filter(pk=self.pk).values(
                "name", "target_customer", "problem", "purchase_context",
                "conversion_difficulty", "include_examples", "exclude_examples", "status",
            ).first()
            if original and any(original[field] != getattr(self, field) for field in original):
                self.version += 1
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.name} v{self.version}"

    class Meta:
        ordering = ["name", "id"]
        verbose_name = "Seed 경쟁군"
        verbose_name_plural = "Seed 경쟁군"


class SeedPreparation(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "제품 정보"
        ANALYZING = "analyzing", "제품 분석 중"
        INPUT_REQUIRED = "input_required", "정보 보완 필요"
        PRODUCT_REVIEW_PENDING = "product_review_pending", "제품 검토 대기"
        PRODUCT_CHANGES_REQUESTED = "product_changes_requested", "제품 보완 요청"
        REJECTED = "rejected", "접수 불가"
        CREATIVE_EDITING = "creative_editing", "소재 준비"
        GENERATING = "generating", "소재 생성 중"
        CREATIVE_REVIEW_PENDING = "creative_review_pending", "최종 검토 대기"
        PREPARED = "prepared", "Seed 준비 완료"
        ARCHIVED = "archived", "보관"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    advertiser = models.ForeignKey(
        "accounts.AdvertiserAccount", on_delete=models.PROTECT, related_name="seed_preparations"
    )
    product = models.ForeignKey(
        "growth.Product", on_delete=models.PROTECT, related_name="seed_preparations"
    )
    source_product = models.ForeignKey(
        "growth.Product", on_delete=models.PROTECT, null=True, blank=True,
        related_name="derived_seed_preparations",
    )
    project = models.OneToOneField(
        "creative_agent.CreativeProject", on_delete=models.PROTECT, related_name="seed_preparation"
    )
    status = models.CharField(max_length=32, choices=Status, default=Status.DRAFT)
    lock_version = models.PositiveIntegerField(default=1)
    current_product_review = models.ForeignKey(
        "SeedReview", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="current_product_for",
    )
    current_batch = models.ForeignKey(
        "SeedApprovalBatch", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="current_for",
    )
    last_error_code = models.CharField(max_length=64, blank=True)
    prepared_at = models.DateTimeField(null=True, blank=True)
    archived_at = models.DateTimeField(null=True, blank=True)
    content_purged_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def clean(self):
        if self.product.advertiser_id != self.advertiser_id:
            raise ValidationError("제품 소유자가 준비 건과 일치하지 않습니다.")
        if self.project.advertiser_id != self.advertiser_id or self.project.product_id != self.product_id:
            raise ValidationError("소재 프로젝트 소유권이 준비 건과 일치하지 않습니다.")

    class Meta:
        ordering = ["-updated_at", "-id"]
        indexes = [
            models.Index(fields=["advertiser", "status", "updated_at"], name="seed_prep_owner_status_idx"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["product"], condition=~Q(status="archived"), name="seed_one_active_product"
            ),
            models.UniqueConstraint(
                fields=["advertiser", "source_product"],
                condition=Q(source_product__isnull=False) & ~Q(status="archived"),
                name="seed_one_active_source_product",
            ),
        ]
        verbose_name = "Seed 준비 건"
        verbose_name_plural = "Seed 준비 건"


class SeedReview(models.Model):
    class Kind(models.TextChoices):
        PRODUCT = "product", "제품 검토"
        CREATIVE = "creative", "소재 검토"

    class Status(models.TextChoices):
        PENDING = "pending", "검토 대기"
        APPROVED = "approved", "승인"
        CHANGES_REQUESTED = "changes_requested", "보완 요청"
        REJECTED = "rejected", "거절"
        CANCELLED = "cancelled", "취소"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    preparation = models.ForeignKey(SeedPreparation, on_delete=models.CASCADE, related_name="reviews")
    kind = models.CharField(max_length=16, choices=Kind)
    status = models.CharField(max_length=24, choices=Status, default=Status.PENDING)
    input_version = models.PositiveIntegerField()
    analysis_run = models.ForeignKey(
        "creative_agent.CreativeRun", on_delete=models.PROTECT, null=True, blank=True,
        related_name="seed_reviews",
    )
    batch = models.ForeignKey(
        "SeedApprovalBatch", on_delete=models.PROTECT, null=True, blank=True, related_name="reviews"
    )
    subject_snapshot = models.JSONField(default=dict)
    subject_hash = models.CharField(max_length=64)
    checklist = models.JSONField(default=dict, blank=True)
    cohort = models.ForeignKey(SeedCohort, on_delete=models.PROTECT, null=True, blank=True, related_name="reviews")
    cohort_snapshot = models.JSONField(default=dict, blank=True)
    reason_code = models.CharField(max_length=64, blank=True)
    public_reason = models.CharField(max_length=1500, blank=True)
    internal_note = models.CharField(max_length=3000, blank=True)
    requested_fields = models.JSONField(default=list, blank=True)
    return_to = models.CharField(max_length=16, blank=True)
    problem_revision_ids = models.JSONField(default=list, blank=True)
    requested_at = models.DateTimeField(default=timezone.now)
    decided_at = models.DateTimeField(null=True, blank=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="seed_review_decisions",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def clean(self):
        if self.kind == self.Kind.PRODUCT and (not self.analysis_run_id or self.batch_id):
            raise ValidationError("제품 검토에는 분석 실행이 필요합니다.")
        if self.kind == self.Kind.CREATIVE and not self.batch_id:
            raise ValidationError("소재 검토에는 승인 묶음이 필요합니다.")

    class Meta:
        indexes = [models.Index(fields=["status", "kind", "requested_at"], name="seed_review_queue_idx")]
        constraints = [
            models.UniqueConstraint(
                fields=["preparation"], condition=Q(status="pending"), name="seed_one_pending_review"
            ),
        ]
        ordering = ["requested_at", "id"]
        verbose_name = "Seed 운영 검토"
        verbose_name_plural = "Seed 운영 검토 대기함"


class SeedApprovalBatch(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    preparation = models.ForeignKey(SeedPreparation, on_delete=models.CASCADE, related_name="approval_batches")
    sequence = models.PositiveIntegerField()
    input_version = models.PositiveIntegerField()
    product_review = models.ForeignKey(SeedReview, on_delete=models.PROTECT, related_name="approval_batches")
    snapshot = models.JSONField(default=dict)
    snapshot_hash = models.CharField(max_length=64)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="seed_approval_batches",
    )
    approved_at = models.DateTimeField(default=timezone.now)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoke_reason = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["preparation", "sequence"], name="seed_unique_batch_sequence"),
            models.UniqueConstraint(
                fields=["preparation"], condition=Q(revoked_at__isnull=True), name="seed_one_active_batch"
            ),
        ]


class SeedApprovalItem(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    batch = models.ForeignKey(SeedApprovalBatch, on_delete=models.CASCADE, related_name="items")
    approval = models.OneToOneField(
        "creative_agent.CreativeApproval", on_delete=models.PROTECT, related_name="seed_item"
    )
    slot = models.PositiveSmallIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["batch", "slot"], name="seed_unique_batch_slot"),
            models.CheckConstraint(condition=Q(slot__gte=1) & Q(slot__lte=3), name="seed_batch_slot_range"),
        ]
        ordering = ["slot"]


class SeedEvent(models.Model):
    class ActorKind(models.TextChoices):
        USER = "user", "사용자"
        STAFF = "staff", "운영자"
        SYSTEM = "system", "시스템"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    preparation = models.ForeignKey(SeedPreparation, on_delete=models.CASCADE, related_name="events")
    actor_kind = models.CharField(max_length=16, choices=ActorKind)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="seed_events",
    )
    event_type = models.CharField(max_length=64)
    from_status = models.CharField(max_length=32, blank=True)
    to_status = models.CharField(max_length=32, blank=True)
    input_version = models.PositiveIntegerField()
    batch_id = models.UUIDField(null=True, blank=True)
    run_id = models.UUIDField(null=True, blank=True)
    review_id = models.UUIDField(null=True, blank=True)
    reason_code = models.CharField(max_length=64, blank=True)
    public_reason = models.CharField(max_length=1500, blank=True)
    dedupe_key = models.CharField(max_length=160, unique=True)
    occurred_at = models.DateTimeField(default=timezone.now)

    class Meta:
        indexes = [models.Index(fields=["preparation", "occurred_at"], name="seed_event_timeline_idx")]
        ordering = ["-occurred_at", "-id"]
