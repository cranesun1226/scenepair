import uuid

from django.conf import settings
from django.db import models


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

    class Meta:
        verbose_name = "영상 원문"
        verbose_name_plural = "영상 원문"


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
