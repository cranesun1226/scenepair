import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q


class MetaConnection(models.Model):
    class Status(models.TextChoices):
        CONNECTED = "connected", "연결됨"
        REAUTH_REQUIRED = "reauth_required", "재연결 필요"
        DISCONNECTED = "disconnected", "연결 해제"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    advertiser = models.OneToOneField(
        "accounts.AdvertiserAccount",
        on_delete=models.PROTECT,
        related_name="meta_connection",
    )
    meta_subject = models.TextField(blank=True)
    subject_hmac = models.CharField(max_length=64, blank=True)
    access_token = models.TextField(blank=True)
    encryption_key_version = models.PositiveSmallIntegerField(default=1)
    granted_scopes = models.JSONField(default=list)
    expires_at = models.DateTimeField(null=True, blank=True)
    data_access_expires_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=24, choices=Status, default=Status.CONNECTED)
    generation = models.UUIDField(default=uuid.uuid4)
    connected_at = models.DateTimeField(auto_now_add=True)
    disconnected_at = models.DateTimeField(null=True, blank=True)
    delete_after = models.DateTimeField(null=True, blank=True)
    last_validated_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["subject_hmac"],
                condition=(
                    ~Q(subject_hmac="")
                    & Q(status__in=["connected", "reauth_required"])
                ),
                name="meta_ads_unique_active_subject",
            )
        ]
        verbose_name = "Meta 연결"
        verbose_name_plural = "Meta 연결"


class MetaOAuthAttempt(models.Model):
    class Intent(models.TextChoices):
        CONNECT = "connect", "연결"
        RECONNECT = "reconnect", "재연결"
        UPGRADE_PUBLISH = "upgrade_publish", "광고 등록 권한 추가"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    advertiser = models.ForeignKey(
        "accounts.AdvertiserAccount", on_delete=models.CASCADE, related_name="meta_oauth_attempts"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="meta_oauth_attempts"
    )
    session_hash = models.CharField(max_length=64)
    state_hash = models.CharField(max_length=64, unique=True)
    intent = models.CharField(max_length=16, choices=Intent)
    expected_generation = models.UUIDField(null=True, blank=True)
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class MetaAdAccount(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    connection = models.OneToOneField(
        MetaConnection, on_delete=models.PROTECT, related_name="ad_account"
    )
    external_id = models.CharField(max_length=64, unique=True)
    name = models.CharField(max_length=255)
    currency = models.CharField(max_length=8)
    timezone_name = models.CharField(max_length=64)
    account_status = models.CharField(max_length=32)
    discovered_at = models.DateTimeField(auto_now_add=True)
    last_success_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Meta 광고 계정"
        verbose_name_plural = "Meta 광고 계정"


class MetaCampaign(models.Model):
    class LandingMode(models.TextChoices):
        UNKNOWN = "unknown", "확인되지 않음"
        DIRECT_PRODUCT = "direct_product", "제품 주소"
        PORTURUN_FIND = "porturun_find", "포투런 실험"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    ad_account = models.ForeignKey(
        MetaAdAccount, on_delete=models.CASCADE, related_name="campaigns"
    )
    external_id = models.CharField(max_length=64, unique=True)
    name = models.CharField(max_length=255)
    objective = models.CharField(max_length=64, blank=True)
    effective_status = models.CharField(max_length=32, blank=True)
    provider_updated_at = models.DateTimeField(null=True, blank=True)
    last_seen_at = models.DateTimeField()
    inaccessible_at = models.DateTimeField(null=True, blank=True)
    landing_mode = models.CharField(
        max_length=24, choices=LandingMode, default=LandingMode.UNKNOWN
    )

    class Meta:
        indexes = [models.Index(fields=["ad_account", "external_id"], name="meta_campaign_owner_idx")]
        verbose_name = "Meta 캠페인"
        verbose_name_plural = "Meta 캠페인"


class MetaPageAsset(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    connection = models.ForeignKey(
        MetaConnection, on_delete=models.CASCADE, related_name="page_assets"
    )
    external_id = models.CharField(max_length=64)
    name = models.CharField(max_length=255)
    tasks = models.JSONField(default=list)
    last_validated_at = models.DateTimeField()
    inaccessible_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["connection", "external_id"], name="meta_ads_unique_page_asset"
            )
        ]
        verbose_name = "Meta Page 자산"
        verbose_name_plural = "Meta Page 자산"


class ExperimentMetaBinding(models.Model):
    class MeasurementStatus(models.TextChoices):
        PENDING = "pending", "확인 대기"
        VERIFIED = "verified", "측정 확인"
        INVALID = "invalid", "측정 오류"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    experiment = models.OneToOneField(
        "growth.Experiment", on_delete=models.PROTECT, related_name="meta_binding"
    )
    campaign = models.OneToOneField(
        MetaCampaign, on_delete=models.PROTECT, related_name="experiment_binding"
    )
    tracking_key = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    bound_at = models.DateTimeField(auto_now_add=True)
    measurement_status = models.CharField(
        max_length=16, choices=MeasurementStatus, default=MeasurementStatus.PENDING
    )
    comparable_from = models.DateField(null=True, blank=True)
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="verified_meta_bindings",
    )
    verified_at = models.DateTimeField(null=True, blank=True)
    invalidated_at = models.DateTimeField(null=True, blank=True)

    def clean(self):
        advertiser_id = self.experiment.product.advertiser_id
        campaign_advertiser_id = self.campaign.ad_account.connection.advertiser_id
        if not advertiser_id or advertiser_id != campaign_advertiser_id:
            raise ValidationError("실험과 Meta 캠페인의 작업 공간이 일치해야 합니다.")

    class Meta:
        permissions = [("verify_tracking", "Meta 실험 링크를 확인할 수 있음")]
        verbose_name = "실험 Meta 연결"
        verbose_name_plural = "실험 Meta 연결"


class MetaSyncJob(models.Model):
    class Kind(models.TextChoices):
        METADATA = "metadata", "캠페인 정보"
        DAILY = "daily", "일별 성과"
        DELETE = "delete", "데이터 삭제"

    class Status(models.TextChoices):
        QUEUED = "queued", "대기"
        RUNNING = "running", "처리 중"
        RETRY = "retry", "재시도"
        SUCCEEDED = "succeeded", "완료"
        FAILED = "failed", "실패"
        CANCELLED = "cancelled", "취소"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    connection = models.ForeignKey(MetaConnection, on_delete=models.CASCADE, related_name="jobs")
    campaign = models.ForeignKey(
        MetaCampaign, on_delete=models.CASCADE, related_name="jobs", null=True, blank=True
    )
    kind = models.CharField(max_length=16, choices=Kind)
    since = models.DateField(null=True, blank=True)
    until = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=16, choices=Status, default=Status.QUEUED)
    dedupe_key = models.CharField(max_length=160, unique=True)
    connection_generation = models.UUIDField()
    attempts = models.PositiveSmallIntegerField(default=0)
    next_run_at = models.DateTimeField()
    lease_token = models.UUIDField(null=True, blank=True)
    lease_expires_at = models.DateTimeField(null=True, blank=True)
    report_run_id = models.CharField(max_length=128, blank=True)
    request_fingerprint = models.CharField(max_length=64, blank=True)
    error_code = models.CharField(max_length=64, blank=True)
    provider_trace_id = models.CharField(max_length=128, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    (Q(kind__in=["metadata", "delete"]) & Q(since__isnull=True) & Q(until__isnull=True))
                    | (Q(kind="daily") & Q(since__isnull=False) & Q(until__isnull=False))
                ),
                name="meta_ads_job_range_matches_kind",
            )
        ]
        indexes = [models.Index(fields=["status", "next_run_at"], name="meta_ads_job_due_idx")]


class MetaCampaignDaily(models.Model):
    DEFINITION_VERSION = "meta_campaign_traffic_v1"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    campaign = models.ForeignKey(MetaCampaign, on_delete=models.CASCADE, related_name="daily_metrics")
    date = models.DateField()
    definition_version = models.CharField(max_length=40, default=DEFINITION_VERSION)
    spend = models.DecimalField(max_digits=20, decimal_places=6)
    impressions = models.BigIntegerField()
    link_clicks = models.BigIntegerField(null=True, blank=True)
    field_availability = models.JSONField(default=dict)
    fetched_at = models.DateTimeField()
    sync_job = models.ForeignKey(
        MetaSyncJob, on_delete=models.SET_NULL, null=True, blank=True, related_name="daily_metrics"
    )
    revision = models.UUIDField(default=uuid.uuid4)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["campaign", "date", "definition_version"],
                name="meta_ads_unique_campaign_daily",
            ),
            models.CheckConstraint(
                condition=Q(spend__gte=0) & Q(impressions__gte=0) & (Q(link_clicks__isnull=True) | Q(link_clicks__gte=0)),
                name="meta_ads_daily_nonnegative",
            ),
        ]
        indexes = [models.Index(fields=["campaign", "date"], name="meta_ads_daily_range_idx")]


class MetaSyncCoverage(models.Model):
    class Status(models.TextChoices):
        COMPLETE = "complete", "완료"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    campaign = models.ForeignKey(MetaCampaign, on_delete=models.CASCADE, related_name="coverage")
    date = models.DateField()
    definition_version = models.CharField(max_length=40, default=MetaCampaignDaily.DEFINITION_VERSION)
    status = models.CharField(max_length=16, choices=Status, default=Status.COMPLETE)
    fetched_at = models.DateTimeField()
    revision = models.UUIDField(default=uuid.uuid4)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["campaign", "date", "definition_version"],
                name="meta_ads_unique_campaign_coverage",
            )
        ]


class ExperimentVisitDaily(models.Model):
    class TrafficSource(models.TextChoices):
        META_LINK = "meta_link", "Meta 전용 실험 링크"
        LEGACY_OR_OTHER = "legacy_or_other", "기존 또는 일반 유입"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    experiment = models.ForeignKey(
        "growth.Experiment", on_delete=models.PROTECT, related_name="visit_daily_metrics"
    )
    date = models.DateField()
    traffic_source = models.CharField(max_length=24, choices=TrafficSource)
    visits = models.BigIntegerField(default=0)
    questionnaires = models.BigIntegerField(default=0)
    matches = models.BigIntegerField(default=0)
    outbound_visits = models.BigIntegerField(default=0)
    is_final = models.BooleanField(default=False)
    computed_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["experiment", "date", "traffic_source"],
                name="meta_ads_unique_experiment_visit_daily",
            ),
            models.CheckConstraint(
                condition=(
                    Q(visits__gte=F("questionnaires"))
                    & Q(questionnaires__gte=F("matches"))
                    & Q(matches__gte=F("outbound_visits"))
                    & Q(outbound_visits__gte=0)
                ),
                name="meta_ads_valid_visit_funnel",
            ),
        ]
        indexes = [models.Index(fields=["experiment", "date"], name="meta_ads_visit_daily_idx")]


class MetaDeletionRequest(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "대기"
        COMPLETED = "completed", "완료"
        FAILED = "failed", "실패"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    confirmation_code_hash = models.CharField(max_length=64, unique=True)
    subject_hmac = models.CharField(max_length=64)
    status = models.CharField(max_length=16, choices=Status, default=Status.PENDING)
    requested_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    error_code = models.CharField(max_length=64, blank=True)
