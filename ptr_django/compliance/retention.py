"""일반 대화와 법정 증빙을 분리한다. 원장 숫자·멱등 식별자는 삭제하지 않는다."""

import json
from datetime import timedelta

from cryptography.fernet import Fernet
from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from accounts.models import WithdrawalRecord
from billing.models import PaymentOrder, Refund, Wallet
from matching.models import (
    Brief,
    InquiryThread,
    MatchOffer,
    Message,
    Publication,
    Report,
    ReviewComment,
    RoomFile,
    SchedulePlan,
    Settlement,
    Submission,
)

from .content import CONTENT, POLICY_HASH
from .models import (
    AdvertisingRecord,
    BusinessVerification,
    FinancialIdentity,
    LegalAcceptance,
    SharingGrant,
    SupportCase,
)


def archive_advertising():
    from django.core.exceptions import ValidationError

    from .content import DOCUMENTS
    from .models import LegalDocumentRevision

    for key, doc in DOCUMENTS.items():
        row, _ = LegalDocumentRevision.objects.get_or_create(
            document=key,
            version=doc["version"],
            defaults={"content_hash": doc["hash"], "content": doc},
        )
        if row.content_hash != doc["hash"]:
            raise ValidationError("이미 공개한 문서 내용을 변경하려면 새 문서 버전이 필요합니다.")
    now = timezone.now()
    row, created = AdvertisingRecord.objects.get_or_create(
        policy_hash=POLICY_HASH,
        defaults={
            "public_content": CONTENT,
            "published_at": now,
            "retain_until": now + timedelta(days=184),
        },
    )
    if created:
        previous = (
            AdvertisingRecord.objects.exclude(pk=POLICY_HASH).order_by("-published_at").first()
        )
        if previous:
            # 오래 공개했던 표시도 교체 시점부터 6개월 보존한다.
            AdvertisingRecord.objects.filter(pk=previous.pk).update(
                retain_until=now + timedelta(days=184)
            )
    return row


def held_users():
    from django.contrib.auth import get_user_model

    cases = SupportCase.objects.exclude(status=SupportCase.Status.RESOLVED)
    reports = Report.objects.filter(status=Report.Status.PENDING)
    return get_user_model().objects.filter(
        Q(pk__in=cases.values("user_id"))
        | Q(pk__in=reports.values("reporter_id"))
        | Q(pk__in=reports.values("reported_user_id"))
        | Q(pk__in=reports.values("advertiser__linked_business__user_id"))
        | Q(pk__in=reports.values("offer__channel__user_id"))
        | Q(pk__in=reports.values("offer__advertiser__linked_business__user_id"))
        | Q(pk__in=reports.values("inquiry__channel__user_id"))
        | Q(pk__in=reports.values("inquiry__advertiser__linked_business__user_id"))
    )


def retain_identity(user):
    """탈퇴 전에 법정 거래 상대 식별에 필요한 최소 등록 정보만 암호화한다."""
    wallet = Wallet.objects.filter(business__user=user).first()
    if wallet is None:
        return
    last = wallet.entries.order_by("-created_at").first()
    if last is None or last.created_at < timezone.now() - timedelta(days=365 * 5 + 2):
        return
    business = wallet.business
    proof = BusinessVerification.objects.filter(business=business).first()
    data = {
        "name": business.name,
        "registration_number": proof.registration_number if proof else "",
        "registered_representative": proof.registered_representative if proof else "",
    }
    encrypted = (
        Fernet(settings.PAYMENT_TOKEN_ENCRYPTION_KEY.encode())
        .encrypt(json.dumps(data, ensure_ascii=False).encode("utf-8"))
        .decode()
    )
    FinancialIdentity.objects.update_or_create(
        wallet=wallet,
        defaults={
            "identity_encrypted": encrypted,
            "retain_until": last.created_at + timedelta(days=365 * 5 + 2),
        },
    )


def withdraw_privacy(user):
    from .content import DOCUMENTS
    from .services import save_acceptances

    SharingGrant.objects.filter(channel__user=user, revoked_at__isnull=True).update(
        revoked_at=timezone.now()
    )
    doc = DOCUMENTS["analytics"]
    save_acceptances(
        user, {"analytics": {"version": doc["version"], "hash": doc["hash"], "accepted": False}}
    )
    privacy = DOCUMENTS["privacy"]
    if LegalAcceptance.objects.filter(user=user, document="youtube", accepted=True).exists():
        LegalAcceptance.objects.create(
            user=user,
            document="youtube",
            version=privacy["version"],
            content_hash=privacy["hash"],
            accepted=False,
        )
    BusinessVerification.objects.filter(business__user=user).delete()
    # 계약 조건은 전용 기록에 보관한다. 일반 대화 전체를 거래 증빙으로 간주하지 않는다.
    if not held_users().filter(pk=user.pk).exists():
        RoomFile.objects.filter(uploader=user).delete()
        Message.objects.filter(author=user, kind=Message.Kind.TEXT).delete()


@transaction.atomic
def purge_expired(now=None):
    now = now or timezone.now()
    from accounts.models import BetaSubscription, ConsoleTicket, EntryAttempt, EntryLimit

    BetaSubscription.objects.filter(expires_at__lte=now).delete()
    EntryAttempt.objects.filter(expires_at__lte=now).delete()
    ConsoleTicket.objects.filter(expires_at__lte=now).delete()
    EntryLimit.objects.filter(window_at__lte=now - timedelta(days=2)).delete()
    hold_users = held_users().values("pk")
    # 사용자 행부터 잠가 새 환불·탈퇴·법적 보존 처리가 들어오는 순서를 맞춘다.
    identities = (
        FinancialIdentity.objects.filter(
            retain_until__lte=now,
            wallet__balance=0,
            wallet__reserved=0,
            wallet__review_required=False,
        )
        .exclude(wallet__business__user_id__in=hold_users)
        .exclude(wallet__orders__status__in=["CREATED", "CONFIRMING", "REVIEW"])
        .exclude(wallet__entries__created_at__gt=now - timedelta(days=365 * 5 + 2))
    )
    for item in identities.select_related("wallet__business")[:100]:
        from django.contrib.auth import get_user_model

        get_user_model().objects.select_for_update().get(pk=item.wallet.business.user_id)
        wallet = Wallet.objects.select_for_update().get(pk=item.wallet_id)
        if (
            wallet.balance
            or wallet.reserved
            or wallet.review_required
            or wallet.orders.filter(status__in=["CREATED", "CONFIRMING", "REVIEW"]).exists()
        ):
            continue
        if wallet.entries.filter(created_at__gt=now - timedelta(days=365 * 5 + 2)).exists():
            continue
        PaymentOrder.objects.filter(wallet=wallet).update(
            payment_key_encrypted="", payment_key_hash="", receipt_url=""
        )
        Refund.objects.filter(order__wallet=wallet).exclude(manual_reference="").update(
            manual_reference=""
        )
        wallet.quotes.update(selection=[], filters={}, result={})
        LegalAcceptance.objects.filter(
            user_id=item.wallet.business.user_id, user__is_active=False
        ).delete()
        item.delete()
    # 표시·광고 6개월. 동의 증빙 원문 버전은 별도 법률 문서 이력으로 유지한다.
    AdvertisingRecord.objects.filter(retain_until__lte=now).exclude(
        policy_hash=POLICY_HASH
    ).delete()
    SharingGrant.objects.filter(
        Q(revoked_at__lt=now - timedelta(days=365)) | Q(expires_at__lt=now - timedelta(days=365))
    ).delete()
    # 완료된 불만·분쟁의 자유 입력·연락 식별자를 3년 후 파기한다.
    SupportCase.objects.filter(status=SupportCase.Status.RESOLVED, retain_until__lte=now).update(
        reason="", resolution="", external_reference="", user=None
    )
    Report.objects.exclude(status=Report.Status.PENDING).filter(
        legal_retention__retain_until__lte=now
    ).delete()
    # 탈퇴 뒤 일반 동의 증빙은 1년. 거래 연계 약관 증빙은 거래 신원 보존까지 유지한다.
    former = WithdrawalRecord.objects.filter(created_at__lt=now - timedelta(days=365)).exclude(
        user_id__in=hold_users
    )
    LegalAcceptance.objects.filter(user_id__in=former.values("user_id")).exclude(
        user_id__in=FinancialIdentity.objects.values("wallet__business__user_id")
    ).delete()
    # 종료된 대화는 종료 후 1년. 계약 조건·결제 기록에만 별도 5년 기준을 적용한다.
    offers = (
        MatchOffer.objects.filter(
            Q(closed_at__lt=now - timedelta(days=365))
            | Q(progress="SETTLED", updated_at__lt=now - timedelta(days=365))
        )
        .exclude(channel__user_id__in=hold_users)
        .exclude(advertiser__linked_business__user_id__in=hold_users)
    )
    threads = (
        InquiryThread.objects.filter(status="CLOSED", updated_at__lt=now - timedelta(days=365))
        .exclude(channel__user_id__in=hold_users)
        .exclude(advertiser__linked_business__user_id__in=hold_users)
    )
    RoomFile.objects.filter(
        Q(offer_id__in=offers.values("pk")) | Q(inquiry_id__in=threads.values("pk"))
    ).delete()
    Message.objects.filter(
        Q(offer_id__in=offers.values("pk")) | Q(inquiry_id__in=threads.values("pk"))
    ).delete()
    old_contracts = (
        MatchOffer.objects.filter(
            Q(pk__in=offers.values("pk"), confirmed_at__isnull=True)
            | Q(closed_at__lt=now - timedelta(days=365 * 5 + 2))
            | Q(progress="SETTLED", updated_at__lt=now - timedelta(days=365 * 5 + 2))
        )
        .exclude(channel__user_id__in=hold_users)
        .exclude(advertiser__linked_business__user_id__in=hold_users)
    )
    old_contracts.update(
        final_terms="",
        idea="",
        available_schedule="",
        shared_fields=[],
        deliverables="",
        rights="",
        product_name="",
        product_url="",
        operator_note="",
        business_note="",
    )
    Brief.objects.filter(offer__in=old_contracts).update(
        key_points="", required="", forbidden="", notes=""
    )
    SchedulePlan.objects.filter(offer__in=old_contracts).update(note="")
    Submission.objects.filter(offer__in=old_contracts).update(url="", note="", review_note="")
    ReviewComment.objects.filter(submission__offer__in=old_contracts).delete()
    Settlement.objects.filter(offer__in=old_contracts).update(note="")
    Publication.objects.filter(offer__in=old_contracts).update(
        url="", video_id="", checks={}, metrics={}, metrics_at=None
    )
    Publication.objects.filter(metrics_at__lt=now - timedelta(days=30)).update(
        metrics={}, metrics_at=None
    )
