"""카카오 중심 계정과 로그인 시도 기록을 보존한다."""

import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone


class BetaSubscription(models.Model):
    email = models.EmailField("알림 이메일", max_length=254, unique=True)
    consent_version = models.CharField("동의 문구 버전", max_length=20)
    created_at = models.DateTimeField("신청 시각", default=timezone.now)
    expires_at = models.DateTimeField("보관 종료", db_index=True)

    class Meta:
        verbose_name = "베타 출시 알림 신청"
        verbose_name_plural = "베타 출시 알림 신청"


class KakaoIdentity(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, verbose_name="회원", on_delete=models.CASCADE
    )
    subject_hash = models.CharField("카카오 식별 해시", max_length=64, unique=True)
    linked = models.BooleanField("연결됨", default=True)
    unlinked_at = models.DateTimeField("연결 해제 시각", null=True)
    withdrawn_at = models.DateTimeField("탈퇴 시각", null=True)
    created_at = models.DateTimeField("연결 시각", auto_now_add=True)
    signup_terms = models.JSONField("카카오 가입 약관 동의 내역", default=list)

    def __str__(self):
        return f"{self.user} · {'연결' if self.linked else '연결 해제'}"

    class Meta:
        verbose_name = "카카오 연결"
        verbose_name_plural = "카카오 연결"


class KakaoAttempt(models.Model):
    state_hash = models.CharField("state 해시", max_length=64, unique=True)
    browser_hash = models.CharField("브라우저 해시", max_length=64)
    surface = models.CharField("가입 화면", max_length=16)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="회원",
        null=True,
        on_delete=models.CASCADE,
    )
    expires_at = models.DateTimeField("만료 시각")
    consumed = models.BooleanField("사용 완료", default=False)
    created_at = models.DateTimeField("생성 시각", default=timezone.now)

    def __str__(self):
        return f"카카오 로그인 시도 #{self.pk}"

    class Meta:
        verbose_name = "카카오 로그인 시도"
        verbose_name_plural = "카카오 로그인 시도"


class WithdrawalRecord(models.Model):
    """즉시 확정된 탈퇴의 식별 기록. 본인 확인·분쟁 대응용으로 1년 보관한다."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="회원",
        null=True,
        on_delete=models.SET_NULL,
    )
    subject_hash = models.CharField("카카오 식별 해시", max_length=64)
    reason = models.CharField("탈퇴 사유", max_length=200, blank=True)
    created_at = models.DateTimeField("탈퇴 시각", auto_now_add=True)

    def __str__(self):
        return f"탈퇴 기록 #{self.pk} · {self.created_at:%Y-%m-%d}"

    class Meta:
        verbose_name = "회원 탈퇴 기록"
        verbose_name_plural = "회원 탈퇴 기록"


class AdminCredential(models.Model):
    """운영자 MFA. 비밀키는 전용 키로 암호화하고 복구/등록 코드는 해시만 보관한다."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    secret = models.TextField(blank=True)
    confirmed_at = models.DateTimeField(null=True)
    last_step = models.BigIntegerField(default=-1)
    recovery_hashes = models.JSONField(default=list)
    enrollment_hash = models.CharField(max_length=64, blank=True)
    enrollment_expires_at = models.DateTimeField(null=True)
    version = models.PositiveBigIntegerField(default=1)
    emergency = models.BooleanField(default=False)

    class Meta:
        default_permissions = ()
        permissions = [
            ("force_withdraw_member", "미정산 회원 강제 탈퇴"),
            ("manage_operator_access", "운영자 권한 관리"),
        ]


class AdminAuthLimit(models.Model):
    """Redis 장애에도 유지되는 계정/IP별 인증 시도 예산."""

    key = models.CharField(max_length=64, primary_key=True)
    window_at = models.DateTimeField(default=timezone.now, db_index=True)
    attempts = models.PositiveIntegerField(default=0)

    class Meta:
        default_permissions = ()


class AdminAuditEvent(models.Model):
    """자유 입력·주소·IP·인증 값을 담지 않는 운영 보안 감사와 경보 아웃박스."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    actor_key = models.CharField(max_length=64, blank=True)
    subject_key = models.CharField(max_length=64, blank=True)
    ip_key = models.CharField(max_length=64, blank=True)
    event = models.CharField(max_length=48)
    reason = models.CharField(max_length=32, blank=True)
    resource = models.CharField(max_length=120, blank=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    alert_status = models.CharField(max_length=8, blank=True, db_index=True)
    alert_attempts = models.PositiveSmallIntegerField(default=0)
    alert_after = models.DateTimeField(default=timezone.now)

    class Meta:
        default_permissions = ("view",)
        ordering = ("-created_at",)
        verbose_name = "운영 보안 감사"
        verbose_name_plural = "운영 보안 감사"


class EmailIdentity(models.Model):
    """연락처와 분리된, 소유 확인을 마친 로그인 이메일."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    email = models.EmailField(unique=True, max_length=254)
    verified_at = models.DateTimeField(default=timezone.now)


class EntryAttempt(models.Model):
    """가입 전 인증 상태. 브라우저 세션에 보관한 UUID로만 접근한다."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(blank=True, max_length=254)
    password_hash = models.CharField(max_length=256, blank=True)
    kakao_subject = models.CharField(max_length=64, blank=True)
    name = models.CharField(max_length=150, blank=True)
    signup_terms = models.JSONField(default=list)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.CASCADE)
    auth_hash = models.CharField(max_length=128, blank=True)
    purpose = models.CharField(max_length=16, default="signup")
    role = models.CharField(max_length=16, blank=True)
    email_code = models.CharField(max_length=64, blank=True)
    email_verified = models.BooleanField(default=False)
    phone = models.CharField(max_length=16, blank=True)
    phone_code = models.CharField(max_length=64, blank=True)
    phone_verified_at = models.DateTimeField(null=True)
    email_tries = models.PositiveSmallIntegerField(default=0)
    phone_tries = models.PositiveSmallIntegerField(default=0)
    email_sent_at = models.DateTimeField(null=True)
    phone_sent_at = models.DateTimeField(null=True)
    expires_at = models.DateTimeField(db_index=True)
    consumed = models.BooleanField(default=False)


class EntryLimit(models.Model):
    key = models.CharField(max_length=64, primary_key=True)
    window_at = models.DateTimeField(default=timezone.now)
    count = models.PositiveIntegerField(default=0)


class ConsoleTicket(models.Model):
    token_hash = models.CharField(max_length=64, unique=True)
    state_hash = models.CharField(max_length=64)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    auth_hash = models.CharField(max_length=128)
    role = models.CharField(max_length=16)
    expires_at = models.DateTimeField(db_index=True)
    consumed = models.BooleanField(default=False)


class VerifiedPhone(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    phone = models.CharField(max_length=16)
    verified_at = models.DateTimeField(default=timezone.now)
