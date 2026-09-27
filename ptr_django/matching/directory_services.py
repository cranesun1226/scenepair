"""미가입 기업의 공개·계정 연결을 잠금과 감사 기록으로 처리한다."""

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from .models import BusinessAccount, CompanyDirectoryEntry, OperationLog


def require_directory_manager(actor):
    if (
        not actor.is_active
        or not actor.is_staff
        or not actor.has_perm("matching.change_companydirectoryentry")
    ):
        raise PermissionDenied


def validate_publication(entry):
    entry.full_clean()
    if not entry.website or entry.linked_business_id:
        raise ValidationError(
            f"{entry}: 공식 사이트를 등록하고 가입 계정 연결 여부를 확인해 주세요."
        )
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
    # Admin 목록에는 집계와 nullable JOIN이 있어 그 쿼리 자체는 잠글 수 없다.
    entries = list(
        CompanyDirectoryEntry.objects.filter(pk__in=queryset.order_by().values("pk"))
        .select_for_update()
        .order_by("pk")
    )
    if action in {"link", "unlink"} and len(entries) != 1:
        raise ValidationError("계정 연결은 기업 한 곳씩 처리해 주세요.")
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
        if (
            CompanyDirectoryEntry.objects.filter(linked_business=business)
            .exclude(pk=entries[0].pk)
            .exists()
        ):
            raise ValidationError("이미 다른 기업에 연결된 가입 광고주입니다.")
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
            entry.status = "HIDDEN"
        else:
            if not entry.linked_business_id:
                continue
            entry.linked_business = None
            entry.linked_by = None
            entry.linked_at = None
            entry.status = "HIDDEN"
        entry.updated_by = actor
        entry.save()
        OperationLog.objects.create(
            actor=actor,
            action=labels[action],
            directory_entry=entry,
            reason=reason,
            business=business or previous_business,
        )
        changed += 1
    return changed
