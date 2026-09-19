"""카카오 중심 계정과 로그인 시도 기록을 보존한다."""

from django.conf import settings
from django.db import models
from django.utils import timezone


class KakaoIdentity(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    subject_hash = models.CharField(max_length=64, unique=True)
    linked = models.BooleanField(default=True)
    unlinked_at = models.DateTimeField(null=True)
    withdrawn_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    signup_terms = models.JSONField("카카오 가입 약관 동의 내역", default=list)


class KakaoAttempt(models.Model):
    state_hash = models.CharField(max_length=64, unique=True)
    browser_hash = models.CharField(max_length=64)
    surface = models.CharField(max_length=16)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.CASCADE)
    expires_at = models.DateTimeField()
    consumed = models.BooleanField(default=False)
    created_at = models.DateTimeField(default=timezone.now)


class WithdrawalRecord(models.Model):
    """즉시 확정된 탈퇴의 식별 기록. 본인 확인·분쟁 대응용으로 1년 보관한다."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL
    )
    subject_hash = models.CharField(max_length=64)
    reason = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

