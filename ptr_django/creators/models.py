"""유튜버 로그인, 채널 승인과 수집 작업을 보존한다."""

import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q


class CreatorProfile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    consented_at = models.DateTimeField()
    consent_version = models.CharField(max_length=32, default="youtube-v1")


class GoogleIdentity(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    subject = models.CharField(max_length=255, unique=True)


class OAuthAttempt(models.Model):
    state_hash = models.CharField(max_length=64, unique=True)
    browser_hash = models.CharField(max_length=64)
    verifier_encrypted = models.TextField()
    nonce = models.CharField(max_length=128)
    mode = models.CharField(max_length=16)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.CASCADE)
    target_channel = models.UUIDField(null=True)
    expires_at = models.DateTimeField()
    consumed = models.BooleanField(default=False)


class OAuthGrant(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    subject = models.CharField(max_length=255)
    scopes = models.JSONField(default=list)
    access_encrypted = models.TextField()
    refresh_encrypted = models.TextField(blank=True)
    expires_at = models.DateTimeField()
    active = models.BooleanField(default=True)
    revoke_pending = models.BooleanField(default=False)
    revoke_at = models.DateTimeField(null=True)
    revoke_attempts = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)


class PendingConnection(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    payload_encrypted = models.TextField()
    target_channel = models.UUIDField(null=True)
    expires_at = models.DateTimeField()


class Channel(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    grant = models.ForeignKey(
        OAuthGrant, null=True, on_delete=models.SET_NULL, related_name="channels"
    )
    youtube_id = models.CharField(max_length=64, unique=True, null=True)
    metadata = models.JSONField(default=dict)
    status = models.CharField(max_length=24, default="CONNECTED")
    metadata_at = models.DateTimeField(null=True)
    last_synced_at = models.DateTimeField(null=True)
    last_requested_at = models.DateTimeField(null=True)
    next_sync_at = models.DateTimeField()
    data_generation = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.metadata.get("title") or self.youtube_id or "채널 연결 대기"


class Video(models.Model):
    channel = models.ForeignKey(Channel, on_delete=models.CASCADE, related_name="videos")
    youtube_id = models.CharField(max_length=64)
    metadata = models.JSONField(default=dict)
    fetched_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["channel", "youtube_id"], name="unique_channel_video")
        ]


class MetricSnapshot(models.Model):
    channel = models.ForeignKey(Channel, on_delete=models.CASCADE, related_name="snapshots")
    report = models.CharField(max_length=32)
    period = models.PositiveIntegerField()
    payload = models.JSONField(default=dict)
    collected_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["channel", "report", "period"], name="unique_channel_report"
            )
        ]


class AudienceSnapshot(MetricSnapshot):
    class Meta:
        proxy = True


class SyncJob(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    channel = models.ForeignKey(Channel, on_delete=models.CASCADE, related_name="jobs")
    status = models.CharField(max_length=16, default="PENDING")
    run_at = models.DateTimeField()
    lease_until = models.DateTimeField(null=True)
    lease_token = models.UUIDField(null=True)
    attempts = models.PositiveIntegerField(default=0)
    error_code = models.CharField(max_length=48, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["channel"],
                condition=Q(status__in=["PENDING", "RUNNING"]),
                name="one_active_channel_job",
            )
        ]
        indexes = [models.Index(fields=["status", "run_at"])]
