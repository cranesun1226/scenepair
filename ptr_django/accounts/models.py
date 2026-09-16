"""카카오 중심 계정과 로그인 시도 기록을 보존한다."""

from django.conf import settings
from django.db import models
from django.utils import timezone


class KakaoIdentity(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    subject_hash = models.CharField(max_length=64, unique=True)
    linked = models.BooleanField(default=True)
    unlinked_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    signup_terms = models.JSONField("카카오 가입 약관 동의 내역", default=list)


class KakaoToken(models.Model):
    """카카오톡 '나에게 보내기' 발송에 필요한 최소 토큰. 암호화해 보관한다."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    access_encrypted = models.TextField()
    refresh_encrypted = models.TextField(blank=True)
    expires_at = models.DateTimeField()
    updated_at = models.DateTimeField(auto_now=True)


class KakaoAttempt(models.Model):
    state_hash = models.CharField(max_length=64, unique=True)
    browser_hash = models.CharField(max_length=64)
    surface = models.CharField(max_length=16)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.CASCADE)
    expires_at = models.DateTimeField()
    consumed = models.BooleanField(default=False)
    created_at = models.DateTimeField(default=timezone.now)


