import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone


class LegalAcceptance(models.Model):
    """화면에 실제 표시한 버전의 수락·철회 증빙. 개인정보 원문/IP는 담지 않는다."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    document = models.CharField(max_length=32)
    version = models.CharField(max_length=32)
    content_hash = models.CharField(max_length=64)
    accepted = models.BooleanField()
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["user", "document", "-created_at"], name="legal_acceptance_latest")
        ]
        default_permissions = ("view",)
        verbose_name = "법률 문서 동의"
        verbose_name_plural = "법률 문서 동의"


class BusinessVerification(models.Model):
    """기존 운영 승인과 분리한 사업자·대표자 확인. 기존 승인에서 자동 생성하지 않는다."""

    business = models.OneToOneField(
        "matching.BusinessAccount", on_delete=models.CASCADE, related_name="legal_verification"
    )
    registration_number = models.CharField("사업자등록번호", max_length=10)
    registered_representative = models.CharField("등록상 대표자", max_length=80)
    verified_name = models.CharField("검증한 상호", max_length=120, blank=True)
    identity_hash = models.CharField(max_length=64, blank=True, editable=False)
    evidence = models.CharField("검증 근거와 대표자 권한 확인", max_length=500, blank=True)
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="business_legal_reviews",
    )
    verified_at = models.DateTimeField("검증 시각", null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "사업자·대표자 검증"
        verbose_name_plural = verbose_name


class SharingGrant(models.Model):
    channel = models.ForeignKey(
        "creators.Channel", on_delete=models.CASCADE, related_name="sharing_grants"
    )
    recipient = models.ForeignKey(
        "matching.BusinessAccount", null=True, blank=True, on_delete=models.CASCADE
    )
    # recipient=NULL은 모든 검증 광고주라는 명시적인 수신 대상 선택이다.
    all_verified_businesses = models.BooleanField(default=False)
    scopes = models.JSONField(default=list)
    document_version = models.CharField(max_length=32)
    content_hash = models.CharField(max_length=64)
    granted_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "비공개 분석 제공 동의"
        verbose_name_plural = verbose_name
        default_permissions = ("view",)


class SupplyPurchase(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    quote = models.ForeignKey(
        "billing.UnlockQuote", on_delete=models.PROTECT, related_name="supplies"
    )
    order = models.ForeignKey(
        "billing.PaymentOrder", on_delete=models.PROTECT, related_name="supplies"
    )
    entry = models.ForeignKey("billing.CreditEntry", on_delete=models.PROTECT)
    channel_id = models.UUIDField()
    starts_at = models.DateTimeField()
    expires_at = models.DateTimeField()
    document_version = models.CharField(max_length=32)
    content_hash = models.CharField(max_length=64)
    terms_version = models.CharField(max_length=32)
    terms_hash = models.CharField(max_length=64)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["quote", "channel_id"], name="supply_channel_once")
        ]
        default_permissions = ("view",)
        verbose_name = "채널 이용권 공급 증빙"
        verbose_name_plural = verbose_name


class SupplyReturn(models.Model):
    supply = models.OneToOneField(SupplyPurchase, on_delete=models.PROTECT, primary_key=True)
    case = models.ForeignKey("SupportCase", on_delete=models.PROTECT)
    entry = models.OneToOneField("billing.CreditEntry", on_delete=models.PROTECT)
    refund = models.OneToOneField("billing.Refund", on_delete=models.PROTECT)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        default_permissions = ("view",)
        verbose_name = "법정·예외 반환 보상"
        verbose_name_plural = verbose_name


class FinancialIdentity(models.Model):
    wallet = models.OneToOneField("billing.Wallet", on_delete=models.PROTECT, primary_key=True)
    identity_encrypted = models.TextField(editable=False)
    retain_until = models.DateTimeField(db_index=True)

    class Meta:
        default_permissions = ("view",)
        verbose_name = "분리 보관 거래 신원"
        verbose_name_plural = verbose_name


class SettlementRecord(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.ForeignKey(
        "billing.PaymentOrder", on_delete=models.PROTECT, related_name="settlements"
    )
    provider_reference = models.CharField("PG 정산 증빙 참조", unique=True, max_length=120)
    fee = models.PositiveIntegerField("PG 수수료")
    net_amount = models.IntegerField("PG 정산 금액")
    bank_amount = models.IntegerField("실제 입금 금액")
    settled_at = models.DateTimeField("정산일")

    class Meta:
        verbose_name = "PG·실입금 대사 자료"
        verbose_name_plural = verbose_name


class AdvertisingRecord(models.Model):
    policy_hash = models.CharField(max_length=64, primary_key=True)
    public_content = models.JSONField()
    published_at = models.DateTimeField(default=timezone.now)
    retain_until = models.DateTimeField(db_index=True)

    class Meta:
        default_permissions = ("view",)
        verbose_name = "상품 표시·광고 보존"
        verbose_name_plural = verbose_name


class LegalDocumentRevision(models.Model):
    document = models.CharField(max_length=32)
    version = models.CharField(max_length=32)
    content_hash = models.CharField(max_length=64)
    content = models.JSONField()

    class Meta:
        default_permissions = ("view",)
        constraints = [
            models.UniqueConstraint(fields=["document", "version"], name="legal_revision_version")
        ]
        verbose_name = "공개 법률 문서 버전"
        verbose_name_plural = verbose_name


class SupportCase(models.Model):
    class Kind(models.TextChoices):
        BILLING = "BILLING", "결제·예외 환불"
        PRIVACY = "PRIVACY", "개인정보 권리 요청"
        DISPUTE = "DISPUTE", "불만·분쟁"

    class Status(models.TextChoices):
        OPEN = "OPEN", "접수"
        REVIEW = "REVIEW", "확인 중"
        RESOLVED = "RESOLVED", "처리 완료"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL
    )
    kind = models.CharField("유형", max_length=16, choices=Kind, default=Kind.BILLING)
    status = models.CharField("상태", max_length=16, choices=Status, default=Status.OPEN)
    reason = models.TextField("접수 내용", max_length=3000)
    resolution = models.TextField("처리 결과", max_length=3000, blank=True)
    external_reference = models.CharField("외부 처리 증빙 참조", max_length=120, blank=True)
    supply = models.ForeignKey(SupplyPurchase, null=True, blank=True, on_delete=models.PROTECT)
    refund = models.ForeignKey("billing.Refund", null=True, blank=True, on_delete=models.PROTECT)
    due_at = models.DateTimeField("처리 기한")
    resolved_at = models.DateTimeField("종료 시각", null=True, blank=True)
    retain_until = models.DateTimeField("보존 종료", null=True, blank=True, db_index=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = "고객지원·권리 요청"
        verbose_name_plural = verbose_name


class ReportRetention(models.Model):
    """기존 직접 거래 신고의 처리 완료일과 3년 보존을 별도로 관리한다."""

    report = models.OneToOneField(
        "matching.Report",
        on_delete=models.CASCADE,
        primary_key=True,
        related_name="legal_retention",
    )
    resolved_at = models.DateTimeField(null=True, blank=True)
    retain_until = models.DateTimeField(null=True, blank=True, db_index=True)

    class Meta:
        default_permissions = ("view",)
        verbose_name = "직접 거래 신고 보존"
        verbose_name_plural = verbose_name


class ReleaseApproval(models.Model):
    """비공개 운영 보관소의 근거를 참조한다. 단순 환경 플래그를 승인으로 취급하지 않는다."""

    class Kind(models.TextChoices):
        COMMERCE = "COMMERCE", "통신판매업 신고"
        PG = "PG", "PG 상품·계약·카드사 승인"
        GOOGLE = "GOOGLE", "OAuth 검증"
        YOUTUBE = "YOUTUBE", "파생 지표·유료 공유 허용 범위"
        REFUND = "REFUND", "168시간 상품 청약철회 제한 검토"
        PRIVACY = "PRIVACY", "실제 수탁자·국외이전·제공 범위"
        TAX = "TAX", "세무·신고 적용 확인"

    class Decision(models.TextChoices):
        PENDING = "PENDING", "미확인"
        SATISFIED = "SATISFIED", "요건 충족"
        NOT_SATISFIED = "NOT_SATISFIED", "요건 미충족"

    kind = models.CharField(primary_key=True, max_length=16, choices=Kind)
    decision = models.CharField(
        "확인 결과", max_length=16, choices=Decision, default=Decision.PENDING
    )
    policy_hash = models.CharField("적용 문서 지문", max_length=64)
    evidence_reference = models.CharField("비공개 근거 참조", max_length=300)
    scope = models.TextField("확인한 적용 범위", max_length=2000)
    approved_at = models.DateTimeField("확인 시각")
    expires_at = models.DateTimeField("재확인 기한", null=True, blank=True)
    revoked_at = models.DateTimeField("중지 시각", null=True, blank=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)

    class Meta:
        verbose_name = "출시 조건 확인"
        verbose_name_plural = verbose_name
