"""카카오 중심 계정과 로그인 시도 기록을 보존한다."""

from django.conf import settings
from django.db import models
from django.utils import timezone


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
