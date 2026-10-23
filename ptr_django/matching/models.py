"""광고주 인증과 운영 매칭의 요청·동의·협의 기록을 보존한다."""

import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.db.models import F, Q
from django.utils import timezone

from compliance.advertiser_policy import advertiser_write

from .constants import PPL_TYPES
from .video_identity import canonical_identity_expression


class DiscoverySummary(models.Model):
    """숫자 전용 읽기 모델. 원문·회원 데이터는 저장하지 않는다."""

    key = models.CharField(max_length=64, primary_key=True)
    payload = models.JSONField(default=dict)
    computed_at = models.DateTimeField()


class BusinessAccount(models.Model):
    class Status(models.TextChoices):
        UNVERIFIED = "UNVERIFIED", "인증 전"
        WAITLIST = "WAITLIST", "광고주 확인 중"
        NEEDS_INFO = "NEEDS_INFO", "보완 필요"
        REVIEW_APPROVED = "REVIEW_APPROVED", "승인 완료"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, verbose_name="회원", on_delete=models.CASCADE
    )
    name = models.CharField("광고주명", max_length=120, blank=True)
    website = models.URLField("광고주 사이트", blank=True)
    pending_website = models.URLField("검수 대기 사이트", blank=True)
    representative = models.CharField("담당자 이름", max_length=80, blank=True)
    login_email = models.EmailField("연락 이메일", blank=True)
    contact_phone = models.CharField("담당자 전화번호", max_length=16, blank=True)
    contact_email = models.EmailField("담당자 이메일", blank=True)
    waitlist_requested_at = models.DateTimeField("상담 신청 시각", null=True, blank=True)
    status = models.CharField("인증 상태", max_length=24, choices=Status, default=Status.UNVERIFIED)
    review_note = models.TextField("광고주에 전달할 검수 안내", blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="검수 운영자",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="business_reviews",
    )
    reviewed_at = models.DateTimeField("검수 시각", null=True, blank=True)
    directory_registered_at = models.DateTimeField(
        "최초 광고주 승인 시각", null=True, blank=True, editable=False, db_index=True
    )
    started_at = models.DateTimeField("첫 이용 시작", null=True, blank=True)
    consented_at = models.DateTimeField("약관 동의 시각", null=True, blank=True)
    logo_required = models.BooleanField(default=True, db_default=True, editable=False)
    logo_registration_completed = models.BooleanField(
        default=False, db_default=False, editable=False
    )
    updated_at = models.DateTimeField("수정 시각", auto_now=True)

    def save(self, *args, **kwargs):
        # 최초 승인 이후 탐색 노출은 탈퇴로만 종료한다. 노출 토글을 추가하지 않는다.
        if self.status == self.Status.REVIEW_APPROVED and self.directory_registered_at is None:
            self.directory_registered_at = timezone.now()
            if kwargs.get("update_fields") is not None:
                kwargs["update_fields"] = set(kwargs["update_fields"]) | {"directory_registered_at"}
        return super().save(*args, **kwargs)

    @property
    def verified(self):
        return self.status == self.Status.REVIEW_APPROVED

    def __str__(self):
        return self.name or "광고주 정보 등록 전"

    class Meta:
        verbose_name = "광고주 인증"
        verbose_name_plural = "광고주 인증"
        constraints = [
            models.UniqueConstraint(
                fields=["login_email"],
                condition=~Q(login_email=""),
                name="one_business_per_login_email",
            )
        ]


class BusinessLogo(models.Model):
    """검증·축소한 기업 로고. 외부 URL을 수집하지 않고 DB 백업에 함께 보관한다."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    business = models.OneToOneField(BusinessAccount, on_delete=models.CASCADE, related_name="logo")
    content = models.BinaryField("로고 이미지")
    content_sha256 = models.CharField(max_length=64, editable=False, default="", db_default="")
    validation_seal = models.CharField(max_length=64, editable=False, default="", db_default="")
    version = models.UUIDField(default=uuid.uuid4, editable=False)
    updated_at = models.DateTimeField(auto_now=True)

    @transaction.atomic
    def save(self, *args, **kwargs):
        from .logo_integrity import validate_stored_logo, validation_seal

        self.content_sha256 = validate_stored_logo(self.content)
        self.validation_seal = validation_seal(
            self._meta.db_table, self.business_id, self.version, self.content_sha256
        )
        BusinessAccount.objects.select_for_update().get(pk=self.business_id)
        if kwargs.get("update_fields") is not None:
            kwargs["update_fields"] = set(kwargs["update_fields"]) | {
                "content_sha256",
                "validation_seal",
            }
        return super().save(*args, **kwargs)

    class Meta:
        verbose_name = "광고주 로고"
        verbose_name_plural = "광고주 로고"

    def __str__(self):
        return f"{self.business} 로고"


class CompanyDirectoryEntry(models.Model):
    """운영팀이 조사한 기업. 회원 인증·거래 주체와 분리한다."""

    class Status(models.TextChoices):
        DRAFT = "DRAFT", "초안"
        PUBLISHED = "PUBLISHED", "공개"
        HIDDEN = "HIDDEN", "비공개"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    class Origin(models.TextChoices):
        MANUAL = "MANUAL", "기존·운영 등록"
        YOUTUBE = "YOUTUBE", "YouTube 원문 광고주"

    origin = models.CharField(
        max_length=12, choices=Origin, default=Origin.MANUAL, db_default="MANUAL", editable=False
    )
    observed_identity_key = models.CharField(max_length=64, unique=True, null=True, editable=False)
    name = models.CharField("기업명", max_length=120)
    website = models.URLField("공식 사이트", max_length=1000, blank=True)
    description = models.CharField("공개 소개", max_length=300, blank=True)
    products = models.TextField("주요 사업·제품", blank=True, default="", db_default="")
    contact = models.CharField(
        "운영 연락처", max_length=1000, blank=True, default="", db_default=""
    )
    internal_note = models.TextField("내부 메모", blank=True)
    dedup_key = models.CharField(max_length=64, unique=True, null=True, editable=False)
    status = models.CharField(
        "공개 상태",
        max_length=12,
        choices=Status,
        default=Status.DRAFT,
        editable=False,
        db_index=True,
    )
    published_at = models.DateTimeField("최근 공개 시각", null=True, blank=True, editable=False)
    linked_business = models.OneToOneField(
        BusinessAccount,
        verbose_name="연결된 가입 광고주",
        null=True,
        blank=True,
        editable=False,
        on_delete=models.PROTECT,
        related_name="directory_entry",
    )
    linked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="연결 담당자",
        null=True,
        blank=True,
        editable=False,
        on_delete=models.SET_NULL,
        related_name="directory_links",
    )
    linked_at = models.DateTimeField("연결 시각", null=True, blank=True, editable=False)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="등록 담당자",
        null=True,
        blank=True,
        editable=False,
        on_delete=models.SET_NULL,
        related_name="directory_entries_created",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="수정 담당자",
        null=True,
        blank=True,
        editable=False,
        on_delete=models.SET_NULL,
        related_name="directory_entries_updated",
    )
    logo_required = models.BooleanField(default=True, db_default=True, editable=False)
    logo_registration_completed = models.BooleanField(
        default=False, db_default=False, editable=False
    )
    created_at = models.DateTimeField("등록 시각", auto_now_add=True)
    updated_at = models.DateTimeField("수정 시각", auto_now=True)

    def clean(self):
        from .directory_validation import checked_url, company_dedup_key

        self.name = self.name.strip()
        if not self.name:
            raise ValidationError({"name": "기업명을 입력해 주세요."})
        try:
            self.website = checked_url(self.website)
        except ValidationError as exc:
            raise ValidationError({"website": exc.messages}) from None
        self.dedup_key = company_dedup_key(self.name, self.website)
        if (
            self.dedup_key
            and type(self).objects.filter(dedup_key=self.dedup_key).exclude(pk=self.pk).exists()
        ):
            raise ValidationError("기업명과 사이트가 동일한 기업이 이미 등록되어 있습니다.")
        if (
            self.status == self.Status.PUBLISHED
            and self.origin != self.Origin.YOUTUBE
            and not self.website
        ):
            raise ValidationError({"website": "공개 기업의 공식 사이트를 등록해 주세요."})

    @advertiser_write()
    def save(self, *args, **kwargs):
        from .directory_validation import company_dedup_key

        self.name = self.name.strip()
        self.dedup_key = company_dedup_key(self.name, self.website)
        if self.status == self.Status.PUBLISHED and (
            self._state.adding
            or type(self).objects.filter(pk=self.pk).exclude(status=self.Status.PUBLISHED).exists()
        ):
            from automation.official_sources import validate_official_publication

            validate_official_publication(self)
        if kwargs.get("update_fields") is not None:
            kwargs["update_fields"] = set(kwargs["update_fields"]) | {"dedup_key"}
        return super().save(*args, **kwargs)

    def __str__(self):
        return self.name

    class Meta:
        verbose_name = "광고주 기업"
        verbose_name_plural = "광고주 기업"


class CompanyIdentityHandoffReview(models.Model):
    """영상 광고명의 사람 검증·같은 기업 ID 인계. 원문을 영구 복사하지 않는다."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.OneToOneField(
        CompanyDirectoryEntry, on_delete=models.PROTECT, related_name="identity_handoff"
    )
    business = models.ForeignKey(BusinessAccount, on_delete=models.PROTECT)
    source_identity_key = models.CharField(max_length=64)
    verified_name = models.CharField("독립 근거로 확인한 광고주명", max_length=120)
    verified_website = models.URLField("확인한 공식 사이트", max_length=1000)
    business_identity_hash = models.CharField(max_length=64)
    logo_sha256 = models.CharField(max_length=64)
    logo_version = models.UUIDField()
    evidence = models.TextField("광고명·가입 사업자 관계의 독립 검증 근거", max_length=2000)
    reason = models.TextField("인계 사유", max_length=1000)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("가입 인계 검수는 변경할 수 없는 기록입니다.")
        return super().save(*args, **kwargs)

    class Meta:
        default_permissions = ("view",)
        verbose_name = "영상 광고주 가입 인계 검수"
        verbose_name_plural = verbose_name


class DiscoveryRevision(models.Model):
    """Opaque per-source change tokens; never public content or viewer permissions.

    Tokens update in the source transaction. Keeping the latest token per source
    avoids a shared counter lock; hashing all tokens detects late commits too. Deleted
    source tombstones retain their token so the revision cannot move backwards.
    """

    key = models.CharField(max_length=64, primary_key=True, editable=False)
    catalog = models.BigIntegerField(default=0, editable=False)
    search = models.BigIntegerField(default=0, editable=False)

    class Meta:
        default_permissions = ()
        indexes = [
            models.Index(
                fields=["catalog"],
                condition=Q(catalog__gt=0) & ~Q(key="generation"),
                name="discovery_catalog_revision",
            ),
            models.Index(
                fields=["search"],
                condition=Q(search__gt=0) & ~Q(key="generation"),
                name="discovery_search_revision",
            ),
        ]


class DiscoveryTransactionRevision(models.Model):
    """Latest change tokens owned by each writing transaction, without shared locks."""

    id = models.CharField(max_length=20, primary_key=True, editable=False)
    catalog = models.BigIntegerField(default=0, editable=False)
    search = models.BigIntegerField(default=0, editable=False)

    class Meta:
        default_permissions = ()


class CompanyAdvertisingEvidence(models.Model):
    @advertiser_write()
    def save(self, *args, **kwargs):
        from compliance.advertiser_policy import remember_youtube_origin, youtube_evidence

        from .video_identity import canonical_video_id

        self.video_id = canonical_video_id(self.url) or ""
        if kwargs.get("update_fields") is not None:
            kwargs["update_fields"] = set(kwargs["update_fields"]) | {"video_id"}
        previous = type(self).objects.filter(pk=self.pk).first() if self.pk else None
        origins = {item.entry_id for item in (self, previous) if item and youtube_evidence(item)}
        for entry_id in sorted(origins):
            remember_youtube_origin(
                entry_id, using=kwargs.get("using") or self._state.db or "default"
            )
        return super().save(*args, **kwargs)

    class Source(models.TextChoices):
        YOUTUBE = "YOUTUBE", "YouTube 영상"
        TRANSPARENCY = "TRANSPARENCY", "광고 투명성 센터"
        OTHER = "OTHER", "기타"

    entry = models.ForeignKey(
        CompanyDirectoryEntry,
        verbose_name="기업",
        on_delete=models.CASCADE,
        related_name="evidence",
    )
    source = models.CharField("근거 출처", max_length=16, choices=Source)
    url = models.URLField("광고 근거 URL", max_length=1000)
    video_id = models.CharField(
        max_length=11, blank=True, default="", db_default="", db_index=True, editable=False
    )
    video_identity_current = models.GeneratedField(
        expression=canonical_identity_expression(),
        output_field=models.BooleanField(),
        db_persist=True,
    )
    checked_on = models.DateField("광고 이력 확인일", default=timezone.localdate)
    internal_note = models.TextField("근거 내부 메모", blank=True)
    title = models.CharField("영상 제목", max_length=300, blank=True, default="", db_default="")
    channel_name = models.CharField(
        "영상 채널명", max_length=200, blank=True, default="", db_default=""
    )
    published_on = models.DateField("영상 게시일", null=True, blank=True)
    candidate = models.ForeignKey(
        "AdvertisingCandidate",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="evidence",
    )

    def clean(self):
        from .directory_validation import checked_url

        try:
            self.url = checked_url(self.url)
        except ValidationError as exc:
            raise ValidationError({"url": exc.messages}) from None
        if self.checked_on and self.checked_on > timezone.localdate():
            raise ValidationError({"checked_on": "미래 날짜를 확인일로 입력할 수 없습니다."})

    def __str__(self):
        return f"{self.get_source_display()} · {self.checked_on}"

    class Meta:
        verbose_name = "광고 근거"
        verbose_name_plural = "광고 근거"
        ordering = ["-checked_on", "-pk"]
        indexes = [
            models.Index(
                fields=["id"],
                condition=Q(source="YOUTUBE", video_identity_current=False),
                name="ppl_identity_exceptions",
            )
        ]


class CompanyDirectoryLogo(models.Model):
    entry = models.OneToOneField(
        CompanyDirectoryEntry, on_delete=models.CASCADE, related_name="logo"
    )
    content = models.BinaryField("로고 이미지")
    content_sha256 = models.CharField(max_length=64, editable=False, default="", db_default="")
    validation_seal = models.CharField(max_length=64, editable=False, default="", db_default="")
    version = models.UUIDField(default=uuid.uuid4, editable=False)

    @transaction.atomic
    def save(self, *args, **kwargs):
        from .logo_integrity import validate_stored_logo, validation_seal

        self.content_sha256 = validate_stored_logo(self.content)
        self.validation_seal = validation_seal(
            self._meta.db_table, self.entry_id, self.version, self.content_sha256
        )
        CompanyDirectoryEntry.objects.select_for_update().get(pk=self.entry_id)
        if kwargs.get("update_fields") is not None:
            kwargs["update_fields"] = set(kwargs["update_fields"]) | {
                "content_sha256",
                "validation_seal",
            }
        return super().save(*args, **kwargs)

    class Meta:
        verbose_name = "미가입 기업 로고"
        verbose_name_plural = "미가입 기업 로고"


class CompanyLogoCandidate(models.Model):
    """출처와 검토 기록을 갖춘 로고 후보. 파일 등록은 공개 적용이 아니다."""

    class Status(models.TextChoices):
        PENDING = "PENDING", "검토 대기"
        APPROVED = "APPROVED", "적용 승인 · 미적용"
        APPLIED = "APPLIED", "적용 기록"
        REJECTED = "REJECTED", "제외"

    class Rights(models.TextChoices):
        UNKNOWN = "UNKNOWN", "사용 조건 미확인"
        RESTRICTED = "RESTRICTED", "승낙·권리 검토 대기"
        REVIEWED = "REVIEWED", "사용 범위 검토 기록 있음"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    entry = models.ForeignKey(
        CompanyDirectoryEntry,
        on_delete=models.CASCADE,
        related_name="logo_candidates",
        verbose_name="기업",
    )
    content = models.BinaryField("정규화된 후보 이미지", null=True, blank=True)
    source_url = models.URLField("원본 이미지 URL", max_length=1000)
    source_page_url = models.URLField("공식 출처 페이지", max_length=1000)
    usage_conditions = models.TextField("확인한 사용 조건·제한", max_length=2000, blank=True)
    rights_status = models.CharField(
        "사용 범위 검토 상태", max_length=16, choices=Rights, default=Rights.UNKNOWN
    )
    rights_basis = models.TextField("사용 범위 판단 근거·승낙 참조", max_length=2000, blank=True)
    status = models.CharField(
        "후보 상태", max_length=16, choices=Status, default=Status.PENDING, editable=False
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        on_delete=models.SET_NULL,
        related_name="logo_candidates_created",
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="logo_candidates_reviewed",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    applied_at = models.DateTimeField(null=True, blank=True)
    applied_version = models.UUIDField(null=True, blank=True, editable=False)
    approved_review = models.UUIDField("현재 승인 검수 기록", null=True, blank=True, editable=False)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "기업 로고 후보"
        verbose_name_plural = "기업 로고 후보"
        ordering = ["-created_at", "id"]
        default_permissions = ("add", "change", "view")

    def __str__(self):
        return f"{self.entry} · {self.get_status_display()}"

    def clean(self):
        from urllib.parse import urlsplit

        for key in ("source_url", "source_page_url"):
            try:
                url = urlsplit(getattr(self, key))
                valid = (
                    url.scheme in {"http", "https"}
                    and url.hostname
                    and not url.username
                    and not url.password
                )
            except ValueError:
                valid = False
            if not valid:
                raise ValidationError(
                    {key: "인증 정보가 없는 HTTP·HTTPS 출처 URL을 입력해 주세요."}
                )
        if self.rights_status == self.Rights.REVIEWED and not self.rights_basis.strip():
            raise ValidationError({"rights_basis": "검토한 사용 범위와 판단 근거를 기록해 주세요."})


class CompanyLogoReview(models.Model):
    """승인 당시 파일·출처·판단 근거를 이후 후보 편집과 분리해 보존한다."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    candidate = models.ForeignKey(
        CompanyLogoCandidate, on_delete=models.PROTECT, related_name="reviews"
    )
    content = models.BinaryField("승인 당시 정규화 이미지")
    content_sha256 = models.CharField("이미지 SHA256", max_length=64)
    source_url = models.URLField("승인 당시 원본 이미지 URL", max_length=1000)
    source_page_url = models.URLField("승인 당시 공식 출처 페이지", max_length=1000)
    usage_conditions = models.TextField("승인 당시 사용 조건·제한", max_length=2000, blank=True)
    rights_status = models.CharField(
        "승인 당시 사용 범위 상태", max_length=16, choices=CompanyLogoCandidate.Rights
    )
    rights_basis = models.TextField("승인 당시 사용 범위 판단 근거", max_length=2000)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        on_delete=models.SET_NULL,
        related_name="logo_review_records",
    )
    reviewed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = "로고 후보 검수 기록"
        verbose_name_plural = "로고 후보 검수 기록"
        ordering = ["-reviewed_at", "id"]
        default_permissions = ("view",)

    def __str__(self):
        return f"{self.candidate.entry} · {self.reviewed_at}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError(
                "승인 당시 검수 기록은 수정하지 않습니다. 새 검수를 기록해 주세요."
            )
        return super().save(*args, **kwargs)


class AdvertisingCandidate(models.Model):
    """CSV 수집 후보. 검수 전 기업이나 공개 근거로 사용하지 않는다."""

    class Status(models.TextChoices):
        NEW = "NEW", "검수 대기"
        REVIEWED = "REVIEWED", "검수 완료"
        IGNORED = "IGNORED", "제외"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    video_id = models.CharField("영상 ID", max_length=11, unique=True)
    url = models.URLField("영상 URL", max_length=1000)
    title = models.CharField("영상 제목", max_length=300, blank=True)
    channel_name = models.CharField("채널명", max_length=200, blank=True)
    published_on = models.DateField("게시일", null=True, blank=True)
    collected_at = models.DateTimeField("수집 시각", null=True, blank=True)
    estimated_advertisers = models.CharField("추정 광고주", max_length=1000, blank=True)
    excerpt = models.TextField("근거 발췌", blank=True)
    status = models.CharField("검수 상태", max_length=12, choices=Status, default=Status.NEW)
    imported_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="imported_ad_candidates",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "광고 영상 검수 후보"
        verbose_name_plural = "광고 영상 검수 후보"
        ordering = ["-created_at", "pk"]

    def __str__(self):
        return self.title or self.video_id


class OutreachRecord(models.Model):
    """실제로 수행한 기업 연락과 회신. 외부 발송을 실행하지 않는다."""

    class Method(models.TextChoices):
        EMAIL = "EMAIL", "이메일"
        PHONE = "PHONE", "전화"
        FORM = "FORM", "문의 폼"
        OTHER = "OTHER", "기타"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    advertiser = models.ForeignKey(
        CompanyDirectoryEntry,
        on_delete=models.PROTECT,
        related_name="outreach_records",
        verbose_name="광고주",
    )
    offer = models.ForeignKey(
        "MatchOffer",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="outreach_records",
        verbose_name="관련 제안",
    )
    method = models.CharField("연락 수단", max_length=12, choices=Method)
    contact = models.CharField("실제 연락처", max_length=1000)
    delivered_at = models.DateTimeField("실제 전달 시각", null=True, blank=True)
    responded_at = models.DateTimeField("회신 확인 시각", null=True, blank=True)
    response = models.TextField("기업 회신·내부 메모", blank=True)
    next_contact_at = models.DateTimeField("다음 연락 시점", null=True, blank=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        on_delete=models.SET_NULL,
        related_name="outreach_records",
    )
    client_key = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "기업 연락 기록"
        verbose_name_plural = "기업 연락 기록"
        ordering = ["-created_at", "pk"]

    def __str__(self):
        return f"{self.advertiser} · {self.get_method_display()}"


class ContactPreference(models.Model):
    """서비스 연락 수단이다. 인플루언서는 카카오 확인값, 광고주는 로그인
    이메일로 채운다. 회원이 직접 등록·수정하지 않는다."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, verbose_name="회원", on_delete=models.CASCADE
    )
    email = models.EmailField("서비스 이메일", blank=True)
    email_enabled = models.BooleanField("이메일 수신 허용", default=False)
    email_verified = models.BooleanField("이메일 확인", default=False)
    phone = models.CharField("연락 전화번호", max_length=16, blank=True)
    phone_source = models.CharField("전화번호 출처", max_length=16, blank=True)

    def __str__(self):
        return f"{self.user} · 서비스 연락처"

    class Meta:
        verbose_name = "서비스 연락처"
        verbose_name_plural = "서비스 연락처"


class BusinessAuthAttempt(models.Model):
    """광고주 이메일 인증의 시도 기록. 이메일 원문 대신 해시만 보존한다."""

    class Kind(models.TextChoices):
        LOGIN = "LOGIN", "로그인"
        SEND = "SEND", "메일 발송"

    email_hash = models.CharField("이메일 해시", max_length=64, db_index=True)
    kind = models.CharField("시도 종류", max_length=16, choices=Kind)
    success = models.BooleanField("성공", default=False)
    created_at = models.DateTimeField("시도 시각", auto_now_add=True, db_index=True)

    def __str__(self):
        return f"광고주 인증 시도 #{self.pk} · {self.get_kind_display()}"

    class Meta:
        verbose_name = "광고주 인증 시도"
        verbose_name_plural = "광고주 인증 시도"
        indexes = [models.Index(fields=["email_hash", "kind", "created_at"])]


class CollaborationProfile(models.Model):
    channel = models.OneToOneField(
        "creators.Channel",
        verbose_name="채널",
        on_delete=models.CASCADE,
        related_name="collaboration",
    )
    # 구 배포 슬롯의 롤백 호환용 저장 컬럼. 현재 노출 판정에는 사용하지 않는다.
    available = models.BooleanField("매칭 참여", default=False)
    # 업종 분류는 폐기했다. DB 기본값으로 이전 슬롯과 쓰기 호환을 유지한 뒤 후속 릴리스에서 컬럼을 삭제한다.
    # Python 기본값도 두어 0050 적용 전 스키마에서도 빈 문자열을 명시해 저장한다.
    categories = models.CharField(
        "이전 협업 가능 업종",
        max_length=300,
        blank=True,
        editable=False,
        default="",
        db_default="",
    )
    excluded_categories = models.CharField(
        "이전 제외 업종",
        max_length=300,
        blank=True,
        editable=False,
        default="",
        db_default="",
    )
    formats = models.CharField("이전 콘텐츠 형식", max_length=120, blank=True, editable=False)
    availability = models.CharField("이전 가능 일정", max_length=300, blank=True, editable=False)
    notes = models.TextField("이전 협업 조건", blank=True, editable=False)
    # 구 범위 계약 잔재. 유형별 단일가(CollaborationPrice)로 이전 중이며 후속 마이그레이션에서 제거한다.
    minimum_fee = models.PositiveBigIntegerField("최소 희망 보수(원)", default=0)
    maximum_fee = models.PositiveBigIntegerField("최대 희망 보수(원)", null=True, blank=True)
    consented_at = models.DateTimeField("조건 공유 동의 시각", null=True, blank=True)
    analytics_consent_version = models.CharField("탐색 분석 동의 버전", max_length=32, blank=True)
    analytics_consented_at = models.DateTimeField("탐색 분석 동의 시각", null=True, blank=True)
    # 구 슬롯 롤백 호환용. 노출 판정·변경 API·Admin 동작에서 사용하지 않는다.
    discovery_paused_at = models.DateTimeField("광고주 탐색 숨김 시각", null=True, blank=True)
    # 등록된 채널은 탈퇴 전까지 항상 탐색에 노출한다. 숨김·조건 삭제를 추가하지 않는다.
    # 수집 동의·연결 상태와 새 협업 자격은 별도로 판정한다.
    onboarded_at = models.DateTimeField("매칭 조건 최초 등록 시각", null=True, blank=True)
    updated_at = models.DateTimeField("수정 시각", auto_now=True)

    def __str__(self):
        return self.channel.metadata.get("title", "채널")

    class Meta:
        verbose_name = "인플루언서 협업 조건"
        verbose_name_plural = "인플루언서 협업 조건"
        # 디렉터리는 동의된 조건을 수정 시각 역순으로 읽는다.
        indexes = [
            models.Index(fields=["consented_at", "updated_at"], name="collab_consent_updated"),
        ]


class CollaborationPrice(models.Model):
    """채널의 PPL 유형별 단일 확정가. 광고주 탐색의 1행이 된다."""

    profile = models.ForeignKey(
        CollaborationProfile,
        verbose_name="협업 조건",
        on_delete=models.CASCADE,
        related_name="prices",
    )
    ppl_type = models.CharField(
        "PPL 유형",
        max_length=16,
        choices=[(code, spec["label"]) for code, spec in PPL_TYPES.items()],
    )
    amount = models.PositiveBigIntegerField("확정가(원)")
    updated_at = models.DateTimeField("수정 시각", auto_now=True)

    def __str__(self):
        return f"{self.profile} · {self.get_ppl_type_display()} {self.amount:,}원"

    class Meta:
        verbose_name = "인플루언서 유형별 확정가"
        verbose_name_plural = "인플루언서 유형별 확정가"
        # 디렉터리 필터·금액 정렬은 (ppl_type, amount)로 읽는다.
        indexes = [
            models.Index(fields=["ppl_type", "amount"], name="price_type_amount"),
        ]
        constraints = [
            models.UniqueConstraint(fields=["profile", "ppl_type"], name="one_price_per_ppl_type")
        ]


class ChannelAudienceSlice(models.Model):
    """90일 연령×성별 집계의 검색용 사본. 원본과 동의는 별도로 검사한다."""

    channel = models.ForeignKey(
        "creators.Channel", on_delete=models.CASCADE, related_name="audience_slices"
    )
    age_group = models.CharField(max_length=16)
    gender = models.CharField(max_length=24)
    percentage = models.FloatField()
    collected_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["channel", "age_group", "gender"], name="one_audience_slice"
            )
        ]
        indexes = [
            models.Index(fields=["age_group", "gender", "channel"], name="audience_target_lookup"),
            models.Index(fields=["collected_at"], name="audience_slice_collected"),
        ]


class ChatSession(models.Model):
    """협업 수명과 독립적인 두 회원의 영구 대화방."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    first = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="first_chat_sessions"
    )
    second = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="second_chat_sessions"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def submissions(self):
        return Submission.objects.filter(offer__chat_session=self)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["first", "second"], name="one_chat_session_per_pair"),
            models.CheckConstraint(
                condition=Q(first__lt=F("second")), name="chat_session_ordered_pair"
            ),
        ]


class ChatSessionMember(models.Model):
    session = models.ForeignKey(ChatSession, on_delete=models.CASCADE, related_name="members")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    last_read_id = models.BigIntegerField(default=0)
    archived = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["session", "user"], name="one_chat_session_member")
        ]


class MatchOffer(models.Model):
    class Status(models.TextChoices):
        DRAFT = "DRAFT", "운영 초안"
        APPLIED = "APPLIED", "제안 접수"
        SENT = "SENT", "참여 의향 확인 중"
        INTERESTED = "INTERESTED", "참여 의향 확인"
        COUNTER = "COUNTER", "조건 변경 요청"
        DECLINED = "DECLINED", "거절"
        SELECTED = "SELECTED", "광고주 협의 요청"
        CONFIRMED = "CONFIRMED", "조건 확정"
        EXPIRED = "EXPIRED", "응답 기한 만료"
        WITHDRAWN = "WITHDRAWN", "제안 종료"

    class Progress(models.TextChoices):
        NONE = "NONE", "조건 협의"
        BRIEF = "BRIEF", "가이드 확인"
        PRODUCTION = "PRODUCTION", "제작 중"
        REVIEW = "REVIEW", "검수 중"
        SCHEDULED = "SCHEDULED", "공개 예정"
        LIVE = "LIVE", "공개됨"
        SETTLED = "SETTLED", "정산 확인됨"

    chat_session = models.ForeignKey(
        "ChatSession", null=True, blank=True, on_delete=models.SET_NULL, related_name="offers"
    )

    class Source(models.TextChoices):
        OPERATOR_SOURCED = "OPERATOR_SOURCED", "운영 섭외"
        CREATOR_APPLIED = "CREATOR_APPLIED", "인플루언서 지원"
        BUSINESS_SOURCED = "BUSINESS_SOURCED", "광고주 직접 제안"
        CREATOR_PITCHED = "CREATOR_PITCHED", "인플루언서 역제안"

    id = models.UUIDField("제안 ID", primary_key=True, default=uuid.uuid4, editable=False)
    advertiser = models.ForeignKey(
        CompanyDirectoryEntry,
        on_delete=models.PROTECT,
        related_name="offers",
        verbose_name="광고주",
    )
    product_name = models.CharField(
        "브랜드·제품", max_length=120, blank=True, default="", db_default=""
    )
    product_url = models.URLField("제품 URL", blank=True, default="", db_default="")
    deliverables = models.TextField("산출물·필수 메시지", blank=True, default="", db_default="")
    rights = models.TextField("콘텐츠 활용 범위", blank=True, default="", db_default="")
    revisions = models.PositiveSmallIntegerField("검수·수정 횟수", default=1, db_default=1)
    operator = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="managed_offers",
        verbose_name="담당 운영자",
    )
    next_update_at = models.DateTimeField("다음 연락 시점", null=True, blank=True)
    delivered_at = models.DateTimeField("기업 전달 시각", null=True, blank=True)
    responded_at = models.DateTimeField("기업 응답 확인 시각", null=True, blank=True)
    closed_at = models.DateTimeField("제안 종료 시각", null=True, blank=True, db_index=True)
    delivery_consented_at = models.DateTimeField("기업 전달 동의 시각", null=True, blank=True)
    channel = models.ForeignKey(
        "creators.Channel",
        verbose_name="채널",
        on_delete=models.CASCADE,
        related_name="match_offers",
    )
    status = models.CharField("제안 상태", max_length=24, choices=Status, default=Status.DRAFT)
    source = models.CharField(
        "제안 출처", max_length=16, choices=Source, default=Source.OPERATOR_SOURCED
    )
    proposed_fee = models.PositiveBigIntegerField("이전 제안 보수(원)", default=0, editable=False)
    proposed_fee_min = models.PositiveBigIntegerField("제안 보수 최소(원)", default=0, db_default=0)
    proposed_fee_max = models.PositiveBigIntegerField(
        "제안 보수 최대(원)", default=0, null=True, blank=True
    )
    # 구 범위 계약 잔재. 단일 확정가(creator_fee)로 이전 중이며 후속 마이그레이션에서 제거한다.
    creator_fee_min = models.PositiveBigIntegerField(
        "인플루언서 희망 보수 최소(원)", null=True, blank=True
    )
    creator_fee_max = models.PositiveBigIntegerField(
        "인플루언서 희망 보수 최대(원)", null=True, blank=True
    )
    creator_fee = models.PositiveBigIntegerField("인플루언서 희망 보수(원)", null=True, blank=True)
    ppl_type = models.CharField(
        "PPL 유형",
        max_length=16,
        choices=[(code, spec["label"]) for code, spec in PPL_TYPES.items()],
        null=True,
        blank=True,
    )
    idea = models.TextField("콘텐츠 아이디어·응답", blank=True)
    available_schedule = models.CharField("인플루언서 가능 일정", max_length=300, blank=True)
    operator_note = models.TextField("인플루언서에게 전달할 제안 안내", blank=True)
    business_note = models.TextField("광고주가 전달할 제안 메시지", blank=True)
    shared_fields = models.JSONField("광고주 공유 승인 항목", default=list)
    share_consented_at = models.DateTimeField("광고주 공유 동의 시각", null=True, blank=True)
    creator_contact_consent = models.BooleanField("인플루언서 연락처 공유 동의", default=False)
    business_contact_consent = models.BooleanField("광고주 연락처 공유 동의", default=False)
    final_terms = models.TextField("최종 거래 조건", blank=True)
    terms_version = models.PositiveIntegerField("거래 조건 버전", default=0)
    business_approved_version = models.PositiveIntegerField("광고주 승인 버전", default=0)
    creator_approved_version = models.PositiveIntegerField("인플루언서 승인 버전", default=0)
    confirmed_at = models.DateTimeField("조건 확정 시각", null=True, blank=True)
    progress = models.CharField(
        "협업 진행 단계", max_length=16, choices=Progress, default=Progress.NONE
    )
    expires_at = models.DateTimeField("제안 응답 기한", null=True, blank=True)
    client_key = models.CharField("보낸 쪽 중복 방지 키", max_length=64, blank=True, db_default="")
    created_at = models.DateTimeField("생성 시각", auto_now_add=True)
    updated_at = models.DateTimeField("수정 시각", auto_now=True)

    def save(self, *args, **kwargs):
        # 신 코드에서 구 컬럼까지 저장할 때 stale 객체 값으로 범위를 되돌리지 않는다.
        # 구 슬롯의 쓰기는 DB 트리거가 역방향으로 동기화한다.
        update_fields = kwargs.get("update_fields")
        if update_fields is None or {"proposed_fee_min", "proposed_fee_max"}.intersection(
            update_fields
        ):
            self.proposed_fee = (
                self.proposed_fee_max
                if self.proposed_fee_max is not None
                else self.proposed_fee_min
            )
            if update_fields is not None:
                kwargs["update_fields"] = {*update_fields, "proposed_fee"}
        if self.closed_at is None and self.status in {"DECLINED", "WITHDRAWN", "EXPIRED"}:
            self.closed_at = timezone.now()
            if kwargs.get("update_fields") is not None:
                kwargs["update_fields"] = {*kwargs["update_fields"], "closed_at"}
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.advertiser} · {self.channel.metadata.get('title', '채널')}"

    @property
    def business(self):
        return self.advertiser.linked_business

    class Meta:
        verbose_name = "섭외·매칭 제안"
        verbose_name_plural = "섭외·매칭 제안"
        # 만료 스윕은 (status, expires_at), 목록·집계는 기업·채널별
        # (status, created_at), 역제안 조회는 (source, created_at)로 읽는다.
        indexes = [
            models.Index(fields=["status", "expires_at"], name="offer_status_expires"),
            models.Index(
                fields=["advertiser", "status", "created_at"], name="offer_advertiser_status"
            ),
            models.Index(fields=["channel", "status", "created_at"], name="offer_channel_status"),
            models.Index(fields=["source", "created_at"], name="offer_source_created"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["advertiser", "channel"],
                condition=Q(closed_at__isnull=True)
                & ~Q(status__in=["DECLINED", "WITHDRAWN", "EXPIRED"])
                & ~Q(progress="SETTLED"),
                name="one_active_offer_per_company_channel",
            ),
            models.UniqueConstraint(
                fields=["channel", "client_key"],
                condition=Q(client_key__gt=""),
                name="one_matching_offer_per_channel_client_key",
            ),
        ]


class InquiryThread(models.Model):
    """기업·채널에 직접 연결된 조건 미정 문의."""

    chat_session = models.ForeignKey(
        "ChatSession", null=True, blank=True, on_delete=models.SET_NULL, related_name="inquiries"
    )

    class Status(models.TextChoices):
        OPEN = "OPEN", "문의 중"
        CLOSED = "CLOSED", "문의 종료"
        LINKED = "LINKED", "협업으로 연결"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    advertiser = models.ForeignKey(
        CompanyDirectoryEntry, on_delete=models.PROTECT, related_name="inquiries"
    )
    channel = models.ForeignKey(
        "creators.Channel", on_delete=models.CASCADE, related_name="inquiries"
    )
    offer = models.ForeignKey(
        MatchOffer, null=True, blank=True, on_delete=models.PROTECT, related_name="inquiries"
    )
    started_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    status = models.CharField(max_length=12, choices=Status, default=Status.OPEN)
    ppl_type = models.CharField(
        max_length=16,
        blank=True,
        choices=[(code, spec["label"]) for code, spec in PPL_TYPES.items()],
    )
    reference_price = models.PositiveBigIntegerField(null=True, blank=True)
    replied_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "협업 문의"
        verbose_name_plural = "협업 문의"
        constraints = [
            models.UniqueConstraint(
                fields=["advertiser", "channel"],
                condition=Q(status="OPEN"),
                name="one_open_company_inquiry",
            ),
            models.CheckConstraint(
                condition=Q(status="LINKED", offer__isnull=False)
                | (~Q(status="LINKED") & Q(offer__isnull=True)),
                name="inquiry_linked_offer",
            ),
        ]
        indexes = [
            models.Index(
                fields=["advertiser", "status", "updated_at"], name="inquiry_company_status"
            ),
            models.Index(fields=["channel", "status", "updated_at"]),
        ]

    def __str__(self):
        return f"{self.advertiser} · {self.channel} · {self.get_status_display()}"


class SchedulePlan(models.Model):
    """운영자가 제안하고 양측이 확인하는 협업 단계별 기한 버전."""

    offer = models.ForeignKey(
        MatchOffer,
        verbose_name="협업",
        on_delete=models.CASCADE,
        related_name="schedule_plans",
    )
    version = models.PositiveIntegerField("일정 버전", default=0)
    brief_due_at = models.DateTimeField("가이드 전달 기한", null=True, blank=True)
    plan_due_at = models.DateTimeField("기획안 제출 기한", null=True, blank=True)
    plan_review_due_at = models.DateTimeField("기획안 검수 기한", null=True, blank=True)
    draft_due_at = models.DateTimeField("초안 제출 기한", null=True, blank=True)
    draft_review_due_at = models.DateTimeField("초안 검수 기한", null=True, blank=True)
    publication_due_at = models.DateTimeField("공개 기한", null=True, blank=True)
    settlement_due_at = models.DateTimeField("외부 지급 보고 기한", null=True, blank=True)
    note = models.CharField("변경 사유·안내", max_length=300, blank=True)
    proposed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="제안자",
        null=True,
        on_delete=models.SET_NULL,
    )
    business_approved_at = models.DateTimeField("광고주 확인 시각", null=True, blank=True)
    creator_approved_at = models.DateTimeField("인플루언서 확인 시각", null=True, blank=True)
    created_at = models.DateTimeField("제안 시각", auto_now_add=True)

    def __str__(self):
        return f"{self.offer} · 일정 v{self.version}"

    class Meta:
        verbose_name = "협업 일정안"
        verbose_name_plural = "협업 일정안"
        ordering = ["version"]
        constraints = [
            models.UniqueConstraint(
                fields=["offer", "version"], name="one_schedule_plan_per_version"
            )
        ]

    @property
    def confirmed(self):
        return bool(self.business_approved_at and self.creator_approved_at)


class Message(models.Model):
    """협업 대화의 한 항목. 일반 편집은 막고 개인정보 파기 절차로 삭제한다."""

    session = models.ForeignKey(
        "ChatSession", null=True, blank=True, on_delete=models.CASCADE, related_name="messages"
    )

    class Kind(models.TextChoices):
        TEXT = "TEXT", "메시지"
        SYSTEM = "SYSTEM", "진행 기록"
        CARD = "CARD", "진행 카드"

    offer = models.ForeignKey(
        MatchOffer,
        verbose_name="협업",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="messages",
    )
    inquiry = models.ForeignKey(
        InquiryThread, null=True, blank=True, on_delete=models.CASCADE, related_name="messages"
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="작성자",
        null=True,
        on_delete=models.SET_NULL,
    )
    side = models.CharField(
        "작성 주체",
        max_length=16,
        choices=[("business", "광고주"), ("creator", "인플루언서"), ("operator", "포투런")],
    )
    kind = models.CharField("항목 종류", max_length=12, choices=Kind, default=Kind.TEXT)
    text = models.TextField("내용")
    reply_to = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="replies"
    )
    payload = models.JSONField("카드·기록 데이터", default=dict)
    client_key = models.CharField("보낸 쪽 중복 방지 키", max_length=64, blank=True)
    created_at = models.DateTimeField("작성 시각", auto_now_add=True)

    def __str__(self):
        return f"{self.offer or self.inquiry} · {self.get_kind_display()} #{self.pk or '새 항목'}"

    class Meta:
        verbose_name = "협업 대화"
        verbose_name_plural = "협업 대화"
        ordering = ["id"]
        indexes = [
            models.Index(fields=["offer", "id"]),
            models.Index(fields=["inquiry", "id"]),
            models.Index(fields=["session", "id"]),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["session", "author", "client_key"],
                condition=Q(
                    session__isnull=False,
                    offer__isnull=True,
                    inquiry__isnull=True,
                    client_key__gt="",
                ),
                name="one_session_message_client_key",
            ),
            models.UniqueConstraint(
                fields=["inquiry", "author", "client_key"],
                condition=Q(client_key__gt=""),
                name="one_inquiry_message_client_key",
            ),
            models.CheckConstraint(
                condition=Q(offer__isnull=False, inquiry__isnull=True)
                | Q(offer__isnull=True, inquiry__isnull=False)
                | Q(session__isnull=False, offer__isnull=True, inquiry__isnull=True),
                name="message_one_parent",
            ),
            models.UniqueConstraint(
                fields=["offer", "author", "client_key"],
                condition=Q(client_key__gt=""),
                name="one_matching_message_per_client_key",
            ),
        ]


class RoomFile(models.Model):
    """방 참여자만 내려받는 첨부 자료. 목적·보존기간 종료 시 파기한다."""

    session = models.ForeignKey(
        "ChatSession", null=True, blank=True, on_delete=models.CASCADE, related_name="files"
    )

    id = models.UUIDField("파일 ID", primary_key=True, default=uuid.uuid4, editable=False)
    offer = models.ForeignKey(
        MatchOffer,
        verbose_name="협업",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="files",
    )
    inquiry = models.ForeignKey(
        InquiryThread, null=True, blank=True, on_delete=models.CASCADE, related_name="files"
    )
    uploader = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="업로더",
        null=True,
        on_delete=models.SET_NULL,
    )
    filename = models.CharField("파일명", max_length=120)
    content_type = models.CharField("콘텐츠 유형", max_length=64)
    content = models.BinaryField("파일 내용")
    size = models.PositiveIntegerField("파일 크기")
    message = models.ForeignKey(
        Message,
        verbose_name="첨부 메시지",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="files",
    )
    created_at = models.DateTimeField("업로드 시각", auto_now_add=True)

    def __str__(self):
        return f"{self.offer or self.inquiry} · {self.filename}"

    class Meta:
        verbose_name = "협업 첨부 자료"
        verbose_name_plural = "협업 첨부 자료"
        constraints = [
            models.CheckConstraint(
                condition=Q(offer__isnull=False, inquiry__isnull=True)
                | Q(offer__isnull=True, inquiry__isnull=False)
                | Q(session__isnull=False, offer__isnull=True, inquiry__isnull=True),
                name="roomfile_one_parent",
            ),
        ]


class QuickPhrase(models.Model):
    """협업 대화 입력창에서 바로 넣는 사용자별 자주 쓰는 문구."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="회원",
        on_delete=models.CASCADE,
        related_name="quick_phrases",
    )
    surface = models.CharField(
        "사용 화면",
        max_length=16,
        choices=[("business", "광고주"), ("creator", "인플루언서")],
    )
    text = models.CharField("문구", max_length=200)
    created_at = models.DateTimeField("생성 시각", auto_now_add=True)

    def __str__(self):
        return f"{self.user} · {self.get_surface_display()} · {self.text[:30]}"

    class Meta:
        verbose_name = "자주 쓰는 문구"
        verbose_name_plural = "자주 쓰는 문구"
        constraints = [
            models.UniqueConstraint(
                fields=["user", "surface", "text"], name="one_phrase_per_surface_text"
            )
        ]


class RoomReadCursor(models.Model):
    """참여자별 협업 대화 읽음 위치."""

    offer = models.ForeignKey(
        MatchOffer,
        null=True,
        blank=True,
        verbose_name="협업",
        on_delete=models.CASCADE,
        related_name="read_cursors",
    )
    inquiry = models.ForeignKey(
        InquiryThread, null=True, blank=True, on_delete=models.CASCADE, related_name="read_cursors"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="회원", on_delete=models.CASCADE
    )
    last_read_id = models.BigIntegerField("마지막으로 읽은 메시지 ID", default=0)
    updated_at = models.DateTimeField("갱신 시각", auto_now=True)

    def __str__(self):
        return f"{self.offer or self.inquiry} · {self.user} 읽음 위치"

    class Meta:
        verbose_name = "대화 읽음 위치"
        verbose_name_plural = "대화 읽음 위치"
        constraints = [
            models.UniqueConstraint(fields=["inquiry", "user"], name="one_read_cursor_per_inquiry"),
            models.CheckConstraint(
                condition=Q(offer__isnull=False, inquiry__isnull=True)
                | Q(offer__isnull=True, inquiry__isnull=False),
                name="roomreadcursor_one_parent",
            ),
            models.UniqueConstraint(
                fields=["offer", "user"], name="one_read_cursor_per_room_member"
            ),
        ]


class Brief(models.Model):
    """광고주가 전달하고 인플루언서가 확인하는 제작 가이드 버전."""

    offer = models.ForeignKey(
        MatchOffer, verbose_name="협업", on_delete=models.CASCADE, related_name="briefs"
    )
    version = models.PositiveIntegerField("가이드 버전")
    key_points = models.TextField("소구 포인트·핵심 키워드", blank=True)
    required = models.TextField("필수 메시지·광고 표기", blank=True)
    forbidden = models.TextField("금지 표현·주의 사항", blank=True)
    notes = models.TextField("제품 발송·촬영·일정 안내", blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="작성자",
        null=True,
        on_delete=models.SET_NULL,
    )
    created_by_side = models.CharField(
        "작성 주체",
        max_length=16,
        choices=[("business", "광고주"), ("operator", "포투런")],
    )
    acknowledged_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="확인자",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="acknowledged_briefs",
    )
    acknowledged_at = models.DateTimeField("확인 시각", null=True, blank=True)
    created_at = models.DateTimeField("작성 시각", auto_now_add=True)

    def __str__(self):
        return f"{self.offer} · 제작 가이드 v{self.version}"

    class Meta:
        verbose_name = "제작 가이드"
        verbose_name_plural = "제작 가이드"
        constraints = [
            models.UniqueConstraint(fields=["offer", "version"], name="one_brief_per_version")
        ]


class Submission(models.Model):
    """기획안·가편집본 등 검수를 위해 인플루언서가 제출한 산출물 버전."""

    class Kind(models.TextChoices):
        PLAN = "PLAN", "기획안·콘티"
        DRAFT = "DRAFT", "영상 초안"

    class Status(models.TextChoices):
        SUBMITTED = "SUBMITTED", "검수 대기"
        CHANGES_REQUESTED = "CHANGES_REQUESTED", "수정 요청"
        APPROVED = "APPROVED", "승인"

    offer = models.ForeignKey(
        MatchOffer,
        verbose_name="협업",
        on_delete=models.CASCADE,
        related_name="submissions",
    )
    kind = models.CharField("산출물 종류", max_length=12, choices=Kind)
    version = models.PositiveIntegerField("제출 버전")
    url = models.URLField("일부공개 영상·자료 링크", blank=True)
    note = models.TextField("제출 메모", blank=True)
    status = models.CharField("검수 상태", max_length=20, choices=Status, default=Status.SUBMITTED)
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="제출자",
        null=True,
        on_delete=models.SET_NULL,
    )
    review_note = models.TextField("검수 의견", blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="검수자",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="reviewed_submissions",
    )
    reviewed_at = models.DateTimeField("검수 시각", null=True, blank=True)
    created_at = models.DateTimeField("제출 시각", auto_now_add=True)

    def __str__(self):
        return f"{self.offer} · {self.get_kind_display()} v{self.version}"

    class Meta:
        verbose_name = "검수 제출물"
        verbose_name_plural = "검수 제출물"
        constraints = [
            models.UniqueConstraint(
                fields=["offer", "kind", "version"], name="one_submission_per_version"
            )
        ]


class ReviewComment(models.Model):
    """제출물에 다는 타임코드 기반 검수 의견. 해결 여부를 추적한다."""

    class Kind(models.TextChoices):
        REQUIRED = "REQUIRED", "필수 수정"
        SUGGESTION = "SUGGESTION", "권고"
        QUESTION = "QUESTION", "질문"

    submission = models.ForeignKey(
        Submission,
        verbose_name="제출물",
        on_delete=models.CASCADE,
        related_name="comments",
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="작성자",
        null=True,
        on_delete=models.SET_NULL,
    )
    side = models.CharField(
        "작성 주체",
        max_length=16,
        choices=[("business", "광고주"), ("creator", "인플루언서"), ("operator", "포투런")],
    )
    seconds = models.PositiveIntegerField("영상 위치(초)", null=True, blank=True)
    kind = models.CharField("의견 종류", max_length=12, choices=Kind, default=Kind.REQUIRED)
    text = models.TextField("의견 내용")
    resolved = models.BooleanField("반영 완료", default=False)
    created_at = models.DateTimeField("작성 시각", auto_now_add=True)

    def __str__(self):
        return f"{self.submission} · {self.get_kind_display()} #{self.pk or '새 항목'}"

    class Meta:
        verbose_name = "검수 의견"
        verbose_name_plural = "검수 의견"


class Publication(models.Model):
    """콘텐츠 공개 확인 기록. URL과 광고 표기 체크를 보존한다."""

    offer = models.OneToOneField(
        MatchOffer,
        verbose_name="협업",
        on_delete=models.CASCADE,
        related_name="publication",
    )
    url = models.URLField("공개 콘텐츠 링크")
    video_id = models.CharField("유튜브 영상 ID", max_length=64, blank=True)
    metrics = models.JSONField("공개 성과(조회수·좋아요·댓글)", default=dict)
    metrics_at = models.DateTimeField("성과 집계 시각", null=True, blank=True)
    published_at = models.DateTimeField("공개 시각", null=True, blank=True)
    checks = models.JSONField("공개 확인 항목", default=dict)
    reported_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="공개 등록자",
        null=True,
        on_delete=models.SET_NULL,
    )
    confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="운영 확인자",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="confirmed_publications",
    )
    confirmed_at = models.DateTimeField("운영 확인 시각", null=True, blank=True)
    created_at = models.DateTimeField("등록 시각", auto_now_add=True)

    def __str__(self):
        return f"{self.offer} · 공개 확인"

    class Meta:
        verbose_name = "공개 확인"
        verbose_name_plural = "공개 확인"


class Settlement(models.Model):
    """외부에서 진행한 지급의 완료 확인 기록."""

    class Status(models.TextChoices):
        PENDING = "PENDING", "지급 대기"
        PAID = "PAID", "지급 완료 보고"
        CONFIRMED = "CONFIRMED", "수령 확인"

    offer = models.OneToOneField(
        MatchOffer,
        verbose_name="협업",
        on_delete=models.CASCADE,
        related_name="settlement",
    )
    status = models.CharField("정산 상태", max_length=12, choices=Status, default=Status.PENDING)
    amount = models.PositiveBigIntegerField("지급액(원)", null=True, blank=True)
    note = models.TextField("지급 조건 메모", blank=True)
    reported_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="지급 보고자",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="reported_settlements",
    )
    reported_at = models.DateTimeField("지급 보고 시각", null=True, blank=True)
    confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="수령 확인자",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="confirmed_settlements",
    )
    confirmed_at = models.DateTimeField("수령 확인 시각", null=True, blank=True)
    created_at = models.DateTimeField("생성 시각", auto_now_add=True)

    def __str__(self):
        return f"{self.offer} · {self.get_status_display()}"

    class Meta:
        verbose_name = "정산 확인"
        verbose_name_plural = "정산 확인"


class Notification(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="회원", on_delete=models.CASCADE
    )
    surface = models.CharField(
        "알림 화면",
        max_length=16,
        choices=[("business", "광고주"), ("creator", "인플루언서")],
    )
    text = models.CharField("알림 내용", max_length=300)
    target = models.CharField("이동할 화면", max_length=64, blank=True)
    read_at = models.DateTimeField("읽은 시각", null=True, blank=True)
    created_at = models.DateTimeField("생성 시각", auto_now_add=True)
    email_status = models.CharField("이메일 상태", max_length=16, default="PENDING")
    email_attempts = models.PositiveSmallIntegerField("이메일 시도 횟수", default=0)
    next_email_at = models.DateTimeField("다음 이메일 시도 시각", null=True, blank=True)

    def __str__(self):
        return f"{self.user} · {self.text[:50]}"

    class Meta:
        verbose_name = "매칭 알림"
        verbose_name_plural = "매칭 알림"
        # 알림함은 (user, surface, id), 이메일 큐는
        # (email_status, next_email_at, created_at), 90일 정리는 created_at으로 읽는다.
        indexes = [
            models.Index(fields=["user", "surface", "id"], name="notif_user_surface"),
            models.Index(
                fields=["email_status", "next_email_at", "created_at"],
                name="notif_email_queue",
            ),
            models.Index(fields=["created_at"], name="notif_created"),
        ]


class OperatorAlert(models.Model):
    """가입·승인 등 운영 상태 전이를 Slack으로 보내는 트랜잭션 아웃박스."""

    class Kind(models.TextChoices):
        BUSINESS_WAITLIST = "BUSINESS_WAITLIST", "광고주 심사 대기"
        BUSINESS_NEEDS_INFO = "BUSINESS_NEEDS_INFO", "광고주 보완 요청"
        BUSINESS_RESUBMITTED = "BUSINESS_RESUBMITTED", "광고주 보완 재제출"
        BUSINESS_APPROVED = "BUSINESS_APPROVED", "광고주 승인 완료"
        BUSINESS_STARTED = "BUSINESS_STARTED", "광고주 첫 이용 시작"
        UNLINKED_PITCH = "UNLINKED_PITCH", "미연결 기업 역제안 접수"

    class Status(models.TextChoices):
        BLOCKED = "BLOCKED", "발송 설정 대기"
        PENDING = "PENDING", "발송 대기"
        SENT = "SENT", "발송 완료"
        FAILED = "FAILED", "발송 실패"

    id = models.UUIDField("알림 ID", primary_key=True, default=uuid.uuid4, editable=False)
    event_key = models.CharField("중복 방지 키", max_length=180, unique=True)
    thread_key = models.CharField("스레드 키", max_length=80, db_index=True)
    kind = models.CharField("알림 종류", max_length=32, choices=Kind)
    business = models.ForeignKey(
        BusinessAccount,
        verbose_name="광고주",
        on_delete=models.CASCADE,
        related_name="operator_alerts",
        null=True,
        blank=True,
    )
    offer = models.ForeignKey(
        MatchOffer,
        verbose_name="원본 역제안",
        on_delete=models.PROTECT,
        related_name="operator_alerts",
        null=True,
        blank=True,
    )
    occurred_at = models.DateTimeField("발생 시각")
    status = models.CharField("발송 상태", max_length=16, choices=Status, default=Status.PENDING)
    channel_id = models.CharField("Slack 채널 ID", max_length=32, blank=True)
    slack_ts = models.CharField("Slack 메시지 ID", max_length=32, blank=True)
    attempts = models.PositiveSmallIntegerField("발송 시도", default=0)
    next_attempt_at = models.DateTimeField("다음 발송 시각", null=True, blank=True)
    last_error_code = models.CharField("마지막 오류 코드", max_length=80, blank=True)
    sent_at = models.DateTimeField("발송 시각", null=True, blank=True)
    created_at = models.DateTimeField("생성 시각", auto_now_add=True)

    def __str__(self):
        return f"{self.get_kind_display()} · {self.get_status_display()}"

    class Meta:
        verbose_name = "Slack 운영 알림"
        verbose_name_plural = "Slack 운영 알림"
        indexes = [models.Index(fields=["status", "next_attempt_at", "created_at"])]
        constraints = [
            models.CheckConstraint(
                name="operator_alert_event_target",
                condition=(
                    models.Q(kind="UNLINKED_PITCH", offer__isnull=False, business__isnull=True)
                    | (
                        ~models.Q(kind="UNLINKED_PITCH")
                        & models.Q(offer__isnull=True, business__isnull=False)
                    )
                ),
            )
        ]


class CompanyDirectoryDeletion(models.Model):
    """기업 행 삭제 후에도 원래 식별자·근거·감사 연결을 보존한다."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    original_company_id = models.UUIDField(unique=True, editable=False)
    name = models.CharField(max_length=120, editable=False)
    snapshot = models.JSONField(editable=False)
    digest = models.CharField(max_length=64, editable=False)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    reason = models.TextField(max_length=1000)
    created_at = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("기업 삭제 당시 기록은 수정할 수 없습니다.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("기업 삭제 기록은 감사 연결과 함께 보존합니다.")

    def __str__(self):
        return f"{self.name} · {self.original_company_id}"

    class Meta:
        verbose_name = "기업 삭제 기록"
        verbose_name_plural = "기업 삭제 기록"
        default_permissions = ("view",)


class OperationLog(models.Model):
    offer = models.ForeignKey(
        MatchOffer, null=True, blank=True, on_delete=models.PROTECT, related_name="operation_logs"
    )
    directory_entry = models.ForeignKey(
        CompanyDirectoryEntry,
        verbose_name="미가입 기업",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="operation_logs",
    )
    deleted_directory = models.ForeignKey(
        CompanyDirectoryDeletion,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="operation_logs",
        editable=False,
    )
    reason = models.TextField("작업 사유", blank=True, default="", db_default="")
    business = models.ForeignKey(
        BusinessAccount,
        verbose_name="광고주",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="운영자",
        null=True,
        on_delete=models.SET_NULL,
    )
    action = models.CharField("작업 내용", max_length=120)
    created_at = models.DateTimeField("작업 시각", auto_now_add=True)

    def __str__(self):
        return self.action

    class Meta:
        verbose_name = "운영 이력"
        verbose_name_plural = "운영 이력"
        # 직접 제안의 하루 횟수 제한은 (actor, action, created_at)으로 센다.
        indexes = [
            models.Index(fields=["actor", "action", "created_at"], name="oplog_actor_action"),
        ]


class Report(models.Model):
    """직접 거래에서 접수하는 스팸·외부 유도·부적절 행위 신고."""

    class Reason(models.TextChoices):
        SPAM = "SPAM", "스팸·도배"
        OFF_PLATFORM = "OFF_PLATFORM", "외부 유도"
        ABUSE = "ABUSE", "폭언·협박"
        INAPPROPRIATE = "INAPPROPRIATE", "부적절한 제안"
        OTHER = "OTHER", "기타"

    class Status(models.TextChoices):
        PENDING = "PENDING", "검토 대기"
        REVIEWED = "REVIEWED", "검토 완료"
        ACTIONED = "ACTIONED", "조치 완료"
        DISMISSED = "DISMISSED", "기각"

    reporter = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="신고자",
        on_delete=models.CASCADE,
        related_name="filed_reports",
    )
    reported_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="신고 대상",
        on_delete=models.CASCADE,
        related_name="received_reports",
        null=True,
        blank=True,
    )
    advertiser = models.ForeignKey(
        CompanyDirectoryEntry,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="reports",
    )
    inquiry = models.ForeignKey(
        InquiryThread, null=True, blank=True, on_delete=models.CASCADE, related_name="reports"
    )
    offer = models.ForeignKey(
        MatchOffer,
        verbose_name="협업",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="reports",
    )
    reason = models.CharField("신고 사유", max_length=16, choices=Reason)
    detail = models.TextField("신고 내용", blank=True)
    status = models.CharField("처리 상태", max_length=16, choices=Status, default=Status.PENDING)
    created_at = models.DateTimeField("신고 시각", auto_now_add=True)

    def __str__(self):
        return f"{self.get_reason_display()} · {self.reporter} → {self.reported_user}"

    class Meta:
        verbose_name = "직접 거래 신고"
        verbose_name_plural = "직접 거래 신고"
        constraints = [
            models.CheckConstraint(
                condition=Q(offer__isnull=False)
                | Q(inquiry__isnull=False)
                | Q(advertiser__isnull=False),
                name="report_needs_context",
            ),
            models.UniqueConstraint(
                fields=["reporter", "advertiser"],
                condition=Q(advertiser__isnull=False, offer__isnull=True, inquiry__isnull=True),
                name="one_report_per_advertiser",
            ),
            models.UniqueConstraint(
                fields=["reporter", "inquiry"],
                condition=Q(inquiry__isnull=False),
                name="one_report_per_inquiry",
            ),
            models.UniqueConstraint(
                fields=["reporter", "offer"],
                condition=Q(offer__isnull=False),
                name="one_report_per_offer",
            ),
            models.CheckConstraint(
                condition=~Q(reporter=F("reported_user")), name="report_not_self"
            ),
        ]


class Block(models.Model):
    """폐기된 기능의 롤백 호환 저장소. 런타임·Admin에서 사용하지 않는다."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="차단한 회원",
        on_delete=models.CASCADE,
        related_name="blocks",
    )
    blocked_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="차단된 회원",
        on_delete=models.CASCADE,
        related_name="blocked_by",
    )
    created_at = models.DateTimeField("차단 시각", auto_now_add=True)

    def __str__(self):
        return f"{self.user} → {self.blocked_user}"

    class Meta:
        verbose_name = "직접 거래 차단"
        verbose_name_plural = "직접 거래 차단"
        # 차단한 쪽은 UNIQUE가, 차단된 쪽 조회는 역방향 인덱스가 맡는다.
        indexes = [
            models.Index(fields=["blocked_user", "user"], name="block_reverse"),
        ]
        constraints = [
            models.UniqueConstraint(fields=["user", "blocked_user"], name="one_block_per_user"),
            models.CheckConstraint(condition=~Q(user=F("blocked_user")), name="block_not_self"),
        ]


class ChatPin(models.Model):
    """회원별 고정 대화. 정확히 하나의 제안 또는 상담 의뢰를 가리킨다."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="chat_pins"
    )
    inquiry = models.ForeignKey(
        InquiryThread, null=True, blank=True, on_delete=models.CASCADE, related_name="chat_pins"
    )
    offer = models.ForeignKey(
        MatchOffer, null=True, blank=True, on_delete=models.CASCADE, related_name="chat_pins"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "고정 대화"
        verbose_name_plural = "고정 대화"
        constraints = [
            models.UniqueConstraint(
                fields=["user", "inquiry"],
                condition=Q(inquiry__isnull=False),
                name="one_chat_pin_per_inquiry",
            ),
            models.CheckConstraint(
                condition=Q(offer__isnull=False, inquiry__isnull=True)
                | Q(offer__isnull=True, inquiry__isnull=False),
                name="chat_pin_one_target",
            ),
            models.UniqueConstraint(
                fields=["user", "offer"],
                condition=Q(offer__isnull=False),
                name="one_chat_pin_per_offer",
            ),
        ]


class ChatArchive(models.Model):
    """내 역할의 종료 목록만 보관한다. 공유 대화·감사 이력은 유지한다."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    surface = models.CharField(
        max_length=16, choices=[("business", "광고주"), ("creator", "인플루언서")]
    )
    offer = models.ForeignKey(MatchOffer, null=True, blank=True, on_delete=models.CASCADE)
    inquiry = models.ForeignKey(InquiryThread, null=True, blank=True, on_delete=models.CASCADE)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(offer__isnull=False, inquiry__isnull=True)
                | Q(offer__isnull=True, inquiry__isnull=False),
                name="chat_archive_one_parent",
            ),
            models.UniqueConstraint(
                fields=["user", "surface", "offer"],
                condition=Q(offer__isnull=False),
                name="one_personal_offer_archive",
            ),
            models.UniqueConstraint(
                fields=["user", "surface", "inquiry"],
                condition=Q(inquiry__isnull=False),
                name="one_personal_inquiry_archive",
            ),
        ]
