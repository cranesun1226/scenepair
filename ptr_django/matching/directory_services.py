"""미가입 기업의 공개·계정 연결을 잠금과 감사 기록으로 처리한다."""

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from .models import (
    BusinessAccount,
    BusinessLogo,
    CompanyDirectoryEntry,
    CompanyDirectoryLogo,
    OperationLog,
)


@transaction.atomic
def ensure_business_advertiser(business):
    """승인 계정의 공개 프로필. 조사 기업의 계정 소유권은 자동 추정하지 않는다."""
    entry = CompanyDirectoryEntry.objects.filter(linked_business=business).first()
    if entry:
        return entry
    # 기존 항목 조회는 GET에서도 사용한다. 최초 생성만 계정별로 직렬화한다.
    business = BusinessAccount.objects.select_for_update().get(pk=business.pk)
    entry = CompanyDirectoryEntry.objects.filter(linked_business=business).first()
    if entry:
        return entry
    if not business.verified or not business.user.is_active:
        raise ValidationError("승인된 광고주 계정이 필요합니다.")
    entry = CompanyDirectoryEntry(
        name=business.name,
        website=business.website,
        linked_business=business,
        status="PUBLISHED",
        published_at=business.directory_registered_at or timezone.now(),
        linked_at=timezone.now(),
    )
    entry.full_clean()
    entry.save()
    logo = BusinessLogo.objects.filter(business=business).first()
    if logo:
        CompanyDirectoryLogo.objects.create(entry=entry, content=logo.content, version=logo.version)
    return entry


def require_directory_manager(actor):
    if (
        not actor.is_active
        or not actor.is_staff
        or not actor.has_perm("matching.change_companydirectoryentry")
    ):
        raise PermissionDenied


def validate_publication(entry):
    entry.full_clean()
    if not entry.website:
        raise ValidationError(f"{entry}: 공식 사이트를 등록해 주세요.")
    if entry.linked_business_id:
        if not entry.linked_business.user.is_active:
            raise ValidationError("탈퇴한 광고주는 공개할 수 없습니다.")
        return
    from advertiser_research.reviewed_batches import validate_batch_publication

    validate_batch_publication(entry)
    evidence = list(entry.evidence.all())
    if not evidence:
        raise ValidationError(f"{entry}: 광고 근거를 최소 한 개 등록해 주세요.")
    for item in evidence:
        item.full_clean()


@transaction.atomic
def transition_entries(actor, queryset, action, reason="", business_id=None):
    require_directory_manager(actor)
    if action not in {"publish", "hide", "link", "unlink"}:
        raise ValidationError("지원하지 않는 작업입니다.")
    reason = reason.strip()
    if action != "publish" and not reason:
        raise ValidationError("작업 사유를 입력해 주세요.")
    if len(reason) > 1000:
        raise ValidationError("작업 사유는 1000자 이내로 입력해 주세요.")
    business = None
    if action == "link":
        business = (
            # 탈퇴는 회원 → 광고주 순서로 잠근다. JOIN된 회원 행까지 잠그지 않는다.
            BusinessAccount.objects.select_for_update(of=("self",))
            .filter(
                pk=business_id,
                status="REVIEW_APPROVED",
                user__is_active=True,
                directory_registered_at__isnull=False,
            )
            .first()
        )
        if not business:
            raise ValidationError("활성 상태의 승인 완료 광고주를 선택해 주세요.")
    if action == "publish":
        # 묶음 저장·원문 갱신과 같은 순서로 잠근다. 공개 검사 도중 원문이
        # 변경되는 경쟁을 막으며 entry → candidate 역순 잠금을 피한다.
        from advertiser_research.models import BrandSuggestion, ReviewedBatchItem

        from .models import AdvertisingCandidate

        reviews = ReviewedBatchItem.objects.filter(entry_id__in=queryset.order_by().values("pk"))
        list(AdvertisingCandidate.objects.filter(pk__in=reviews.values("suggestion__candidate_id"))
             .select_for_update().order_by("video_id"))
        list(BrandSuggestion.objects.filter(pk__in=reviews.values("suggestion_id"))
             .select_for_update().order_by("pk"))
    # Admin 목록에는 집계와 nullable JOIN이 있어 그 쿼리 자체는 잠글 수 없다.
    entries = list(
        CompanyDirectoryEntry.objects.filter(pk__in=queryset.order_by().values("pk"))
        .select_for_update()
        .order_by("pk")
    )
    if action in {"link", "unlink"} and len(entries) != 1:
        raise ValidationError("계정 연결은 기업 한 곳씩 처리해 주세요.")
    if action == "link":
        if (
            CompanyDirectoryEntry.objects.filter(linked_business=business)
            .exclude(pk=entries[0].pk)
            .exists()
        ):
            raise ValidationError("이미 다른 기업에 연결된 가입 광고주입니다.")
        validate_link(entries[0], business)
        if entries[0].linked_business_id and entries[0].linked_business_id != business.pk:
            raise ValidationError("기존 연결을 해제한 뒤 다른 계정을 연결해 주세요.")
    # 선택한 모든 기업을 먼저 검증한다. 한 곳이 무효해도 부분 공개하지 않는다.
    if action == "publish":
        for entry in entries:
            validate_publication(entry)
    changed = 0
    labels = {
        "publish": "미가입 기업 공개",
        "hide": "미가입 기업 비공개",
        "link": "미가입 기업 계정 연결",
        "unlink": "미가입 기업 계정 연결 해제",
    }
    for entry in entries:
        previous_business = entry.linked_business
        if action == "publish":
            if entry.status == "PUBLISHED":
                continue
            entry.status = "PUBLISHED"
            entry.published_at = timezone.now()
        elif action == "hide":
            if entry.status == "HIDDEN":
                continue
            entry.status = "HIDDEN"
        elif action == "link":
            if entry.linked_business_id == business.pk:
                continue
            entry.linked_business = business
            entry.linked_by = actor
            entry.linked_at = timezone.now()
            # 가입 전 공개한 기업과 제안·광고 이력을 같은 ID로 유지한다.
        else:
            if not entry.linked_business_id:
                continue
            entry.linked_business = None
            entry.linked_by = None
            entry.linked_at = None
            entry.status = "HIDDEN"
        entry.updated_by = actor
        entry.save()
        if action == "link":
            from .advertiser_services import deliver_to_member

            for offer in (
                entry.offers.select_for_update().filter(closed_at=None).exclude(status="DRAFT")
            ):
                deliver_to_member(offer)
        OperationLog.objects.create(
            actor=actor,
            action=labels[action],
            directory_entry=entry,
            reason=reason,
            business=business or previous_business,
        )
        changed += 1
    return changed


def validate_link(entry, business):
    from urllib.parse import urlsplit

    if not business or not entry.website or not business.website:
        raise ValidationError("기업과 계정의 공식 사이트를 먼저 확인해 주세요.")

    def host(url):
        return (urlsplit(url).hostname or "").lower().removeprefix("www.")

    if host(entry.website) != host(business.website):
        raise ValidationError("공식 사이트가 다른 기업에는 계정을 연결할 수 없습니다.")
    if entry.linked_business_id and entry.linked_business_id != business.pk:
        raise ValidationError("이미 다른 계정에 연결된 기업입니다.")
