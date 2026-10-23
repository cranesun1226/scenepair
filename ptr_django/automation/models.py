import uuid

from django.conf import settings
from django.db import models, transaction
from django.db.models import JSONField, Value
from django.utils import timezone


class VideoSnapshot(models.Model):
    """기존 후보 스키마와 분리한 확장 데이터. 원문은 갱신·만료 대상이다."""

    candidate = models.OneToOneField(
        "matching.AdvertisingCandidate", on_delete=models.CASCADE, related_name="research_snapshot"
    )
    channel_id = models.CharField(max_length=64, blank=True)
    paid_promotion = models.BooleanField(null=True, blank=True)
    fetched_at = models.DateTimeField()
    expires_at = models.DateTimeField(db_index=True)
    available = models.BooleanField(default=True)
    payload = models.JSONField(default=dict)
    changed = models.BooleanField(default=False)
    automatic_created = models.BooleanField(default=False, editable=False)
    collection_job = models.ForeignKey(
        "CollectionJob", on_delete=models.SET_NULL, null=True, blank=True, editable=False
    )

    class Meta:
        verbose_name = "영상 원문"
        verbose_name_plural = "영상 원문"


class YouTubeChannelCandidate(models.Model):
    """발굴 식별자. 회원 소유권이나 광고 관계를 부여하지 않는다."""

    channel_id = models.CharField(max_length=24, primary_key=True)
    source = models.CharField(max_length=64)
    language_hint = models.CharField(max_length=8, default="unknown")
    priority = models.PositiveSmallIntegerField(default=2)
    status = models.CharField(max_length=16, default="PENDING")
    next_scan_at = models.DateTimeField(default=timezone.now)
    last_scan_at = models.DateTimeField(null=True)
    last_backfill_at = models.DateTimeField(null=True)
    claim_token = models.UUIDField(null=True, editable=False)
    claim_until = models.DateTimeField(null=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def url(self):
        return "https://www.youtube.com/channel/" + self.channel_id

    class Meta:
        indexes = [
            models.Index(
                fields=["language_hint", "priority", "next_scan_at"], name="yt_candidate_due"
            )
        ]
        verbose_name = "발굴 채널"
        verbose_name_plural = "발굴 채널"


class BrandSuggestion(models.Model):
    class Status(models.TextChoices):
        NEW = "NEW", "검수 대기"
        NEEDS_VIDEO = "NEEDS_VIDEO", "영상 확인 필요"
        NEEDS_COMPANY = "NEEDS_COMPANY", "기업 확인 필요"
        CONFIRMED = "CONFIRMED", "확정"
        IGNORED = "IGNORED", "제외"

    class Kind(models.TextChoices):
        UNKNOWN = "UNKNOWN", "유형 미확인"
        PAID = "PAID", "유료 협찬"
        PRODUCT_GIFT = "PRODUCT_GIFT", "제품 제공"
        AFFILIATE = "AFFILIATE", "제휴 링크"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    candidate = models.ForeignKey(
        "matching.AdvertisingCandidate", on_delete=models.CASCADE, related_name="brand_suggestions"
    )
    brand = models.CharField("확인할 브랜드", max_length=120, blank=True)
    status = models.CharField("검수 상태", max_length=20, choices=Status, default=Status.NEW)
    kind = models.CharField("협찬 유형", max_length=20, choices=Kind, default=Kind.UNKNOWN)
    proposed = models.JSONField("자동 조사 제안·항목별 출처", default=dict, blank=True)
    company = models.ForeignKey(
        "matching.CompanyDirectoryEntry",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        verbose_name="확정 기업",
    )
    evidence_excerpt = models.TextField("사람이 확인한 근거", blank=True)
    timestamp_seconds = models.PositiveIntegerField("영상 확인 시각(초)", null=True, blank=True)
    product = models.CharField("확인한 제품", max_length=300, blank=True)
    research_website = models.URLField("보완 조사할 공식 사이트", max_length=1000, blank=True)
    legal_name = models.CharField("확인한 법인명", max_length=120, blank=True)
    business_contact = models.CharField("확인한 업무용 문의 경로", max_length=1000, blank=True)
    company_products = models.TextField("확인한 기업 제품 정보", blank=True)
    review_note = models.TextField("검수·제외 사유", blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    recheck_required = models.BooleanField("재검수 필요", default=False)
    logo = models.BinaryField(null=True, blank=True)
    logo_source = models.JSONField("표시한 로고의 출처·사용 조건", default=dict, blank=True)
    incoming_logo = models.BinaryField(null=True, blank=True)
    incoming_logo_source = models.JSONField(
        "최신 로고 제안의 출처·사용 조건", default=dict, blank=True
    )
    logo_usage_confirmed = models.BooleanField("로고 공개 사용 조건 확인", default=False)
    fetched_at = models.DateTimeField()
    company_verified_source = models.URLField("기업 확인 공식 출처", max_length=1000, blank=True)
    company_verified_excerpt = models.TextField("기업 실체 확인 내용", blank=True)
    revision = models.PositiveIntegerField(default=0, editable=False)

    def clean(self):
        from .bundles import research_url

        if self.research_website:
            self.research_website = research_url(self.research_website)

    def __str__(self):
        return self.brand or "영상에서 브랜드 확인 필요"

    class Meta:
        verbose_name = "브랜드 조사 후보"
        verbose_name_plural = "브랜드 조사 후보"
        ordering = ["-fetched_at", "pk"]


class EvidenceContext(models.Model):
    evidence = models.OneToOneField(
        "matching.CompanyAdvertisingEvidence",
        on_delete=models.CASCADE,
        related_name="research_context",
    )
    candidate = models.ForeignKey("matching.AdvertisingCandidate", on_delete=models.PROTECT)
    company = models.ForeignKey("matching.CompanyDirectoryEntry", on_delete=models.CASCADE)
    kind = models.CharField(max_length=20, choices=BrandSuggestion.Kind, default="UNKNOWN")
    product = models.CharField(max_length=300, blank=True)
    excerpt = models.TextField(blank=True)
    timestamp_seconds = models.PositiveIntegerField(null=True, blank=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    reviewed_at = models.DateTimeField()
    api_metadata_expires_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "검수된 광고 근거"
        verbose_name_plural = "검수된 광고 근거"
        constraints = [
            models.UniqueConstraint(
                fields=["candidate", "company"], name="research_one_video_company"
            )
        ]


class CollectionJob(models.Model):
    class Status(models.TextChoices):
        QUEUED = "QUEUED", "수집 대기"
        RUNNING = "RUNNING", "수집 중"
        PARTIAL = "PARTIAL", "부분 완료"
        COMPLETE = "COMPLETE", "완료"
        STOPPED = "STOPPED", "중단"
        FAILED = "FAILED", "실패"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    kind = models.CharField(max_length=12, default="research")
    options = models.JSONField(default=dict)
    status = models.CharField(max_length=12, choices=Status, default=Status.QUEUED)
    # NULL은 비활성. UNIQUE로 전체 수집·보완 작업을 하나만 점유한다.
    active_key = models.PositiveSmallIntegerField(null=True, unique=True, default=1)
    lease_token = models.UUIDField(null=True, editable=False)
    lease_until = models.DateTimeField(null=True)
    checkpoint = models.JSONField(default=dict)
    stats = models.JSONField(default=dict)
    stop_requested = models.BooleanField(default=False)
    reason = models.CharField(max_length=48, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "광고주 수집 작업"
        verbose_name_plural = "광고주 수집 작업"


class CollectionBatch(models.Model):
    job = models.ForeignKey(CollectionJob, on_delete=models.CASCADE)
    key = models.UUIDField()
    digest = models.CharField(max_length=64)
    counts = models.JSONField(default=dict)
    received_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["job", "key"], name="research_batch_once")]
        indexes = [
            models.Index(
                fields=["-received_at"],
                condition=(
                    models.Q(counts__newly_public_videos__gt=0)
                    | models.Q(counts__updated_public_videos__gt=0)
                    | models.Q(counts__videos__gt=0)
                ),
                name="collection_public_receipt_time",
            )
        ]
        default_permissions = ("view",)


class CollectorState(models.Model):
    """비밀값 없이 내부 작업자의 판정 준비 상태만 기록한다."""

    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    policy_version = models.PositiveSmallIntegerField(default=0)
    extraction_approved = models.BooleanField(default=False)
    automatic_ready = models.BooleanField(default=False, db_default=False)
    seen_at = models.DateTimeField()

    class Meta:
        default_permissions = ()


class AutomaticSchedule(models.Model):
    id = models.PositiveSmallIntegerField(primary_key=True, default=1)
    next_run_at = models.DateTimeField(default=timezone.now)
    last_started_at = models.DateTimeField(null=True)

    class Meta:
        default_permissions = ()


class AutomaticBrand(models.Model):
    """브랜드와 운영 법인 연결. 회원/기업 소유권을 자동 추정하지 않는다."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    identity_key = models.CharField(max_length=64, unique=True)
    brand = models.CharField(max_length=120)
    company = models.ForeignKey(
        "matching.CompanyDirectoryEntry", on_delete=models.PROTECT, related_name="automatic_brands"
    )
    website = models.URLField(max_length=1000, blank=True)
    payload = models.JSONField(default=dict)
    logo = models.BinaryField(null=True)
    verified_at = models.DateTimeField()
    expires_at = models.DateTimeField()

    def save(self, *args, **kwargs):
        from .ppl_projection import refresh_categories

        using = kwargs.get("using") or self._state.db or "default"
        with transaction.atomic(using=using):
            super().save(*args, **kwargs)
            # The DB invalidates only relations whose classification input changed.
            refresh_categories(brand_id=self.pk, using=using)


class AutomaticIdentityAnchor(models.Model):
    """원문 없이 관측 홍보명·안내 범위의 식별 digest만 이어 간다. 소유권 증명이 아니다."""

    key = models.CharField(max_length=64, db_index=True)
    company = models.ForeignKey(
        "matching.CompanyDirectoryEntry",
        on_delete=models.PROTECT,
        related_name="youtube_identity_anchors",
    )
    kind = models.CharField(
        max_length=12,
        choices=[
            ("CHANNEL", "제작자 범위"),
            ("LINK", "안내 범위"),
            ("CHANNEL_HOST", "제작자·안내 호스트 범위"),
        ],
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["company", "key"], name="automatic_identity_anchor_once"
            )
        ]


class AutomaticEvidence(models.Model):
    evidence = models.OneToOneField(
        "matching.CompanyAdvertisingEvidence",
        on_delete=models.CASCADE,
        related_name="automatic_context",
    )
    candidate = models.ForeignKey("matching.AdvertisingCandidate", on_delete=models.PROTECT)
    brand = models.ForeignKey(AutomaticBrand, on_delete=models.PROTECT)
    product = models.CharField(max_length=300, blank=True)
    excerpt = models.TextField()
    # 홍보 대상을 설명하는 자유 키워드. 업종 같은 고정 분류 대신 검색·집계에 쓴다.
    # 이전 슬롯의 쓰기를 위해 DB 기본값을 둔다.
    keywords = models.JSONField(default=list, blank=True, db_default=Value([], JSONField()))
    source_field = models.CharField(max_length=32, blank=True, default="", db_default="")
    source_links = models.JSONField(default=list, blank=True, db_default=Value([], JSONField()))
    promoted_names = models.JSONField(default=list, blank=True, db_default=Value([], JSONField()))
    model = models.CharField(max_length=64, default="gpt-6-luna")
    policy_version = models.PositiveIntegerField(default=1)
    verified_at = models.DateTimeField()
    expires_at = models.DateTimeField()
    active = models.BooleanField(default=True)
    category_version = models.PositiveSmallIntegerField(
        default=0, db_default=0, db_index=True, editable=False
    )

    def save(self, *args, **kwargs):
        from .ppl_categories import CLASSIFICATION_VERSION
        from .ppl_projection import refresh_categories

        if kwargs.get("update_fields") is not None and not kwargs["update_fields"]:
            return super().save(*args, **kwargs)
        if self._state.adding:
            self.category_version = 0
        using = kwargs.get("using") or self._state.db or "default"
        with transaction.atomic(using=using):
            super().save(*args, **kwargs)
            refresh_categories(evidence_ids=[self.pk], using=using)
            self.category_version = CLASSIFICATION_VERSION

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["candidate", "brand"], name="automatic_one_video_brand")
        ]


class AutomaticEvidenceCategory(models.Model):
    """Rebuildable product fields; stores no source text or inferred company industry."""

    evidence = models.ForeignKey(
        AutomaticEvidence, on_delete=models.CASCADE, related_name="category_rows"
    )
    category = models.CharField(max_length=32)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["evidence", "category"], name="automatic_evidence_category_once"
            )
        ]
        indexes = [models.Index(fields=["category", "evidence"], name="automatic_category_lookup")]


class AutomaticDecision(models.Model):
    """원문을 장기 보관하지 않는 판정 감사 이력."""

    receipt = models.OneToOneField(CollectionBatch, on_delete=models.PROTECT)
    candidate = models.ForeignKey("matching.AdvertisingCandidate", on_delete=models.PROTECT)
    state = models.CharField(max_length=24)
    reason = models.CharField(max_length=64, blank=True)
    model = models.CharField(max_length=64, default="gpt-6-luna")
    policy_version = models.PositiveIntegerField(default=1)
    checked_at = models.DateTimeField()


class AutomaticObservation(models.Model):
    candidate = models.OneToOneField(
        "matching.AdvertisingCandidate",
        on_delete=models.CASCADE,
        related_name="automatic_observation",
    )
    state = models.CharField(max_length=24, default="HELD")
    reason = models.CharField(max_length=64, blank=True)
    digest = models.CharField(max_length=64)
    payload = models.JSONField(default=dict)
    checked_at = models.DateTimeField()
    expires_at = models.DateTimeField()


class OfficialSourceCandidate(models.Model):
    """Brand-owned manual research, never a VideoSnapshot or collection result."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    brand = models.CharField("브랜드", max_length=120)
    payload = models.JSONField("항목별 공식 출처 묶음", default=dict)
    digest = models.CharField(max_length=64, editable=False)
    identity_key = models.CharField(max_length=64, null=True, unique=True, editable=False)
    revision = models.PositiveIntegerField(default=0, editable=False)
    logo = models.BinaryField(null=True, blank=True, editable=False)
    status = models.CharField("처리 상태", max_length=16, default="HELD", editable=False)
    approved_review = models.ForeignKey(
        "OfficialSourceReview",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="approved_candidates",
        editable=False,
    )
    company = models.OneToOneField(
        "matching.CompanyDirectoryEntry",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="official_source_candidate",
        editable=False,
    )
    deleted_company = models.OneToOneField(
        "matching.CompanyDirectoryDeletion",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="official_candidate",
        editable=False,
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "공식 자료 광고주 후보"
        verbose_name_plural = "공식 자료 광고주 후보"
        default_permissions = ("add", "change", "view")
        ordering = ["brand", "id"]

    def __str__(self):
        return self.brand

    def clean(self):
        from .official_sources import validate_payload

        validate_payload(self.payload)


class OfficialSourceReview(models.Model):
    """Append-only intake/review snapshots; a changed proposal cannot rewrite approval."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    candidate = models.ForeignKey(
        OfficialSourceCandidate, on_delete=models.PROTECT, related_name="reviews"
    )
    revision = models.PositiveIntegerField()
    action = models.CharField(max_length=16)
    payload = models.JSONField()
    digest = models.CharField(max_length=64)
    logo = models.BinaryField(null=True, blank=True)
    holds = models.JSONField(default=list)
    reason = models.TextField(max_length=2000)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "공식 자료 검수 기록"
        verbose_name_plural = "공식 자료 검수 기록"
        default_permissions = ("view",)
        ordering = ["-created_at", "id"]

    def save(self, *args, **kwargs):
        from django.core.exceptions import ValidationError

        if not self._state.adding:
            raise ValidationError("검수 당시 기록은 수정할 수 없습니다.")
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.candidate} · {self.action} · v{self.revision}"
