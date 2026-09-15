"""기업 인증과 운영 매칭의 요청·동의·협의 기록을 보존한다."""

import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q


class BusinessAccount(models.Model):
    class Status(models.TextChoices):
        UNVERIFIED = "UNVERIFIED", "인증 전"
        EMAIL_CONFIRMED = "EMAIL_CONFIRMED", "회사 이메일 확인"
        IN_REVIEW = "IN_REVIEW", "자료 검수 중"
        NEEDS_INFO = "NEEDS_INFO", "자료 보완 필요"
        REVIEW_APPROVED = "REVIEW_APPROVED", "자료 검수 완료"

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    name = models.CharField("기업명", max_length=120, blank=True)
    website = models.URLField("기업 사이트", blank=True)
    representative = models.CharField("담당자 이름", max_length=80, blank=True)
    login_email = models.EmailField("Google에서 확인된 연락 이메일")
    corporate_email = models.EmailField("회사 이메일", blank=True)
    status = models.CharField("인증 상태", max_length=24, choices=Status, default=Status.UNVERIFIED)
    review_note = models.TextField("기업에 전달할 검수 안내", blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="business_reviews",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    consented_at = models.DateTimeField()
    updated_at = models.DateTimeField(auto_now=True)

    @property
    def verified(self):
        return self.status in [self.Status.EMAIL_CONFIRMED, self.Status.REVIEW_APPROVED]

    def __str__(self):
        return self.name or "기업 정보 등록 전"

    class Meta:
        verbose_name = "기업 인증"
        verbose_name_plural = "기업 인증"


class BusinessOAuthAttempt(models.Model):
    state_hash = models.CharField(max_length=64, unique=True)
    browser_hash = models.CharField(max_length=64)
    verifier_encrypted = models.TextField()
    nonce = models.CharField(max_length=128)
    code_encrypted = models.TextField(blank=True)
    returned = models.BooleanField(default=False)
    cancelled = models.BooleanField(default=False)
    consumed = models.BooleanField(default=False)
    expires_at = models.DateTimeField()


class CorporateEmailChallenge(models.Model):
    business = models.ForeignKey(BusinessAccount, on_delete=models.CASCADE)
    email = models.EmailField()
    token_hash = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)
    consumed = models.BooleanField(default=False)


class VerificationDocument(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    business = models.ForeignKey(
        BusinessAccount, on_delete=models.CASCADE, related_name="documents"
    )
    filename = models.CharField(max_length=120)
    content_type = models.CharField(max_length=64)
    content = models.BinaryField()
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "비공개 인증자료"
        verbose_name_plural = "비공개 인증자료"


class ContactPreference(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    email = models.EmailField(blank=True)
    email_enabled = models.BooleanField(default=False)


class CollaborationProfile(models.Model):
    channel = models.OneToOneField(
        "creators.Channel", on_delete=models.CASCADE, related_name="collaboration"
    )
    available = models.BooleanField("매칭 참여", default=False)
    categories = models.CharField("협업 가능 업종", max_length=300, blank=True)
    excluded_categories = models.CharField("제외 업종", max_length=300, blank=True)
    minimum_fee = models.PositiveBigIntegerField("최소 희망 보수(원)", default=0)
    formats = models.CharField("가능한 콘텐츠 형식", max_length=120, blank=True)
    availability = models.CharField("가능 일정", max_length=300, blank=True)
    notes = models.TextField("협업 조건", blank=True)
    consented_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.channel.metadata.get("title", "채널")

    class Meta:
        verbose_name = "유튜버 협업 조건"
        verbose_name_plural = "유튜버 협업 조건"


class Campaign(models.Model):
    class Status(models.TextChoices):
        DRAFT = "DRAFT", "초안"
        RECEIVED = "RECEIVED", "접수"
        NEEDS_INFO = "NEEDS_INFO", "조건 보완 요청"
        SOURCING = "SOURCING", "섭외 중"
        PROPOSED = "PROPOSED", "후보 제안"
        NEGOTIATING = "NEGOTIATING", "협의 중"
        AGREED = "AGREED", "조건 확정"
        COMPLETED = "COMPLETED", "완료"
        CLOSED = "CLOSED", "종료"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    business = models.ForeignKey(
        BusinessAccount, on_delete=models.CASCADE, related_name="campaigns"
    )
    title = models.CharField("요청 제목", max_length=120)
    brand = models.CharField("브랜드·제품", max_length=120)
    product_url = models.URLField("제품 URL", blank=True)
    category = models.CharField("업종", max_length=80)
    objective = models.CharField("캠페인 목표", max_length=300)
    audience = models.CharField("목표 시청자", max_length=300)
    budget_min = models.PositiveBigIntegerField("최소 총예산(원)")
    budget_max = models.PositiveBigIntegerField("최대 총예산(원)")
    format = models.CharField("콘텐츠 형식", max_length=80)
    schedule = models.CharField("희망 일정", max_length=300)
    deliverables = models.TextField("산출물·필수 메시지")
    rights = models.TextField("콘텐츠 활용 범위")
    revisions = models.PositiveSmallIntegerField("검수·수정 횟수", default=1)
    status = models.CharField("진행 상태", max_length=24, choices=Status, default=Status.DRAFT)
    public_note = models.TextField("기업에 전달할 진행 안내", blank=True)
    next_update_at = models.DateTimeField("다음 안내 시점", null=True, blank=True)
    operator = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="managed_campaigns",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.business} · {self.title}"

    class Meta:
        verbose_name = "매칭 요청"
        verbose_name_plural = "매칭 요청"
        constraints = [
            models.CheckConstraint(
                condition=Q(budget_max__gte=models.F("budget_min")), name="matching_budget_order"
            )
        ]


class MatchOffer(models.Model):
    class Status(models.TextChoices):
        DRAFT = "DRAFT", "운영 초안"
        SENT = "SENT", "참여 의향 확인 중"
        INTERESTED = "INTERESTED", "참여 의향 확인"
        COUNTER = "COUNTER", "조건 변경 요청"
        DECLINED = "DECLINED", "거절"
        SELECTED = "SELECTED", "기업 협의 요청"
        CONFIRMED = "CONFIRMED", "조건 확정"
        EXPIRED = "EXPIRED", "응답 기한 만료"
        WITHDRAWN = "WITHDRAWN", "제안 종료"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    campaign = models.ForeignKey(Campaign, on_delete=models.CASCADE, related_name="offers")
    channel = models.ForeignKey(
        "creators.Channel", on_delete=models.CASCADE, related_name="match_offers"
    )
    status = models.CharField("제안 상태", max_length=24, choices=Status, default=Status.DRAFT)
    proposed_fee = models.PositiveBigIntegerField("제안 보수(원)", default=0)
    creator_fee = models.PositiveBigIntegerField("유튜버 희망 보수(원)", null=True, blank=True)
    idea = models.TextField("콘텐츠 아이디어·응답", blank=True)
    available_schedule = models.CharField("유튜버 가능 일정", max_length=300, blank=True)
    operator_note = models.TextField("유튜버에게 전달할 제안 안내", blank=True)
    shared_fields = models.JSONField("기업 공유 승인 항목", default=list)
    share_consented_at = models.DateTimeField(null=True, blank=True)
    creator_contact_consent = models.BooleanField(default=False)
    business_contact_consent = models.BooleanField(default=False)
    final_terms = models.TextField("최종 거래 조건", blank=True)
    terms_version = models.PositiveIntegerField(default=0)
    business_approved_version = models.PositiveIntegerField(default=0)
    creator_approved_version = models.PositiveIntegerField(default=0)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField("제안 응답 기한")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.campaign.title} · {self.channel.metadata.get('title', '채널')}"

    class Meta:
        verbose_name = "섭외·매칭 제안"
        verbose_name_plural = "섭외·매칭 제안"
        constraints = [
            models.UniqueConstraint(
                fields=["campaign", "channel"], name="one_matching_offer_per_channel"
            )
        ]


class Discussion(models.Model):
    offer = models.ForeignKey(MatchOffer, on_delete=models.CASCADE, related_name="discussion")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    side = models.CharField(
        max_length=16, choices=[("business", "기업"), ("creator", "유튜버"), ("operator", "포투런")]
    )
    text = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "협의 기록"
        verbose_name_plural = "협의 기록"


class Notification(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    surface = models.CharField(max_length=16, choices=[("business", "기업"), ("creator", "유튜버")])
    text = models.CharField(max_length=300)
    read_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    email_status = models.CharField(max_length=16, default="PENDING")
    email_attempts = models.PositiveSmallIntegerField(default=0)
    next_email_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "매칭 알림"
        verbose_name_plural = "매칭 알림"


class OperationLog(models.Model):
    campaign = models.ForeignKey(
        Campaign, null=True, blank=True, on_delete=models.CASCADE, related_name="operation_logs"
    )
    business = models.ForeignKey(BusinessAccount, null=True, blank=True, on_delete=models.CASCADE)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    action = models.CharField(max_length=120)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "운영 이력"
        verbose_name_plural = "운영 이력"
