"""광고주 계정 분리. 겸업 User를 역할별로 나누고 login_email을 정규화한다.

마이그레이션과 테스트가 공유하므로 인자로 받은 앱 레지스트리의
히스토리 모델로만 접근한다. 모든 단계는 정방향 전용이다.
"""

import uuid

from django.contrib.auth.hashers import make_password
from django.db import transaction
from django.db.models import Q
from django.utils import timezone


def prepare_login_emails(apps):
    """소문자 정규화 + 중복 해소. 정규화 기준 같은 값은 최저 id만 유지하고
    나머지는 비운다. 제약이 이미 있어도 충돌나지 않게 중복을 먼저 비운다."""
    from collections import defaultdict

    BusinessAccount = apps.get_model("matching", "BusinessAccount")
    notes = []
    groups = defaultdict(list)
    for row in (
        BusinessAccount.objects.exclude(login_email="")
        .order_by("id")
        .values("pk", "login_email")
        .iterator()
    ):
        groups[row["login_email"].strip().lower()].append(row["pk"])
    kept = 0
    for normalized, pks in groups.items():
        if not normalized:
            BusinessAccount.objects.filter(pk__in=pks).update(login_email="")
            notes.append(f"blank login_email emptied: business={pks}")
            continue
        for pk in pks[1:]:
            notes.append(f"duplicate login_email emptied: business={pk} kept={pks[0]}")
            BusinessAccount.objects.filter(pk=pk).update(login_email="")
        BusinessAccount.objects.filter(pk=pks[0]).update(login_email=normalized)
        kept += 1
    empty = BusinessAccount.objects.filter(login_email="").count()
    notes.append(f"login_email prepared: unique={kept} empty={empty}")
    return notes


def split_one(apps, user_id, notes):
    """겸업 User 1명의 광고주 귀속 기록을 새 광고주 User로 옮긴다."""
    User = apps.get_model("auth", "User")
    BusinessAccount = apps.get_model("matching", "BusinessAccount")
    ContactPreference = apps.get_model("matching", "ContactPreference")
    Notification = apps.get_model("matching", "Notification")
    QuickPhrase = apps.get_model("matching", "QuickPhrase")
    Message = apps.get_model("matching", "Message")
    try:
        CampaignMessage = apps.get_model("matching", "CampaignMessage")
        CampaignReadCursor = apps.get_model("matching", "CampaignReadCursor")
    except LookupError:
        CampaignMessage = CampaignReadCursor = None
    RoomFile = apps.get_model("matching", "RoomFile")
    SchedulePlan = apps.get_model("matching", "SchedulePlan")
    Settlement = apps.get_model("matching", "Settlement")
    Report = apps.get_model("matching", "Report")
    Block = apps.get_model("matching", "Block")
    OperationLog = apps.get_model("matching", "OperationLog")

    old = User.objects.get(pk=user_id)
    business = BusinessAccount.objects.get(user=old)
    new = User.objects.create(
        username="biz_" + uuid.uuid4().hex,
        first_name=business.representative or old.first_name or "",
        is_active=True,
    )
    # 빈 문자열은 usable 판정이므로 최초 설정 유도를 위해 명시한다.
    # 히스토리 모델에는 메서드가 없어 해시 값을 직접 넣는다.
    new.password = make_password(None)
    new.save(update_fields=["password"])
    business.user = new
    business.save(update_fields=["user"])
    # 기존 login_email은 카카오 수집 시점에 검증된 값이므로 신뢰한다.
    ContactPreference.objects.create(
        user=new,
        email=business.login_email,
        email_verified=bool(business.login_email),
    )
    Notification.objects.filter(user=old, surface="business").update(user=new)
    QuickPhrase.objects.filter(user=old, surface="business").update(user=new)
    Message.objects.filter(author=old, side="business").update(author=new)
    if CampaignMessage is not None:
        CampaignMessage.objects.filter(author=old, campaign__business=business).update(author=new)
        CampaignReadCursor.objects.filter(user=old, campaign__business=business).update(user=new)
    legacy = CampaignMessage is not None
    offer_business = "offer__campaign__business" if legacy else "offer__advertiser__linked_business"
    for model, field in [
        (RoomFile, "uploader"),
        (SchedulePlan, "proposed_by"),
        (Settlement, "confirmed_by"),
    ]:
        # 본인 채널이 걸린 기록은 인플루언서 목소리로 보고 남긴다.
        model.objects.filter(**{field: old, offer_business: business}).exclude(
            offer__channel__user=old
        ).update(**{field: new})
    context = (
        Q(campaign__business=business) | Q(offer__campaign__business=business)
        if legacy
        else Q(advertiser__linked_business=business)
        | Q(offer__advertiser__linked_business=business)
    )
    Report.objects.filter(reporter=old).filter(context).update(reporter=new)
    Report.objects.filter(reported_user=old).filter(context).update(reported_user=new)
    for block in Block.objects.filter(user=old):
        Block.objects.create(user=new, blocked_user=block.blocked_user)
    OperationLog.objects.create(business=business, actor=None, action="광고주 계정 분리")
    notes.append(f"split user={old.pk} business={business.pk} new_user={new.pk}")
    return new.pk


def split_dual_users(apps):
    """활성 겸업자를 분할하고 광고주 전용 카카오 연결을 해제한다."""
    User = apps.get_model("auth", "User")
    KakaoIdentity = apps.get_model("accounts", "KakaoIdentity")
    notes = []
    duals = list(
        User.objects.filter(
            is_active=True,
            is_staff=False,
            is_superuser=False,
            creatorprofile__isnull=False,
            businessaccount__isnull=False,
        ).values_list("pk", flat=True)
    )
    for user_id in duals:
        with transaction.atomic():
            split_one(apps, user_id, notes)
    skipped = list(
        User.objects.filter(
            creatorprofile__isnull=False, businessaccount__isnull=False
        ).values_list("pk", flat=True)
    )
    if skipped:
        notes.append(f"skipped mixed users (staff or inactive): {skipped}")
    unlinked = KakaoIdentity.objects.filter(
        linked=True,
        user__is_active=True,
        user__businessaccount__isnull=False,
        user__creatorprofile__isnull=True,
    ).update(linked=False, unlinked_at=timezone.now())
    notes.append(f"split complete: duals={len(duals)} unlinked_business_kakao={unlinked}")
    return notes
