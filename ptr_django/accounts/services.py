"""카카오 연결해제와 회원 탈퇴의 정리 로직을 한곳에서 관리한다."""

import uuid
from importlib import import_module

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.core.cache import caches
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from creators.services import remove_channel, scrub_channel_for_withdrawal
from matching.models import (
    BusinessAccount,
    BusinessLogo,
    CollaborationPrice,
    CollaborationProfile,
    ContactPreference,
    InquiryThread,
    MatchOffer,
    Notification,
    QuickPhrase,
)
from matching.services import log

from .models import KakaoAttempt, KakaoIdentity, WithdrawalRecord

WITHDRAWN_PREFIX = "withdrawn:"


def invalidate_sessions(user_id):
    from .models import ConsoleTicket

    ConsoleTicket.objects.filter(user_id=user_id).delete()
    # 전수 스캔이라 세션이 크게 늘면 유저별 세션 목록으로 교체한다.
    # cached_db 세션은 DB 행과 캐시 항목을 함께 지워야 로그아웃이 즉시 반영된다.
    store = import_module(settings.SESSION_ENGINE).SessionStore()
    cache = caches[settings.SESSION_CACHE_ALIAS]
    prefix = getattr(store, "cache_key_prefix", "")
    cache_keys = []
    for session in Session.objects.all().iterator():
        if str(session.get_decoded().get("_auth_user_id", "")) == str(user_id):
            if prefix:
                cache_keys.append(prefix + session.session_key)
            session.delete()
    if cache_keys:
        cache.delete_many(cache_keys)


def unlink_cleanup(user, withdrawing=False):
    """연결해제 정리. 세션·수집·연락처는 지우고 거래 골격은 남긴다.
    카카오 연결은 인플루언서 전용이므로 광고주 기록은 건드리지 않는다."""
    from creators.models import Channel, PendingConnection

    invalidate_sessions(user.pk)
    for channel in Channel.objects.filter(user=user):
        registered = CollaborationProfile.objects.filter(
            channel=channel, onboarded_at__isnull=False
        ).exists()
        if not withdrawing and registered:
            # 외부 수집 연결 해제는 등록·탐색 노출을 취소하지 않는다.
            remove_channel(channel.pk, user, keep_placeholder=True)
        elif channel.match_offers.exists() or channel.inquiries.exists():
            scrub_channel_for_withdrawal(channel.pk, user)
        else:
            remove_channel(channel.pk, user)
    PendingConnection.objects.filter(user=user).delete()
    ContactPreference.objects.filter(user=user).update(
        email="",
        phone="",
        phone_source="",
        email_verified=False,
        email_enabled=False,
    )


def anonymize_for_withdrawal(user):
    """탈퇴 추가 정리. 알림·문서·광고주 식별 정보를 지우고 거래 골격만 남긴다."""
    from .models import ConsoleTicket, EmailIdentity, EntryAttempt, VerifiedPhone

    EmailIdentity.objects.filter(user=user).delete()
    VerifiedPhone.objects.filter(user=user).delete()
    EntryAttempt.objects.filter(user=user).delete()
    ConsoleTicket.objects.filter(user=user).delete()
    KakaoAttempt.objects.filter(user=user).delete()
    Notification.objects.filter(user=user).delete()
    QuickPhrase.objects.filter(user=user).delete()
    InquiryThread.objects.filter(
        Q(advertiser__linked_business__user=user) | Q(channel__user=user), status="OPEN"
    ).update(status="CLOSED", updated_at=timezone.now())
    BusinessLogo.objects.filter(business__user=user).delete()
    CollaborationProfile.objects.filter(channel__user=user).update(
        available=False,
        consented_at=None,
        onboarded_at=None,
        minimum_fee=0,
        maximum_fee=None,
        categories="",
        excluded_categories="",
        formats="",
        availability="",
        notes="",
    )
    CollaborationPrice.objects.filter(profile__channel__user=user).delete()
    for business in BusinessAccount.objects.filter(user=user):
        business.name = "탈퇴한 광고주"
        business.website = ""
        business.representative = ""
        business.login_email = ""
        business.contact_phone = ""
        business.contact_email = ""
        business.waitlist_requested_at = None
        business.status = "UNVERIFIED"
        business.review_note = ""
        business.reviewed_by = None
        business.reviewed_at = None
        business.directory_registered_at = None
        business.consented_at = None
        business.save()


@transaction.atomic
def apply_kakao_unlink(identity_id):
    """카카오 측 연결해제를 반영한다. 같은 계정의 재연동은 유지한다."""
    identity = KakaoIdentity.objects.select_for_update().get(pk=identity_id)
    if identity.withdrawn_at:
        return identity
    identity.linked = False
    identity.unlinked_at = timezone.now()
    identity.save(update_fields=["linked", "unlinked_at"])
    unlink_cleanup(identity.user)
    log(identity.user, "카카오 연결 해제")
    return identity


def withdrawal_blocked(user):
    """정산 전 확정 협업이 있으면 탈퇴를 막는다."""
    return credit_withdrawal_blocked(user) or (
        MatchOffer.objects.filter(
            Q(channel__user=user) | Q(advertiser__linked_business__user=user),
            status="CONFIRMED",
        )
        .exclude(progress="SETTLED")
        .exists()
    )


def credit_withdrawal_blocked(user):
    from billing.models import Wallet

    return (
        Wallet.objects.filter(business__user=user)
        .filter(
            Q(balance__gt=0)
            | Q(reserved__gt=0)
            | Q(review_required=True)
            | Q(orders__status__in=["CREATED", "CONFIRMING", "REVIEW"])
        )
        .exists()
    )


@transaction.atomic
def withdraw_user(user_id, reason="", force=False):
    """회원 탈퇴를 즉시 확정한다. 같은 카카오의 재가입은 새 계정으로 시작한다."""
    user = get_user_model().objects.select_for_update().get(pk=user_id)
    if WithdrawalRecord.objects.filter(user=user).exists():
        raise ValidationError("이미 탈퇴한 계정입니다.")
    if credit_withdrawal_blocked(user):
        raise ValidationError("미사용 크레딧과 진행 중인 결제를 정리한 뒤 탈퇴해 주세요.")
    if not force and withdrawal_blocked(user):
        raise ValidationError(
            "진행 중인 협업이 있어 탈퇴할 수 없습니다. 정산까지 마친 뒤 다시 시도해 주세요."
        )
    identity = KakaoIdentity.objects.select_for_update().filter(user=user).first()
    original_hash = identity.subject_hash if identity else ""
    from compliance.retention import retain_identity, withdraw_privacy

    retain_identity(user)
    withdraw_privacy(user)
    unlink_cleanup(user, withdrawing=True)
    anonymize_for_withdrawal(user)
    from matching.models import CompanyDirectoryEntry

    CompanyDirectoryEntry.objects.filter(linked_business__user=user).update(status="HIDDEN")
    if identity:
        identity.linked = False
        identity.unlinked_at = timezone.now()
        identity.withdrawn_at = timezone.now()
        identity.subject_hash = WITHDRAWN_PREFIX + uuid.uuid4().hex
        identity.save(update_fields=["linked", "unlinked_at", "withdrawn_at", "subject_hash"])
    user.first_name = ""
    user.last_name = ""
    user.email = ""
    user.is_active = False
    user.save(update_fields=["first_name", "last_name", "email", "is_active"])
    WithdrawalRecord.objects.create(
        user=user, subject_hash=original_hash, reason=str(reason or "")[:200]
    )
    log(user, "회원 탈퇴")
    return user
