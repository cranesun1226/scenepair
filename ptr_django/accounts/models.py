import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone


class AccountProfile(models.Model):
    class Status(models.TextChoices):
        PENDING_SIGNUP = "PENDING_SIGNUP", "가입 대기"
        ACTIVE = "ACTIVE", "활성"
        SUSPENDED = "SUSPENDED", "이용 정지"
        REAUTH_REQUIRED = "REAUTH_REQUIRED", "재연결 필요"
        WITHDRAWAL_PENDING = "WITHDRAWAL_PENDING", "탈퇴 처리 중"
        DELETED = "DELETED", "삭제 완료"

    class WithdrawalReason(models.TextChoices):
        USER_REQUESTED = "USER_REQUESTED", "사용자 탈퇴 요청"
        KAKAO_ACCOUNT_DELETED = "KAKAO_ACCOUNT_DELETED", "카카오 계정 탈퇴"
        KAKAO_ACCOUNT_FORCED_DELETED = (
            "KAKAO_ACCOUNT_FORCED_DELETED",
            "카카오 계정 강제 탈퇴",
        )
        SIGNUP_CANCELLED = "SIGNUP_CANCELLED", "가입 취소"
        KAKAO_INCOMPLETE_SIGNUP = (
            "KAKAO_INCOMPLETE_SIGNUP",
            "카카오 가입 미완료 정리",
        )
        SIGNUP_EXPIRED = "SIGNUP_EXPIRED", "가입 유효기간 만료"
        RECONNECT_EXPIRED = "RECONNECT_EXPIRED", "재연결 유효기간 만료"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="account_profile",
    )
    status = models.CharField(max_length=24, choices=Status, default=Status.PENDING_SIGNUP)
    display_name = models.CharField(max_length=30, blank=True)
    auth_version = models.PositiveIntegerField(default=1)
    suspended_at = models.DateTimeField(null=True, blank=True)
    suspension_reason_code = models.CharField(max_length=40, blank=True)
    last_authenticated_at = models.DateTimeField(default=timezone.now)
    signup_completed_at = models.DateTimeField(null=True, blank=True)
    withdrawal_requested_at = models.DateTimeField(null=True, blank=True)
    withdrawal_cleanup_due_at = models.DateTimeField(null=True, blank=True)
    withdrawal_reason = models.CharField(
        max_length=40,
        choices=WithdrawalReason,
        blank=True,
    )
    deleted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "광고주 프로필"
        verbose_name_plural = "광고주 프로필"

    def __str__(self):
        return self.display_name or str(self.id)


class SocialIdentity(models.Model):
    class Provider(models.TextChoices):
        KAKAO = "kakao", "카카오"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="social_identities",
    )
    provider = models.CharField(max_length=20, choices=Provider, default=Provider.KAKAO)
    provider_app_id = models.CharField(max_length=32)
    provider_subject = models.CharField(max_length=64)
    linked_at = models.DateTimeField(auto_now_add=True)
    unlinked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["provider", "provider_app_id", "provider_subject"],
                name="accounts_unique_provider_identity",
            ),
            models.UniqueConstraint(
                fields=["user", "provider"], name="accounts_unique_user_provider"
            ),
        ]
        verbose_name = "소셜 로그인 식별자"
        verbose_name_plural = "소셜 로그인 식별자"

    def __str__(self):
        return f"{self.provider}:{str(self.id)[:8]}"


class AdvertiserAccount(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner_user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="advertiser_account",
    )
    seed_preparation_enabled = models.BooleanField(default=False)
    seed_billing_enabled = models.BooleanField(default=False)
    seed_creation_limit = models.PositiveSmallIntegerField(default=5)
    billing_customer_key = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "광고주 작업 공간"
        verbose_name_plural = "광고주 작업 공간"

    def __str__(self):
        return str(self.id)


class ConsentDocument(models.Model):
    class Key(models.TextChoices):
        SERVICE_TERMS = "service_terms", "서비스 이용약관"
        PERSONAL_DATA_COLLECTION = "personal_data_collection", "개인정보 수집·이용"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    key = models.CharField(max_length=40, choices=Key)
    version = models.CharField(max_length=40)
    title = models.CharField(max_length=100)
    body = models.TextField()
    body_sha256 = models.CharField(max_length=64)
    effective_at = models.DateTimeField()
    requires_acceptance = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["key", "version"], name="accounts_unique_consent")
        ]
        ordering = ["key", "-effective_at", "-created_at"]
        verbose_name = "동의 문서"
        verbose_name_plural = "동의 문서"

    def __str__(self):
        return f"{self.get_key_display()} {self.version}"

    def save(self, *args, **kwargs):
        if self.pk:
            original = type(self).objects.filter(pk=self.pk).values(
                "key", "version", "body", "body_sha256", "effective_at"
            ).first()
            if original and any(
                original[field] != getattr(self, field)
                for field in ("key", "version", "body", "body_sha256", "effective_at")
            ):
                raise ValidationError("이미 적용된 동의 문서의 내용은 수정할 수 없습니다.")
        return super().save(*args, **kwargs)


class ConsentAcceptance(models.Model):
    class Source(models.TextChoices):
        SIGNUP = "signup", "가입"
        RENEWAL = "renewal", "갱신"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="consent_acceptances",
    )
    document = models.ForeignKey(
        ConsentDocument,
        on_delete=models.PROTECT,
        related_name="acceptances",
    )
    accepted_at = models.DateTimeField(auto_now_add=True)
    source = models.CharField(max_length=16, choices=Source)
    request_id = models.UUIDField(default=uuid.uuid4)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user", "document"], name="accounts_unique_user_consent"
            )
        ]
        verbose_name = "동의 이력"
        verbose_name_plural = "동의 이력"


class OAuthBrowser(models.Model):
    browser_hash = models.CharField(max_length=64, primary_key=True)
    accepted_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="accepted_oauth_browsers",
    )
    generation = models.UUIDField(default=uuid.uuid4)
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)


class OAuthAttempt(models.Model):
    class Intent(models.TextChoices):
        LOGIN = "login", "로그인"
        SWITCH = "switch", "계정 전환"
        WITHDRAW = "withdraw", "탈퇴 본인 확인"
        RECONNECT = "reconnect", "재연결"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    state_hash = models.CharField(max_length=64, unique=True)
    browser = models.ForeignKey(
        OAuthBrowser,
        on_delete=models.CASCADE,
        related_name="attempts",
    )
    browser_generation = models.UUIDField()
    intent = models.CharField(max_length=16, choices=Intent)
    bound_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="bound_oauth_attempts",
    )
    bound_session_hash = models.CharField(max_length=64, blank=True)
    return_to = models.CharField(max_length=300, default="/advertiser")
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True, blank=True)
    result_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="completed_oauth_attempts",
    )
    result_path = models.CharField(max_length=300, blank=True)


class ReauthProof(models.Model):
    class Purpose(models.TextChoices):
        WITHDRAW = "withdraw", "탈퇴"
        RECONNECT = "reconnect", "재연결"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    token_hash = models.CharField(max_length=64, unique=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="reauth_proofs",
    )
    session_hash = models.CharField(max_length=64)
    purpose = models.CharField(max_length=16, choices=Purpose)
    authenticated_at = models.DateTimeField()
    oauth_started_at = models.DateTimeField()
    auth_version = models.PositiveIntegerField()
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)


class IdempotencyRecord(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="idempotency_records",
    )
    operation = models.CharField(max_length=40)
    key = models.UUIDField()
    request_hash = models.CharField(max_length=64)
    response_status = models.PositiveSmallIntegerField()
    response_body = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user", "operation", "key"], name="accounts_unique_idempotency_key"
            )
        ]


class AccountJob(models.Model):
    class Kind(models.TextChoices):
        UNLINK = "unlink", "카카오 연결 해제"
        PURGE = "purge", "계정 데이터 정리"
        STOP_ADS = "stop_ads", "광고 중지 확인"
        RECONCILE_UNLINK = "reconcile_unlink", "연결 해제 확인"

    class Status(models.TextChoices):
        PENDING = "pending", "대기"
        RUNNING = "running", "처리 중"
        COMPLETED = "completed", "완료"
        FAILED = "failed", "실패"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="account_jobs",
    )
    kind = models.CharField(max_length=32, choices=Kind)
    generation = models.UUIDField(default=uuid.uuid4)
    payload = models.TextField(blank=True)
    status = models.CharField(max_length=16, choices=Status, default=Status.PENDING)
    attempts = models.PositiveIntegerField(default=0)
    next_run_at = models.DateTimeField(default=timezone.now)
    lease_expires_at = models.DateTimeField(null=True, blank=True)
    last_error_code = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["kind", "generation"], name="accounts_unique_job_generation"
            )
        ]
        indexes = [models.Index(fields=["status", "next_run_at"], name="accounts_job_due_idx")]


class UnlinkEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    app_id = models.CharField(max_length=32)
    subject = models.TextField(blank=True)
    referrer_type = models.CharField(max_length=40)
    received_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)
    result_code = models.CharField(max_length=40, blank=True)


class AuditEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    actor_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="account_audit_actions",
    )
    target = models.UUIDField(null=True, blank=True)
    action = models.CharField(max_length=64)
    result_code = models.CharField(max_length=64)
    request_id = models.UUIDField(default=uuid.uuid4)
    created_at = models.DateTimeField(auto_now_add=True)


class IdentityDeletionLock(models.Model):
    identity_hmac = models.CharField(max_length=64, unique=True)
    key_version = models.PositiveSmallIntegerField(default=1)
    expires_at = models.DateTimeField()
    deletion_job = models.UUIDField()
    created_at = models.DateTimeField(auto_now_add=True)


class OwnershipClaim(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "확인 중"
        APPROVED = "approved", "승인"
        REJECTED = "rejected", "거절"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    product = models.ForeignKey(
        "growth.Product", on_delete=models.PROTECT, related_name="ownership_claims"
    )
    claimant = models.ForeignKey(
        AdvertiserAccount, on_delete=models.PROTECT, related_name="ownership_claims"
    )
    status = models.CharField(max_length=16, choices=Status, default=Status.PENDING)
    evidence_reference = models.CharField(max_length=300, blank=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="decided_ownership_claims",
    )
    decision_reason = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["product"],
                condition=Q(status="pending"),
                name="accounts_one_pending_claim_per_product",
            )
        ]
        ordering = ["-created_at"]
