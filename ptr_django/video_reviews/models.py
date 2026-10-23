import uuid

from django.conf import settings
from django.db import models


class VideoReview(models.Model):
    class Status(models.TextChoices):
        QUEUED = "QUEUED", "분석 대기"
        PREPARING = "PREPARING", "파일 확인"
        TRANSCRIBING = "TRANSCRIBING", "전체 자막 추출"
        LOCATING = "LOCATING", "광고 구간 찾기"
        AWAITING_SEGMENT = "AWAITING_SEGMENT", "광고 구간 확인 필요"
        QUEUED_REVIEW = "QUEUED_REVIEW", "검수 대기"
        EXTRACTING = "EXTRACTING", "광고 클립·컷 추출"
        REVIEWING = "REVIEWING", "가이드라인·영상 검수"
        COMPLETED = "COMPLETED", "검수 완료"
        FAILED = "FAILED", "처리 중단"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True)
    guest_key = models.UUIDField(null=True, db_index=True)
    side = models.CharField(
        max_length=8, choices=[("creator", "크리에이터"), ("business", "광고주")]
    )
    client_key = models.UUIDField()
    title = models.CharField(max_length=120)
    guideline_name = models.CharField(max_length=180)
    video_name = models.CharField(max_length=180)
    guideline_suffix = models.CharField(max_length=8)
    video_suffix = models.CharField(max_length=8)
    upload_bytes = models.PositiveBigIntegerField(default=0)
    category = models.CharField(max_length=24, default="general")
    status = models.CharField(
        max_length=24, choices=Status.choices, default=Status.QUEUED, db_index=True
    )
    duration = models.FloatField(null=True)
    guideline_text = models.TextField(blank=True)
    requirements = models.JSONField(default=list)
    transcript = models.JSONField(default=list)
    proposal = models.JSONField(default=dict)
    segments = models.JSONField(default=list)
    frames = models.JSONField(default=list)
    result = models.JSONField(default=dict)
    # Receipts contain stage/model/usage/request ID only, never input content or keys.
    receipts = models.JSONField(default=dict)
    error_code = models.CharField(max_length=64, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    lease_token = models.UUIDField(null=True)
    lease_until = models.DateTimeField(null=True)
    consented_at = models.DateTimeField()
    expires_at = models.DateTimeField(db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["owner", "side", "client_key"], name="video_review_idempotency"
            ),
            models.UniqueConstraint(
                fields=["guest_key", "side", "client_key"], name="video_review_guest_idempotency"
            ),
        ]


PROCESSING = {"PREPARING", "TRANSCRIBING", "LOCATING", "EXTRACTING", "REVIEWING"}
ACTIVE = PROCESSING | {"QUEUED", "QUEUED_REVIEW", "AWAITING_SEGMENT"}


class ReviewUsage(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    day = models.DateField()
    submissions = models.PositiveSmallIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["owner", "day"], name="video_review_daily_usage")
        ]
