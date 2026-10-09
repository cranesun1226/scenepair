"""사람이 검증한 가입 계정에 영상 광고주를 같은 ID로 인계한다. 외부 조회 없음."""

import hashlib
import json

from django import forms
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import OperationalError, connection, transaction
from django.utils import timezone

from compliance.advertiser_policy import advertiser_write
from compliance.models import BusinessVerification
from compliance.services import identity_hash, require_business_legal, require_member_legal

from .directory_validation import checked_url
from .logo_integrity import require_business_logo, validate_stored_logo
from .models import (
    BusinessAccount,
    CompanyDirectoryEntry,
    CompanyDirectoryLogo,
    CompanyIdentityHandoffReview,
)


def handoff_fingerprint(entry):
    values = [
        str(entry.pk),
        entry.origin,
        entry.observed_identity_key,
        entry.name,
        entry.status,
        entry.updated_at.isoformat(),
        entry.linked_business_id,
    ]
    return hashlib.sha256(json.dumps(values, ensure_ascii=False).encode()).hexdigest()


def handoff_fields(*, fingerprint=None):
    fields = {
        "handoff_name": forms.CharField(
            label="독립 근거로 확인한 공개 광고주명",
            max_length=120,
            required=False,
            help_text="영상 원문만 복사하지 말고 가입 사업자와 이 광고명의 관계를 확인한 명칭을 입력하세요.",
        ),
        "handoff_evidence": forms.CharField(
            label="광고명과 가입 사업자의 관계를 확인한 독립 근거",
            max_length=2000,
            required=False,
            widget=forms.Textarea(attrs={"rows": 3}),
            help_text="독립 문서 참조와 대표자·위임 담당자에게 확인한 광고명 소속을 기록하세요. 등록번호·신분증·개인정보 원문은 복사하지 않습니다. 이름·도메인 일치와 영상 설명만으로 인계하지 않습니다.",
        ),
        "handoff_confirmed": forms.BooleanField(
            label="사업자·대표 권한, 광고명 소속, 공식 사이트와 등록 로고를 직접 확인했고 기존 제안·대화를 이 계정에 인계합니다",
            required=False,
        ),
    }
    if fingerprint is not None:
        fields["handoff_fingerprint"] = forms.CharField(
            required=False,
            widget=forms.HiddenInput,
            initial=fingerprint,
        )
    return fields


def handoff_intent(entry, business, data, *, pending_approval=False):
    """두 기존 Admin 진입점의 검증. 실제 인계 때 잠근 행으로 다시 검증한다."""
    name = (data.get("handoff_name") or "").strip()
    evidence = (data.get("handoff_evidence") or "").strip()
    if not name or len(name) > 120 or not evidence or len(evidence) > 2000:
        raise ValidationError(
            "영상 광고주 인계에는 확인한 광고주명과 독립적인 기업 관계 근거가 필요합니다."
        )
    if data.get("handoff_confirmed") is not True:
        raise ValidationError(
            "광고명·사업자·사이트·로고 확인과 기존 제안·대화 인계를 명시적으로 확인해 주세요."
        )
    if (
        not business
        or not business.user.is_active
        or (not pending_approval and not business.verified)
    ):
        raise ValidationError("활성 상태의 승인 완료 광고주에게만 인계할 수 있습니다.")
    website = checked_url(business.website)
    if not website or website != business.website:
        raise ValidationError("가입 사업자의 공식 사이트를 먼저 확인해 주세요.")
    require_member_legal(business.user)
    proof = BusinessVerification.objects.filter(business=business).first()
    if not (
        proof
        and proof.verified_at
        and proof.verified_by_id
        and proof.evidence.strip()
        and proof.identity_hash == identity_hash(business, proof)
    ):
        raise ValidationError("사업자·대표자 권한 검증을 완료한 뒤 영상 광고주를 인계해 주세요.")
    logo = require_business_logo(business)
    return {
        "verified_name": name,
        "evidence": evidence,
        "verified_website": website,
        "business_identity_hash": proof.identity_hash,
        "logo_sha256": validate_stored_logo(logo.content),
        "logo_version": logo.version,
        "confirmed": True,
        "fingerprint": data.get("handoff_fingerprint") or handoff_fingerprint(entry),
    }


@transaction.atomic
@advertiser_write()
def promote_youtube_identity(actor, entry, business, data, reason):
    """가입 계정·기업 행은 호출자가 잠근다. 검증·감사·같은 UUID 인계를 묶는다."""
    from .directory_services import require_directory_manager

    require_directory_manager(actor)
    if not actor.has_perm("matching.change_businessaccount"):
        raise PermissionDenied
    BusinessAccount.objects.select_for_update(of=("self",)).get(pk=business.pk)
    CompanyDirectoryEntry.objects.select_for_update().get(pk=entry.pk)
    business.refresh_from_db()
    entry.refresh_from_db()
    if entry.origin != "YOUTUBE" or entry.linked_business_id:
        raise ValidationError("아직 인계되지 않은 영상 광고주 프로필을 선택해 주세요.")
    if not data or data.get("confirmed") is not True:
        raise ValidationError("사람 검증과 같은 기업 ID 인계를 명시적으로 확인해 주세요.")
    if data.get("fingerprint") != handoff_fingerprint(entry):
        raise ValidationError("기업 상태가 바뀌었습니다. 화면을 새로 열어 확인해 주세요.")
    # Legal review can hold its own row while waiting on a business row. NOWAIT
    # avoids reversing that lock order and turns concurrent review into a retry.
    try:
        with transaction.atomic():
            BusinessVerification.objects.select_for_update(nowait=True).get(business=business)
    except OperationalError as exc:
        if getattr(exc.__cause__, "sqlstate", None) != "55P03":
            raise
        raise ValidationError("사업자 검수 중입니다. 검수가 끝난 뒤 다시 확인해 주세요.") from None
    require_business_legal(business)
    checked = handoff_intent(
        entry,
        business,
        {
            "handoff_name": data.get("verified_name"),
            "handoff_evidence": data.get("evidence"),
            "handoff_confirmed": True,
            "handoff_fingerprint": data.get("fingerprint"),
        },
    )
    if any(
        checked[key] != data.get(key)
        for key in (
            "business_identity_hash",
            "logo_sha256",
            "logo_version",
            "verified_website",
            "verified_name",
        )
    ):
        raise ValidationError("사업자·사이트·로고 검수 내용이 바뀌었습니다. 다시 확인해 주세요.")
    if hasattr(entry, "official_source_candidate"):
        raise ValidationError("공식 자료 후보가 연결된 기업은 해당 자료 검수를 먼저 완료해 주세요.")
    if CompanyDirectoryLogo.objects.filter(entry=entry).exists():
        raise ValidationError(
            "이미지 검수 이력이 있는 영상 프로필은 운영팀에서 먼저 확인해 주세요."
        )
    if connection.vendor == "postgresql":
        # The review, profile conversion, and logo are one ordered write. Own
        # only these completion modes even when the caller forced IMMEDIATE.
        with connection.cursor() as cursor:
            cursor.execute(
                "SET CONSTRAINTS identity_handoff_completion, identity_handoff_review_completion DEFERRED"
            )
    now = timezone.now()
    review = CompanyIdentityHandoffReview.objects.create(
        company=entry,
        business=business,
        source_identity_key=entry.observed_identity_key,
        verified_name=checked["verified_name"],
        verified_website=checked["verified_website"],
        evidence=checked["evidence"],
        reason=reason,
        actor=actor,
        business_identity_hash=checked["business_identity_hash"],
        logo_sha256=checked["logo_sha256"],
        logo_version=checked["logo_version"],
        created_at=now,
    )
    entry.origin, entry.name, entry.website = (
        "MANUAL",
        review.verified_name,
        review.verified_website,
    )
    entry.logo_required, entry.linked_business, entry.linked_by = True, business, actor
    entry.linked_at, entry.updated_by = now, actor
    entry.full_clean()
    entry.save()
    logo = require_business_logo(business)
    CompanyDirectoryLogo.objects.create(entry=entry, content=logo.content, version=logo.version)
    if connection.vendor == "postgresql":
        # Check this completed handoff now. A later explicit unlink in an outer
        # transaction must not re-evaluate an already completed INSERT event.
        with connection.cursor() as cursor:
            cursor.execute(
                "SET CONSTRAINTS identity_handoff_completion, identity_handoff_review_completion IMMEDIATE"
            )
            cursor.execute(
                "SET CONSTRAINTS identity_handoff_completion, identity_handoff_review_completion DEFERRED"
            )
    return review
