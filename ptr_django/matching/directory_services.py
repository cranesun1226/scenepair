"""미가입 기업의 공개·계정 연결을 잠금과 감사 기록으로 처리한다."""

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from compliance.advertiser_policy import advertiser_write

from .models import (
    BusinessAccount,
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
    from .logo_integrity import require_business_logo

    logo = require_business_logo(business)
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
    from automation.official_sources import validate_official_publication

    validate_official_publication(entry)
    if entry.origin == CompanyDirectoryEntry.Origin.YOUTUBE:
        validate_youtube_publication(entry)
        return
    if entry.logo_required:
        from .logo_integrity import LOGO_REQUIRED, validate_stored_logo

        logo = CompanyDirectoryLogo.objects.filter(entry=entry).first()
        if not logo:
            raise ValidationError(LOGO_REQUIRED)
        validate_stored_logo(logo.content)
    if not entry.website:
        raise ValidationError(f"{entry}: 공식 사이트를 등록해 주세요.")
    if entry.linked_business_id:
        if not entry.linked_business.user.is_active:
            raise ValidationError("탈퇴한 광고주는 공개할 수 없습니다.")
        return
    evidence = list(entry.evidence.all())
    if not evidence:
        raise ValidationError(f"{entry}: 광고 근거를 최소 한 개 등록해 주세요.")
    for item in evidence:
        item.full_clean()


@transaction.atomic
@advertiser_write()
def transition_entries(actor, queryset, action, reason="", business_id=None, *, handoff=None):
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
        if entries[0].origin != CompanyDirectoryEntry.Origin.YOUTUBE:
            validate_link(entries[0], business)
        if entries[0].linked_business_id and entries[0].linked_business_id != business.pk:
            raise ValidationError("기존 연결을 해제한 뒤 다른 계정을 연결해 주세요.")
    # 선택한 모든 기업을 먼저 검증한다. 한 곳이 무효해도 부분 공개하지 않는다.
    if action == "publish":
        for entry in entries:
            if entry.status != "PUBLISHED":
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
            if entry.origin == CompanyDirectoryEntry.Origin.YOUTUBE:
                from .identity_handoff import promote_youtube_identity

                review = promote_youtube_identity(actor, entry, business, handoff, reason)
                OperationLog.objects.create(
                    actor=actor,
                    directory_entry=entry,
                    business=business,
                    action="영상 광고주 사람 검증·가입 인계",
                    reason=f"검수 {review.pk} · {reason}",
                )
            else:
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


def validate_youtube_publication(entry):
    """영상에 나온 명칭·홍보 관계 공개. 법인·가입 계정 확인을 대신하지 않는다."""
    from automation.models import AutomaticEvidence
    from automation.youtube_advertiser_contract import VERSION, grounded_text

    now = timezone.now()
    if (
        entry.linked_business_id
        or entry.website
        or entry.logo_required
        or not entry.observed_identity_key
    ):
        raise ValidationError("영상 광고주 프로필의 출처와 기업 확인 상태를 다시 확인해 주세요.")
    for item in AutomaticEvidence.objects.filter(
        evidence__entry=entry,
        active=True,
        policy_version=VERSION,
        expires_at__gt=now,
        brand__expires_at__gt=now,
        candidate__research_snapshot__available=True,
        candidate__research_snapshot__paid_promotion=True,
        candidate__research_snapshot__expires_at__gt=now,
    ).select_related("brand", "candidate__research_snapshot"):
        if (
            item.brand.company_id != entry.pk
            or item.brand.identity_key != entry.observed_identity_key
        ):
            continue
        try:
            grounded_text(
                item.candidate.research_snapshot.payload,
                item.brand.brand,
                item.source_field,
                item.excerpt,
            )
        except (ValueError, TypeError, KeyError):
            continue
        return
    raise ValidationError("현재 유효한 영상 원문과 광고주 홍보 근거가 필요합니다.")


def validate_link(entry, business):
    from urllib.parse import urlsplit

    if entry.origin == CompanyDirectoryEntry.Origin.YOUTUBE:
        raise ValidationError(
            "영상에 나온 이름만으로 가입 계정을 연결할 수 없습니다. 운영팀의 기업 확인이 필요합니다."
        )
    if not business or not entry.website or not business.website:
        raise ValidationError("기업과 계정의 공식 사이트를 먼저 확인해 주세요.")

    def host(url):
        return (urlsplit(url).hostname or "").lower().removeprefix("www.")

    if host(entry.website) != host(business.website):
        raise ValidationError("공식 사이트가 다른 기업에는 계정을 연결할 수 없습니다.")
    if entry.linked_business_id and entry.linked_business_id != business.pk:
        raise ValidationError("이미 다른 계정에 연결된 기업입니다.")
