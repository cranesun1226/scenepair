"""인플루언서 로그인, 채널 승인과 수집 작업을 보존한다."""

import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q


class CreatorProfile(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, verbose_name="회원", on_delete=models.CASCADE
    )
    consented_at = models.DateTimeField("동의 시각", null=True, blank=True)
    consent_version = models.CharField("동의 버전", max_length=32, default="youtube-v1")

    def __str__(self):
        return f"{self.user} · 유튜브 프로필"

    class Meta:
        verbose_name = "인플루언서 동의"
        verbose_name_plural = "인플루언서 동의"


class OAuthAttempt(models.Model):
    state_hash = models.CharField("state 해시", max_length=64, unique=True)
    browser_hash = models.CharField("브라우저 해시", max_length=64)
    verifier_encrypted = models.TextField("암호화 verifier")
    nonce = models.CharField("nonce", max_length=128)
    mode = models.CharField("연결 방식", max_length=16)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="회원",
        null=True,
        on_delete=models.CASCADE,
    )
    target_channel = models.UUIDField("대상 채널", null=True)
    expires_at = models.DateTimeField("만료 시각")
    consumed = models.BooleanField("사용 완료", default=False)

    def __str__(self):
        return f"Google OAuth 시도 #{self.pk}"

    class Meta:
        verbose_name = "Google OAuth 시도"
        verbose_name_plural = "Google OAuth 시도"


class OAuthGrant(models.Model):
    id = models.UUIDField("권한 ID", primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="회원", on_delete=models.CASCADE
    )
    subject = models.CharField("Google 주체", max_length=255)
    scopes = models.JSONField("승인 범위", default=list)
    access_encrypted = models.TextField("암호화 access token")
    refresh_encrypted = models.TextField("암호화 refresh token", blank=True)
    expires_at = models.DateTimeField("만료 시각")
    active = models.BooleanField("활성", default=True)
    revoke_pending = models.BooleanField("철회 대기", default=False)
    revoke_at = models.DateTimeField("철회 예정 시각", null=True)
    revoke_attempts = models.PositiveIntegerField("철회 시도 횟수", default=0)
    updated_at = models.DateTimeField("갱신 시각", auto_now=True)

    def __str__(self):
        return f"{self.user} · Google 권한 {str(self.pk)[:8]}"

    class Meta:
        verbose_name = "Google OAuth 권한"
        verbose_name_plural = "Google OAuth 권한"


class PendingConnection(models.Model):
    id = models.UUIDField("연결 대기 ID", primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="회원", on_delete=models.CASCADE
    )
    payload_encrypted = models.TextField("암호화 payload")
    target_channel = models.UUIDField("대상 채널", null=True)
    expires_at = models.DateTimeField("만료 시각")

    def __str__(self):
        return f"{self.user} · 연결 대기 {str(self.pk)[:8]}"

    class Meta:
        verbose_name = "채널 연결 대기"
        verbose_name_plural = "채널 연결 대기"


class Channel(models.Model):
    class Status(models.TextChoices):
        CONNECTED = "CONNECTED", "정상 연결"
        PAUSED = "PAUSED", "연결 일시 중지"
        REAUTH_REQUIRED = "REAUTH_REQUIRED", "재연결 필요"
        WITHDRAWN = "WITHDRAWN", "탈퇴 보존"

    id = models.UUIDField("채널 ID", primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="회원", on_delete=models.CASCADE
    )
    grant = models.ForeignKey(
        OAuthGrant,
        verbose_name="Google 권한",
        null=True,
        on_delete=models.SET_NULL,
        related_name="channels",
    )
    youtube_id = models.CharField("YouTube 채널 ID", max_length=64, unique=True, null=True)
    metadata = models.JSONField("원본 메타데이터", default=dict)
    status = models.CharField("연결 상태", max_length=24, choices=Status, default=Status.CONNECTED)
    avg_views = models.PositiveBigIntegerField("최근 영상 평균 조회수", null=True, blank=True)
    avg_views_at = models.DateTimeField("평균 조회수 집계 시각", null=True, blank=True)
    metadata_at = models.DateTimeField("메타데이터 갱신 시각", null=True)
    last_synced_at = models.DateTimeField("최근 동기화 시각", null=True)
    # 구 슬롯의 수동 갱신 계약을 위한 저장 컬럼. 현재 예약·갱신 판단에는 사용하지 않는다.
    last_requested_at = models.DateTimeField("최근 요청 시각", null=True)
    next_sync_at = models.DateTimeField("다음 동기화 시각")
    data_generation = models.PositiveIntegerField("데이터 세대", default=0)
    created_at = models.DateTimeField("연결 시각", auto_now_add=True)

    def __str__(self):
        return self.metadata.get("title") or self.youtube_id or "채널 연결 대기"

    class Meta:
        verbose_name = "유튜브 채널"
        verbose_name_plural = "유튜브 채널"
        # 디렉터리·매칭 자격은 연결 상태로 먼저 거른다.
        indexes = [
            models.Index(fields=["status"], name="channel_status"),
        ]


class Video(models.Model):
    channel = models.ForeignKey(
        Channel, verbose_name="채널", on_delete=models.CASCADE, related_name="videos"
    )
    youtube_id = models.CharField("YouTube 영상 ID", max_length=64)
    metadata = models.JSONField("원본 메타데이터", default=dict)
    fetched_at = models.DateTimeField("수집 시각")

    class Meta:
        verbose_name = "수집 영상"
        verbose_name_plural = "수집 영상"
        constraints = [
            models.UniqueConstraint(fields=["channel", "youtube_id"], name="unique_channel_video")
        ]

    def __str__(self):
        return self.metadata.get("title") or self.youtube_id


class MetricSnapshot(models.Model):
    channel = models.ForeignKey(
        Channel, verbose_name="채널", on_delete=models.CASCADE, related_name="snapshots"
    )
    report = models.CharField("지표 종류", max_length=32)
    period = models.PositiveIntegerField("집계 기간(일)")
    payload = models.JSONField("수집 지표", default=dict)
    collected_at = models.DateTimeField("수집 시각")

    class Meta:
        verbose_name = "채널 지표 스냅샷"
        verbose_name_plural = "채널 지표 스냅샷"
        constraints = [
            models.UniqueConstraint(
                fields=["channel", "report", "period"], name="unique_channel_report"
            )
        ]

    def __str__(self):
        return f"{self.channel} · {self.report} {self.period}일"


class SyncJob(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "대기"
        RUNNING = "RUNNING", "실행 중"
        DONE = "DONE", "완료"
        PARTIAL = "PARTIAL", "일부 수집"
        FAILED = "FAILED", "실패"

    id = models.UUIDField("작업 ID", primary_key=True, default=uuid.uuid4, editable=False)
    channel = models.ForeignKey(
        Channel, verbose_name="채널", on_delete=models.CASCADE, related_name="jobs"
    )
    status = models.CharField("작업 상태", max_length=16, choices=Status, default=Status.PENDING)
    run_at = models.DateTimeField("실행 예정 시각")
    lease_until = models.DateTimeField("작업 점유 만료 시각", null=True)
    lease_token = models.UUIDField("작업 점유 토큰", null=True)
    attempts = models.PositiveIntegerField("시도 횟수", default=0)
    error_code = models.CharField("오류 코드", max_length=48, blank=True)
    created_at = models.DateTimeField("생성 시각", auto_now_add=True)
    finished_at = models.DateTimeField("완료 시각", null=True)

    class Meta:
        verbose_name = "채널 동기화 작업"
        verbose_name_plural = "채널 동기화 작업"
        constraints = [
            models.UniqueConstraint(
                fields=["channel"],
                condition=Q(status__in=["PENDING", "RUNNING"]),
                name="one_active_channel_job",
            )
        ]
        indexes = [models.Index(fields=["status", "run_at"])]

    def __str__(self):
        return f"{self.channel} · {self.get_status_display()}"


class DiscoveryMetric(models.Model):
    """최근 공개 영상 표본의 공식 유형별 검색 색인. 구 채널 평균은 유지한다."""

    channel = models.ForeignKey(Channel, on_delete=models.CASCADE, related_name="discovery_metrics")
    content_type = models.CharField(max_length=24)
    view_sum = models.PositiveBigIntegerField(default=0)
    sample_count = models.PositiveIntegerField(default=0)
    generation = models.PositiveIntegerField()
    collected_at = models.DateTimeField(db_index=True)
    audience_at = models.DateTimeField(null=True)
    audience_available = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["channel", "content_type"], name="discovery_metric_type"
            )
        ]


class DiscoveryAudience(models.Model):
    metric = models.ForeignKey(DiscoveryMetric, on_delete=models.CASCADE, related_name="audience")
    age_group = models.CharField(max_length=16)
    gender = models.CharField(max_length=24)
    percentage = models.DecimalField(max_digits=9, decimal_places=6)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["metric", "age_group", "gender"], name="discovery_audience_cell"
            ),
            models.CheckConstraint(
                condition=Q(percentage__gte=0, percentage__lte=100),
                name="discovery_audience_percent",
            ),
        ]
        indexes = [
            models.Index(fields=["age_group", "gender", "metric"], name="discovery_audience_search")
        ]
