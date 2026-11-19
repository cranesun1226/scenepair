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
    media = models.JSONField(default=dict, db_default=models.Value({}, models.JSONField()))
    guideline_text = models.TextField(blank=True)
    requirements = models.JSONField(default=list)
    transcript = models.JSONField(default=list)
    proposal = models.JSONField(default=dict)
    segments = models.JSONField(default=list)
    frames = models.JSONField(default=list)
    result = models.JSONField(default=dict)
    revisions = models.JSONField(default=list, db_default=models.Value([], models.JSONField()))
    conversation = models.JSONField(default=list, db_default=models.Value([], models.JSONField()))
    # Revision of an earlier review; no foreign key so either can expire or be deleted first.
    parent_id = models.UUIDField(null=True, db_index=True)
    comparison = models.JSONField(default=dict, db_default=models.Value({}, models.JSONField()))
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


class ReviewAction(models.Model):
    # No foreign keys: deleting a review must not reset per-day counts.
    class Kind(models.TextChoices):
        QUESTION = "QUESTION", "질문"
        REEVALUATION = "REEVALUATION", "재판정"

    review_id = models.UUIDField(db_index=True)
    owner_id = models.BigIntegerField(null=True, db_index=True)
    guest_key = models.UUIDField(null=True, db_index=True)
    kind = models.CharField(max_length=16, choices=Kind.choices)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)


class ReviewSpend(models.Model):
    # Cost record for monitoring only; it never blocks a user.
    class Status(models.TextChoices):
        RESERVED = "RESERVED", "예약"
        SETTLED = "SETTLED", "확정"
        RELEASED = "RELEASED", "해제"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    review_id = models.UUIDField(db_index=True)
    owner_id = models.BigIntegerField(null=True, db_index=True)
    guest_key = models.UUIDField(null=True, db_index=True)
    feature = models.CharField(max_length=24)
    scope = models.CharField(max_length=64, blank=True)
    model = models.CharField(max_length=64)
    reserved_usd = models.DecimalField(max_digits=10, decimal_places=6, null=True)
    actual_usd = models.DecimalField(max_digits=10, decimal_places=6, null=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.RESERVED)
    request_id = models.CharField(max_length=128, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    settled_at = models.DateTimeField(null=True)

    class Meta:
        indexes = [models.Index(fields=["feature", "created_at"], name="video_review_spend_day")]
