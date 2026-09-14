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
    class WorkflowVersion(models.IntegerChoices):
        LEGACY = 1, "기존 검토 흐름"
        UNIFIED = 2, "통합 자동 판정 흐름"

    class AutomationState(models.TextChoices):
        IDLE = "idle", "대기"
        RUNNING = "running", "실행 중"
        PAUSED = "paused", "일시 중지"
        FINISHED = "finished", "완료"

    class MigrationState(models.TextChoices):
        PENDING = "pending", "이관 대기"
        COPYING = "copying", "복사 중"
        READY = "ready", "사용 가능"
        FAILED = "failed", "이관 실패"
        DEFERRED = "deferred", "이관 보류"

    class Origin(models.TextChoices):
        NATIVE = "native", "통합 흐름 생성"
        LEGACY_IMPORT = "legacy_import", "기존 데이터 이관"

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
        TRASHED = "trashed", "휴지통"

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
    workflow_version = models.PositiveSmallIntegerField(
        choices=WorkflowVersion, default=WorkflowVersion.UNIFIED
    )
    automation_state = models.CharField(
        max_length=16, choices=AutomationState, default=AutomationState.IDLE
    )
    pause_reason = models.CharField(max_length=64, blank=True)
    auto_continue_authorized_at = models.DateTimeField(null=True, blank=True)
    auto_continue_input_version = models.PositiveIntegerField(null=True, blank=True)
    migration_state = models.CharField(
        max_length=16, choices=MigrationState, default=MigrationState.READY
    )
    origin = models.CharField(max_length=24, choices=Origin, default=Origin.NATIVE)
    lock_version = models.PositiveIntegerField(default=1)
    current_product_review = models.ForeignKey(
        "SeedReview", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="current_product_for",
    )
    current_product_assessment = models.ForeignKey(
        "SeedAssessment", on_delete=models.PROTECT, null=True, blank=True,
        related_name="current_product_for",
    )
    current_batch = models.ForeignKey(
        "SeedApprovalBatch", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="current_for",
    )
    last_error_code = models.CharField(max_length=64, blank=True)
    prepared_at = models.DateTimeField(null=True, blank=True)
    archived_at = models.DateTimeField(null=True, blank=True)
    trashed_at = models.DateTimeField(null=True, blank=True)
    purge_after = models.DateTimeField(null=True, blank=True)
    restore_status = models.CharField(max_length=32, default="draft")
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
                fields=["product"], condition=~Q(status__in=["archived", "trashed"]), name="seed_one_active_product"
            ),
            models.UniqueConstraint(
                fields=["advertiser", "source_product"],
                condition=Q(source_product__isnull=False) & ~Q(status__in=["archived", "trashed"]),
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
    assessment = models.ForeignKey(
        "SeedAssessment", on_delete=models.PROTECT, null=True, blank=True,
        related_name="reviews",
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
    reason_codes = models.JSONField(default=list, blank=True)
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
        if self.kind == self.Kind.PRODUCT and (
            (not self.analysis_run_id and not self.assessment_id) or self.batch_id
        ):
            raise ValidationError("제품 검토에는 분석 실행 또는 판정이 필요합니다.")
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
    schema_version = models.PositiveSmallIntegerField(default=1)
    product_review = models.ForeignKey(
        SeedReview, on_delete=models.PROTECT, null=True, blank=True,
        related_name="approval_batches",
    )
    product_assessment = models.ForeignKey(
        "SeedAssessment", on_delete=models.PROTECT, null=True, blank=True,
        related_name="approval_batches",
    )
    snapshot = models.JSONField(default=dict)
    snapshot_hash = models.CharField(max_length=64)
    readiness_snapshot = models.JSONField(default=dict, blank=True)
    readiness_hash = models.CharField(max_length=64, blank=True)
    notice_version = models.CharField(max_length=64, blank=True)
    notice_hash = models.CharField(max_length=64, blank=True)
    confirmations = models.JSONField(default=dict, blank=True)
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
            models.CheckConstraint(
                condition=(
                    Q(schema_version=1, product_review__isnull=False)
                    | Q(schema_version=2, product_assessment__isnull=False)
                ),
                name="seed_batch_version_basis",
            ),
        ]


class SeedApprovalItem(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    batch = models.ForeignKey(SeedApprovalBatch, on_delete=models.CASCADE, related_name="items")
    approval = models.OneToOneField(
        "creative_agent.CreativeApproval", on_delete=models.PROTECT, related_name="seed_item"
    )
    assessment = models.ForeignKey(
        "SeedAssessment", on_delete=models.PROTECT, null=True, blank=True,
        related_name="approval_items",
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
    assessment_id = models.UUIDField(null=True, blank=True)
    operation_id = models.UUIDField(null=True, blank=True)
    reason_code = models.CharField(max_length=64, blank=True)
    public_reason = models.CharField(max_length=1500, blank=True)
    dedupe_key = models.CharField(max_length=160, unique=True)
    occurred_at = models.DateTimeField(default=timezone.now)

    class Meta:
        indexes = [models.Index(fields=["preparation", "occurred_at"], name="seed_event_timeline_idx")]
        ordering = ["-occurred_at", "-id"]


class SeedAssessment(models.Model):
    class Stage(models.TextChoices):
        PRODUCT = "product", "제품"
        CREATIVE = "creative", "소재"

    class Origin(models.TextChoices):
        AUTOMATIC = "automatic", "자동 판정"
        STAFF = "staff", "운영 판단"
        LEGACY_VERIFIED = "legacy_verified", "기존 근거 재검증"

    class Outcome(models.TextChoices):
        PASS = "pass", "통과"
        INPUT_REQUIRED = "input_required", "사용자 보완"
        REVIEW_REQUIRED = "review_required", "운영 판단"
        BLOCK = "block", "차단"
        RETRYABLE_FAILURE = "retryable_failure", "재시도 가능"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    preparation = models.ForeignKey(
        SeedPreparation, on_delete=models.CASCADE, related_name="assessments"
    )
    stage = models.CharField(max_length=16, choices=Stage)
    origin = models.CharField(max_length=24, choices=Origin)
    outcome = models.CharField(max_length=24, choices=Outcome)
    input_version = models.PositiveIntegerField()
    analysis_run = models.ForeignKey(
        "creative_agent.CreativeRun", on_delete=models.PROTECT, null=True, blank=True,
        related_name="seed_assessments",
    )
    revision = models.ForeignKey(
        "creative_agent.CreativeRevision", on_delete=models.PROTECT, null=True, blank=True,
        related_name="seed_assessments",
    )
    subject_snapshot = models.JSONField(default=dict)
    subject_hash = models.CharField(max_length=64)
    policy_version = models.CharField(max_length=40)
    schema_version = models.PositiveSmallIntegerField(default=1)
    reason_codes = models.JSONField(default=list, blank=True)
    evidence = models.JSONField(default=list, blank=True)
    requested_fields = models.JSONField(default=list, blank=True)
    cohort = models.ForeignKey(
        SeedCohort, on_delete=models.PROTECT, null=True, blank=True,
        related_name="assessments",
    )
    cohort_snapshot = models.JSONField(default=dict, blank=True)
    review = models.ForeignKey(
        SeedReview, on_delete=models.PROTECT, null=True, blank=True,
        related_name="staff_assessments",
    )
    supersedes = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True,
        related_name="superseded_by",
    )
    decision_key = models.CharField(max_length=64, default="automatic")
    created_at = models.DateTimeField(auto_now_add=True)
    invalidated_at = models.DateTimeField(null=True, blank=True)
    invalidation_reason = models.CharField(max_length=64, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(
                fields=["preparation", "stage", "outcome", "created_at"],
                name="seed_assessment_current_idx",
            )
        ]
        constraints = [
            models.UniqueConstraint(
                fields=[
                    "preparation", "stage", "subject_hash", "policy_version", "origin", "decision_key"
                ],
                name="seed_assessment_decision_uniq",
            ),
            models.CheckConstraint(
                condition=~Q(stage="product", outcome="pass") | Q(cohort__isnull=False),
                name="seed_product_pass_cohort",
            ),
            models.CheckConstraint(
                condition=~Q(stage="creative") | Q(revision__isnull=False),
                name="seed_creative_revision_required",
            ),
        ]


class SeedWorkflowOperation(models.Model):
    class Action(models.TextChoices):
        INITIAL = "initial", "최초 실행"
        RESUME = "resume", "이어하기"
        REGENERATE = "regenerate", "재생성"
        REVALIDATE = "revalidate", "이관 자료 검사"

    class Status(models.TextChoices):
        QUEUED = "queued", "대기"
        RUNNING = "running", "실행 중"
        PAUSED = "paused", "일시 중지"
        SUCCEEDED = "succeeded", "완료"
        CANCELLED = "cancelled", "취소"
        FAILED = "failed", "실패"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    preparation = models.ForeignKey(
        SeedPreparation, on_delete=models.CASCADE, related_name="workflow_operations"
    )
    input_version = models.PositiveIntegerField()
    action = models.CharField(max_length=24, choices=Action)
    status = models.CharField(max_length=16, choices=Status, default=Status.QUEUED)
    auto_generate = models.BooleanField(default=True)
    generation_authorized_at = models.DateTimeField(null=True, blank=True)
    authorization_expires_at = models.DateTimeField(null=True, blank=True)
    dedupe_key = models.CharField(max_length=200, unique=True)
    budget_limit_usd = models.DecimalField(max_digits=10, decimal_places=4)
    reserved_usd = models.DecimalField(max_digits=10, decimal_places=4, default=0)
    actual_usd = models.DecimalField(max_digits=10, decimal_places=4, default=0)
    failure_reason = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class SeedLegacyLink(models.Model):
    class SourceKind(models.TextChoices):
        PRODUCT = "product", "기존 제품"
        PROJECT = "project", "기존 제작 프로젝트"

    class Status(models.TextChoices):
        PENDING = "pending", "대기"
        COPYING = "copying", "복사 중"
        READY = "ready", "완료"
        FAILED = "failed", "실패"
        DEFERRED = "deferred", "보류"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    advertiser = models.ForeignKey(
        "accounts.AdvertiserAccount", on_delete=models.PROTECT, related_name="seed_legacy_links"
    )
    preparation = models.ForeignKey(
        SeedPreparation, on_delete=models.PROTECT, null=True, blank=True,
        related_name="legacy_links",
    )
    source_kind = models.CharField(max_length=16, choices=SourceKind)
    source_id = models.UUIDField()
    source_product = models.ForeignKey(
        "growth.Product", on_delete=models.PROTECT, null=True, blank=True,
        related_name="seed_legacy_links",
    )
    source_project = models.ForeignKey(
        "creative_agent.CreativeProject", on_delete=models.PROTECT, null=True, blank=True,
        related_name="seed_legacy_links",
    )
    source_hash = models.CharField(max_length=64)
    migration_version = models.PositiveSmallIntegerField(default=1)
    status = models.CharField(max_length=16, choices=Status, default=Status.PENDING)
    migrated_at = models.DateTimeField(null=True, blank=True)
    error_code = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["advertiser", "source_kind", "source_id"],
                name="seed_legacy_source_uniq",
            )
        ]


class SeedLegacyObjectMap(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    link = models.ForeignKey(SeedLegacyLink, on_delete=models.CASCADE, related_name="object_maps")
    source_kind = models.CharField(max_length=40)
    source_id = models.UUIDField()
    target_id = models.UUIDField()
    content_hash = models.CharField(max_length=64)
    migration_version = models.PositiveSmallIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["source_kind", "source_id", "migration_version"],
                name="seed_legacy_object_uniq",
            )
        ]
