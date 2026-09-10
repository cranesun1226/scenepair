import uuid
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone

from .validators import public_url, validate_needs, validate_roles


class Product(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "검토 대기"
        REVIEWING = "reviewing", "검토 중"
        SELECTED = "selected", "선정"
        DECLINED = "declined", "이번 선정 보류"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    receipt_token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    advertiser = models.ForeignKey(
        "accounts.AdvertiserAccount",
        on_delete=models.PROTECT,
        related_name="products",
        null=True,
        blank=True,
        verbose_name="광고주",
    )
    receipt_enabled = models.BooleanField("기존 접수 링크 사용", default=True)
    receipt_disabled_at = models.DateTimeField(null=True, blank=True)
    url = models.URLField("제품 주소", max_length=1000, validators=[public_url])
    name = models.CharField("제품명", max_length=120, blank=True)
    tagline = models.CharField("핵심 가치", max_length=200, blank=True)
    description = models.TextField("제품 설명", blank=True, max_length=3000)
    category = models.CharField("분류", max_length=80, blank=True)
    target_roles = models.JSONField("대상 역할", default=list, validators=[validate_roles])
    needs = models.JSONField("필요한 일", default=list, validators=[validate_needs])
    status = models.CharField("선정 상태", choices=Status, default=Status.PENDING, max_length=20)
    public_note = models.TextField("제품 제작자에게 공개할 안내", blank=True, max_length=1500)
    internal_notes = models.TextField("내부 검토 메모", blank=True)
    created_at = models.DateTimeField("제출일", auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def clean(self):
        if self.status == self.Status.SELECTED and not all(
            [self.name, self.tagline, self.category, self.target_roles, self.needs]
        ):
            raise ValidationError(
                "선정하려면 제품명, 핵심 가치, 분류, 대상 역할과 필요한 일을 모두 입력해주세요."
            )

    def __str__(self):
        return self.name or self.url

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "제품"
        verbose_name_plural = "제품 · 제출 및 선정"


class Experiment(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "준비 중"
        RUNNING = "running", "진행 중"
        PAUSED = "paused", "일시 중지"
        COMPLETED = "completed", "완료"

    product = models.ForeignKey(
        Product, on_delete=models.PROTECT, related_name="experiments", verbose_name="제품"
    )
    name = models.CharField("실험명", max_length=120)
    slug = models.SlugField("캠페인 식별자", unique=True, default=uuid.uuid4, max_length=80)
    status = models.CharField("상태", max_length=20, choices=Status, default=Status.DRAFT)
    hypothesis = models.TextField(
        "가설 / 성공 기준",
        help_text="예: 1인 창업자에게 생산성 도구를 추천하면 제품 이동당 비용이 1,000원 이하일 것이다.",
    )
    channel = models.CharField("매체", default="meta", max_length=80)
    budget = models.DecimalField(
        "예산 (원)", max_digits=12, decimal_places=0, default=0, validators=[MinValueValidator(0)]
    )
    spend = models.DecimalField(
        "실제 집행액 (원, 누적)",
        max_digits=12,
        decimal_places=0,
        default=0,
        validators=[MinValueValidator(0)],
    )
    reported_conversions = models.PositiveIntegerField(
        "제품 제작자 확인 전환 수 (수동, 누적)", default=0
    )
    report_as_of = models.DateField("수동 실적 기준일", null=True, blank=True)
    conversion_definition = models.CharField(
        "전환 정의 / 근거",
        max_length=300,
        blank=True,
        help_text="예: 가입 완료. 제품 제작자가 제공한 캠페인별 집계.",
    )
    starts_at = models.DateTimeField("시작", default=timezone.now)
    ends_at = models.DateTimeField("종료 (선택)", null=True, blank=True)
    learnings = models.TextField("실험 결과 / 다음 할 일", blank=True)
    target_cost_per_outbound = models.DecimalField(
        "목표 제품 이동당 비용 (원)",
        max_digits=12,
        decimal_places=0,
        null=True,
        blank=True,
        validators=[MinValueValidator(1)],
    )
    public_summary = models.TextField("운영팀 공개 요약", blank=True, max_length=1500)
    created_at = models.DateTimeField(auto_now_add=True)

    def clean(self):
        if self.status == self.Status.RUNNING and self.product.status != Product.Status.SELECTED:
            raise ValidationError("선정된 제품만 성장 실험을 진행할 수 있습니다.")
        if self.ends_at and self.ends_at <= self.starts_at:
            raise ValidationError("종료일은 시작일 이후여야 합니다.")
        if (self.spend or self.reported_conversions) and not self.report_as_of:
            raise ValidationError("집행액이나 전환 수를 입력하면 실적 기준일도 입력해주세요.")
        if self.reported_conversions and not self.conversion_definition:
            raise ValidationError("수동 전환의 정의와 집계 근거를 입력해주세요.")

    def metrics(self):
        visits = self.visits.count()
        recommendations = Recommendation.objects.filter(experiment=self, visit__experiment=self)
        organic = Recommendation.objects.filter(experiment=self, visit__experiment__isnull=True)
        matched = recommendations.count()
        clicks = recommendations.filter(clicked_at__isnull=False).count()
        completed = self.visits.filter(answered_at__isnull=False).count()
        return {
            "visits": visits,
            "questionnaires": completed,
            "matches": matched,
            "clicks": clicks,
            "spend": str(self.spend),
            "cost_per_click": str((self.spend / clicks).quantize(Decimal("1"))) if clicks else None,
            "reported_conversions": self.reported_conversions,
            "organic_matches": organic.count(),
            "organic_clicks": organic.filter(clicked_at__isnull=False).count(),
        }

    def __str__(self):
        return self.name

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "성장 실험"
        verbose_name_plural = "성장 실험 · 집행 및 측정"


class Visit(models.Model):
    class TrafficSource(models.TextChoices):
        META_LINK = "meta_link", "Meta 전용 실험 링크"
        LEGACY_OR_OTHER = "legacy_or_other", "기존 또는 일반 유입"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    experiment = models.ForeignKey(
        Experiment, on_delete=models.PROTECT, related_name="visits", null=True, blank=True
    )
    role = models.CharField(max_length=30, blank=True)
    need = models.CharField(max_length=30, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    answered_at = models.DateTimeField(null=True, blank=True)
    traffic_source = models.CharField(
        max_length=24,
        choices=TrafficSource,
        default=TrafficSource.LEGACY_OR_OTHER,
    )
    meta_binding = models.ForeignKey(
        "meta_ads.ExperimentMetaBinding",
        on_delete=models.PROTECT,
        related_name="visits",
        null=True,
        blank=True,
    )
    client_event_id = models.UUIDField(null=True, blank=True, unique=True)
    client_request_hash = models.CharField(max_length=64, blank=True)

    def clean(self):
        if self.traffic_source == self.TrafficSource.META_LINK and not self.meta_binding_id:
            raise ValidationError("Meta 링크 방문에는 연결 정보가 필요합니다.")
        if self.meta_binding_id and self.experiment_id != self.meta_binding.experiment_id:
            raise ValidationError("방문의 실험과 Meta 연결의 실험이 일치해야 합니다.")


class Recommendation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    visit = models.ForeignKey(Visit, on_delete=models.CASCADE, related_name="recommendations")
    experiment = models.ForeignKey(
        Experiment, on_delete=models.PROTECT, related_name="recommendations"
    )
    reason = models.CharField(max_length=300)
    clicked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["visit", "experiment"], name="unique_visit_experiment")
        ]
