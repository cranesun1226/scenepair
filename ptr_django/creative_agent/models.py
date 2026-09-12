import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone


class CreativeProject(models.Model):
    class InputMode(models.TextChoices):
        URL = "url", "URL"
        MANUAL = "manual", "직접 입력"
        MIXED = "mixed", "혼합"

    class Status(models.TextChoices):
        ACTIVE = "active", "사용 중"
        ARCHIVED = "archived", "보관"
        DELETING = "deleting", "삭제 중"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    advertiser = models.ForeignKey(
        "accounts.AdvertiserAccount", on_delete=models.PROTECT, related_name="creative_projects"
    )
    product = models.ForeignKey(
        "growth.Product",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="creative_projects",
    )
    source_url = models.URLField(max_length=1000, blank=True)
    title = models.CharField(max_length=120, blank=True)
    input_mode = models.CharField(max_length=16, choices=InputMode)
    manual_input = models.JSONField(default=dict, blank=True)
    destination_config = models.JSONField(default=dict, blank=True)
    input_version = models.PositiveIntegerField(default=1)
    lock_version = models.PositiveIntegerField(default=1)
    status = models.CharField(max_length=24, choices=Status, default=Status.ACTIVE)
    rights_attested_at = models.DateTimeField(null=True, blank=True)
    rights_notice_version = models.CharField(max_length=40, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_creative_projects",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def clean(self):
        if self.product_id and self.product.advertiser_id != self.advertiser_id:
            raise ValidationError("제품과 AI 광고 프로젝트의 작업 공간이 일치해야 합니다.")
        if not self.source_url and not self.manual_input:
            raise ValidationError("URL 또는 직접 입력 자료가 필요합니다.")

    class Meta:
        indexes = [models.Index(fields=["advertiser", "updated_at"], name="creative_project_owner_idx")]
        ordering = ["-updated_at", "-created_at"]


class CreativeRun(models.Model):
    class Kind(models.TextChoices):
        INITIAL = "initial", "최초 생성"
        REANALYZE = "reanalyze", "재분석"
        COPY = "copy", "문구 재생성"
        IMAGE = "image", "이미지 재생성"
        CONCEPT = "concept", "새 방향"
        RENDER = "render", "재합성"
        EXPORT = "export", "내보내기"
        ANALYZE_ONLY = "analyze_only", "Seed 제품 분석"
        GENERATE_FROM_REVIEW = "generate_from_review", "검토 후 Seed 소재 생성"
        GENERATE_FROM_ASSESSMENT = "generate_from_assessment", "자동 판정 후 Seed 소재 생성"

    class Status(models.TextChoices):
        QUEUED = "queued", "대기"
        RUNNING = "running", "처리 중"
        RETRY = "retry", "재시도"
        NEEDS_INPUT = "needs_input", "추가 정보 필요"
        READY = "ready", "완료"
        PARTIAL = "partial", "일부 완료"
        FAILED = "failed", "실패"
        CANCELLED = "cancelled", "취소"

    class Stage(models.TextChoices):
        COLLECT = "collect", "페이지 확인"
        ANALYZE = "analyze", "제품 분석"
        PLAN = "plan", "광고 문구 작성"
        IMAGE = "image", "이미지 제작"
        RENDER = "render", "이미지 합성"
        VALIDATE = "validate", "최종 확인"
        FINALIZE = "finalize", "완료 처리"
        EXPORT = "export", "내보내기"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(CreativeProject, on_delete=models.CASCADE, related_name="runs")
    sequence = models.PositiveIntegerField()
    kind = models.CharField(max_length=24, choices=Kind)
    input_version = models.PositiveIntegerField()
    input_snapshot = models.JSONField(default=dict)
    input_hash = models.CharField(max_length=64)
    target_draft = models.ForeignKey(
        "CreativeDraft", on_delete=models.SET_NULL, null=True, blank=True, related_name="target_runs"
    )
    base_revision = models.ForeignKey(
        "CreativeRevision", on_delete=models.SET_NULL, null=True, blank=True, related_name="based_runs"
    )
    workflow_operation = models.ForeignKey(
        "seed_preparation.SeedWorkflowOperation",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="runs",
    )
    status = models.CharField(max_length=24, choices=Status, default=Status.QUEUED)
    stage = models.CharField(max_length=24, choices=Stage, default=Stage.COLLECT)
    analysis = models.JSONField(default=dict, blank=True)
    missing_fields = models.JSONField(default=list, blank=True)
    warnings = models.JSONField(default=list, blank=True)
    error_code = models.CharField(max_length=64, blank=True)
    prompt_version = models.CharField(max_length=40)
    schema_version = models.PositiveIntegerField(default=1)
    model_config = models.JSONField(default=dict)
    budget_limit_usd = models.DecimalField(max_digits=10, decimal_places=4)
    reserved_usd = models.DecimalField(max_digits=10, decimal_places=4, default=0)
    actual_usd = models.DecimalField(max_digits=10, decimal_places=4, null=True, blank=True)
    deadline_at = models.DateTimeField()
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["project", "sequence"], name="creative_unique_run_sequence"),
            models.UniqueConstraint(
                fields=["project"],
                condition=Q(status__in=["queued", "running", "retry"]) & ~Q(kind="export"),
                name="creative_one_active_run",
            ),
        ]


class CreativeAsset(models.Model):
    class Kind(models.TextChoices):
        UPLOAD = "upload", "업로드"
        SOURCE_IMAGE = "source_image", "사이트 이미지"
        SCREENSHOT = "screenshot", "화면 이미지"
        GENERATED_BACKGROUND = "generated_background", "생성 배경"
        FINAL_CARD = "final_card", "최종 카드"
        THUMBNAIL = "thumbnail", "미리보기"
        EXPORT = "export", "내보내기"

    class Usage(models.TextChoices):
        ANALYSIS_ONLY = "analysis_only", "분석 전용"
        CREATIVE_ALLOWED = "creative_allowed", "광고 사용 가능"

    class RightsBasis(models.TextChoices):
        USER_UPLOAD = "user_upload", "직접 업로드"
        SITE_ATTESTED = "site_attested", "사이트 사용 확인"
        GENERATED = "generated", "AI 생성"
        UNKNOWN = "unknown", "미확인"

    class Status(models.TextChoices):
        PENDING = "pending", "처리 중"
        READY = "ready", "사용 가능"
        REJECTED = "rejected", "거절"
        DELETING = "deleting", "삭제 중"
        DELETED = "deleted", "삭제됨"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(CreativeProject, on_delete=models.CASCADE, related_name="assets")
    run = models.ForeignKey(
        CreativeRun, on_delete=models.SET_NULL, null=True, blank=True, related_name="assets"
    )
    kind = models.CharField(max_length=24, choices=Kind)
    parent_asset = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True, related_name="variants"
    )
    storage_key = models.CharField(max_length=500, unique=True)
    sha256 = models.CharField(max_length=64)
    mime_type = models.CharField(max_length=80)
    byte_size = models.BigIntegerField(default=0)
    width = models.PositiveIntegerField(null=True, blank=True)
    height = models.PositiveIntegerField(null=True, blank=True)
    original_url = models.URLField(max_length=1000, blank=True)
    usage = models.CharField(max_length=24, choices=Usage, default=Usage.ANALYSIS_ONLY)
    rights_basis = models.CharField(max_length=24, choices=RightsBasis, default=RightsBasis.UNKNOWN)
    status = models.CharField(max_length=24, choices=Status, default=Status.PENDING)
    metadata = models.JSONField(default=dict, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["project", "kind"], name="creative_asset_project_idx")]
        constraints = [
            models.CheckConstraint(
                condition=~Q(status="ready") | Q(byte_size__gt=0), name="creative_ready_asset_has_bytes"
            )
        ]


class CreativeSource(models.Model):
    class Kind(models.TextChoices):
        PAGE = "page", "페이지"
        SCREENSHOT = "screenshot", "화면 이미지"
        SEARCH = "search", "검색"
        MANUAL = "manual", "직접 제공"

    class Status(models.TextChoices):
        OK = "ok", "확인"
        BLOCKED = "blocked", "접근 차단"
        INSUFFICIENT = "insufficient", "정보 부족"
        FAILED = "failed", "실패"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    run = models.ForeignKey(CreativeRun, on_delete=models.CASCADE, related_name="sources")
    kind = models.CharField(max_length=24, choices=Kind)
    requested_url = models.URLField(max_length=1000, blank=True)
    final_url = models.URLField(max_length=1000, blank=True)
    title = models.CharField(max_length=255, blank=True)
    excerpt = models.TextField(max_length=20000, blank=True)
    content_hash = models.CharField(max_length=64)
    fetched_at = models.DateTimeField(default=timezone.now)
    status = models.CharField(max_length=24, choices=Status)
    error_code = models.CharField(max_length=64, blank=True)
    screenshot_asset = models.ForeignKey(
        CreativeAsset, on_delete=models.SET_NULL, null=True, blank=True, related_name="source_screenshots"
    )
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        indexes = [models.Index(fields=["run", "kind"], name="creative_source_run_idx")]
        constraints = [
            models.UniqueConstraint(
                fields=["run", "kind", "content_hash", "final_url"], name="creative_unique_source"
            )
        ]


class CreativeDraft(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(CreativeProject, on_delete=models.CASCADE, related_name="drafts")
    slot = models.PositiveSmallIntegerField()
    concept_type = models.CharField(max_length=32)
    current_revision = models.ForeignKey(
        "CreativeRevision", on_delete=models.SET_NULL, null=True, blank=True, related_name="current_for"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["project", "slot"], name="creative_unique_draft_slot"),
            models.CheckConstraint(condition=Q(slot__gte=1) & Q(slot__lte=3), name="creative_draft_slot_range"),
        ]
        ordering = ["slot"]


class CreativeRevision(models.Model):
    class Status(models.TextChoices):
        PROCESSING = "processing", "처리 중"
        READY = "ready", "사용 가능"
        FAILED = "failed", "실패"
        STALE = "stale", "재확인 필요"

    class AuthorKind(models.TextChoices):
        AI = "ai", "AI"
        USER = "user", "사용자"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    draft = models.ForeignKey(CreativeDraft, on_delete=models.CASCADE, related_name="revisions")
    run = models.ForeignKey(
        CreativeRun, on_delete=models.SET_NULL, null=True, blank=True, related_name="revisions"
    )
    number = models.PositiveIntegerField()
    input_version = models.PositiveIntegerField()
    payload = models.JSONField(default=dict, blank=True)
    source_ids = models.JSONField(default=list, blank=True)
    claim_ids = models.JSONField(default=list, blank=True)
    background_asset = models.ForeignKey(
        CreativeAsset,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="background_revisions",
    )
    final_asset = models.ForeignKey(
        CreativeAsset,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="final_revisions",
    )
    content_hash = models.CharField(max_length=64)
    validation = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=24, choices=Status, default=Status.PROCESSING)
    author_kind = models.CharField(max_length=16, choices=AuthorKind)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="creative_revisions",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    def clean(self):
        if self.run_id and self.run.project_id != self.draft.project_id:
            raise ValidationError("실행과 초안의 프로젝트가 일치해야 합니다.")
        if self.final_asset_id and self.final_asset.project_id != self.draft.project_id:
            raise ValidationError("완성 자산과 초안의 프로젝트가 일치해야 합니다.")
        if self.status == self.Status.READY and (
            not self.final_asset_id or self.final_asset.status != CreativeAsset.Status.READY
        ):
            raise ValidationError("사용 가능한 revision에는 완성 자산이 필요합니다.")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["draft", "number"], name="creative_unique_revision")
        ]
        ordering = ["-number"]


class CreativeApproval(models.Model):
    class Scope(models.TextChoices):
        LEGACY_REGISTRATION = "legacy_registration", "기존 광고 등록"
        SEED_PREPARATION = "seed_preparation", "Seed 준비"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(CreativeProject, on_delete=models.CASCADE, related_name="approvals")
    revision = models.ForeignKey(CreativeRevision, on_delete=models.PROTECT, related_name="approvals")
    snapshot = models.JSONField(default=dict, blank=True)
    snapshot_hash = models.CharField(max_length=64)
    scope = models.CharField(
        max_length=24,
        choices=Scope,
        default=Scope.LEGACY_REGISTRATION,
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="creative_approvals",
    )
    approved_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoke_reason = models.CharField(max_length=64, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["revision"],
                condition=Q(revoked_at__isnull=True),
                name="creative_one_active_approval",
            )
        ]


class CreativeRegistration(models.Model):
    class DestinationMode(models.TextChoices):
        DIRECT_PRODUCT = "direct_product", "제품 주소"
        PORTURUN_FIND = "porturun_find", "포투런 실험"

    class Channel(models.TextChoices):
        MANUAL = "manual", "수동 등록"
        META_API = "meta_api", "Meta API"

    class Status(models.TextChoices):
        PREPARED = "prepared", "준비됨"
        QUEUED = "queued", "대기"
        RUNNING = "running", "등록 중"
        PARTIAL = "partial", "일부 등록"
        UNKNOWN = "unknown", "확인 필요"
        REGISTERED = "registered", "등록됨"
        FAILED = "failed", "실패"
        CANCELLED = "cancelled", "취소"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(CreativeProject, on_delete=models.CASCADE, related_name="registrations")
    approval = models.ForeignKey(CreativeApproval, on_delete=models.PROTECT, related_name="registrations")
    experiment = models.ForeignKey(
        "growth.Experiment", on_delete=models.PROTECT, null=True, blank=True, related_name="creative_registrations"
    )
    destination_mode = models.CharField(max_length=24, choices=DestinationMode)
    destination_url = models.URLField(max_length=1000, blank=True)
    channel = models.CharField(max_length=24, choices=Channel)
    version = models.PositiveIntegerField(default=1)
    snapshot = models.JSONField(default=dict, blank=True)
    snapshot_hash = models.CharField(max_length=64)
    status = models.CharField(max_length=24, choices=Status, default=Status.PREPARED)
    campaign = models.ForeignKey(
        "meta_ads.MetaCampaign", on_delete=models.SET_NULL, null=True, blank=True, related_name="creative_registrations"
    )
    connection_generation = models.UUIDField(null=True, blank=True)
    publish_step = models.CharField(max_length=24, blank=True)
    external_objects = models.JSONField(default=dict, blank=True)
    dedupe_key = models.CharField(max_length=160, unique=True)
    lease_token = models.UUIDField(null=True, blank=True)
    lease_expires_at = models.DateTimeField(null=True, blank=True)
    next_run_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    provider_trace_id = models.CharField(max_length=128, blank=True)
    error_code = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [models.Index(fields=["status", "next_run_at"], name="creative_registration_due")]
        constraints = [
            models.UniqueConstraint(
                fields=["approval"],
                condition=Q(channel="meta_api", status__in=["queued", "running", "partial", "unknown", "registered"]),
                name="creative_one_meta_registration",
            )
        ]


class CreativeJob(models.Model):
    class Kind(models.TextChoices):
        COLLECT = "collect", "페이지 확인"
        ANALYZE = "analyze", "제품 분석"
        PLAN = "plan", "광고 기획"
        IMAGE = "image", "이미지 제작"
        RENDER = "render", "합성"
        VALIDATE = "validate", "검사"
        FINALIZE = "finalize", "완료"
        EXPORT = "export", "내보내기"

    class Status(models.TextChoices):
        QUEUED = "queued", "대기"
        RUNNING = "running", "처리 중"
        RETRY = "retry", "재시도"
        SUCCEEDED = "succeeded", "완료"
        FAILED = "failed", "실패"
        CANCELLED = "cancelled", "취소"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    run = models.ForeignKey(CreativeRun, on_delete=models.CASCADE, related_name="jobs")
    kind = models.CharField(max_length=24, choices=Kind)
    registration = models.ForeignKey(
        CreativeRegistration, on_delete=models.CASCADE, null=True, blank=True, related_name="jobs"
    )
    draft = models.ForeignKey(
        CreativeDraft, on_delete=models.SET_NULL, null=True, blank=True, related_name="jobs"
    )
    status = models.CharField(max_length=16, choices=Status, default=Status.QUEUED)
    dedupe_key = models.CharField(max_length=160, unique=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    next_run_at = models.DateTimeField(default=timezone.now)
    lease_token = models.UUIDField(null=True, blank=True)
    lease_expires_at = models.DateTimeField(null=True, blank=True)
    heartbeat_at = models.DateTimeField(null=True, blank=True)
    provider_request_id = models.CharField(max_length=128, blank=True)
    provider_response_id = models.CharField(max_length=128, blank=True)
    error_code = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["status", "next_run_at"], name="creative_job_due_idx"),
            models.Index(fields=["lease_expires_at"], name="creative_job_lease_idx"),
        ]


class CreativeProviderCall(models.Model):
    class Status(models.TextChoices):
        RESERVED = "reserved", "예약"
        SENT = "sent", "전송"
        SUCCEEDED = "succeeded", "완료"
        FAILED = "failed", "실패"
        UNKNOWN = "unknown", "확인 필요"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    job = models.ForeignKey(CreativeJob, on_delete=models.CASCADE, related_name="provider_calls")
    attempt = models.PositiveSmallIntegerField()
    call_index = models.PositiveSmallIntegerField()
    operation = models.CharField(max_length=24)
    model = models.CharField(max_length=80)
    status = models.CharField(max_length=24, choices=Status)
    request_hash = models.CharField(max_length=64)
    request_id = models.CharField(max_length=128, blank=True)
    response_id = models.CharField(max_length=128, blank=True)
    usage = models.JSONField(default=dict, blank=True)
    reserved_usd = models.DecimalField(max_digits=10, decimal_places=4)
    actual_usd = models.DecimalField(max_digits=10, decimal_places=4, null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["job", "attempt", "call_index"], name="creative_unique_provider_call"
            )
        ]


class CreativeDeletionJob(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "대기"
        RUNNING = "running", "처리 중"
        RETRY = "retry", "재시도"
        COMPLETED = "completed", "완료"
        FAILED = "failed", "실패"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    advertiser = models.ForeignKey(
        "accounts.AdvertiserAccount", on_delete=models.PROTECT, related_name="creative_deletion_jobs"
    )
    asset = models.ForeignKey(
        CreativeAsset, on_delete=models.SET_NULL, null=True, blank=True, related_name="deletion_jobs"
    )
    storage_key = models.CharField(max_length=500, blank=True)
    provider_file_id = models.CharField(max_length=128, blank=True)
    dedupe_key = models.CharField(max_length=640, unique=True)
    status = models.CharField(max_length=16, choices=Status, default=Status.PENDING)
    attempts = models.PositiveSmallIntegerField(default=0)
    next_run_at = models.DateTimeField(default=timezone.now)
    lease_token = models.UUIDField(null=True, blank=True)
    lease_expires_at = models.DateTimeField(null=True, blank=True)
    error_code = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["status", "next_run_at"], name="creative_delete_due_idx")]
