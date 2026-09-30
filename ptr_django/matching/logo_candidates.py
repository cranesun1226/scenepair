"""로고 후보를 명시적인 운영 검수·적용으로만 공개 이미지에 반영한다."""

import uuid

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.utils import timezone

from .directory_services import require_directory_manager
from .logos import normalize_logo
from .models import CompanyDirectoryEntry, CompanyDirectoryLogo, CompanyLogoCandidate, OperationLog


def validate_review(candidate):
    candidate.full_clean()
    if not candidate.content:
        raise ValidationError("미리보기할 후보 이미지 파일을 먼저 등록해 주세요.")
    if candidate.rights_status != CompanyLogoCandidate.Rights.REVIEWED or not candidate.rights_basis.strip():
        raise ValidationError("출처 발견만으로 적용할 수 없습니다. 사용 범위와 권리 검토 근거를 먼저 기록해 주세요.")
    return normalize_logo(SimpleUploadedFile("candidate.webp", bytes(candidate.content)))


@transaction.atomic
def transition_logo_candidates(actor, queryset, action):
    require_directory_manager(actor)
    if not actor.has_perm("matching.change_companylogocandidate"):
        raise PermissionDenied
    if action not in {"approve", "apply", "reject"}:
        raise ValidationError("지원하지 않는 로고 후보 작업입니다.")
    selected = list(queryset.values_list("pk", "entry_id"))
    if action == "apply" and len({entry for _, entry in selected}) != len(selected):
        raise ValidationError("기업마다 적용할 후보 하나만 선택해 주세요.")
    list(CompanyDirectoryEntry.objects.select_for_update().filter(pk__in=[entry for _, entry in selected]).order_by("pk"))
    candidates = list(CompanyLogoCandidate.objects.select_for_update().filter(pk__in=[pk for pk, _ in selected]).order_by("pk"))
    for candidate in candidates:
        if candidate.status == CompanyLogoCandidate.Status.APPLIED:
            raise ValidationError("이미 적용한 후보의 기록은 변경하지 않습니다. 새 후보를 등록해 주세요.")
        if action == "approve":
            if candidate.status != CompanyLogoCandidate.Status.PENDING:
                raise ValidationError("검토 대기 후보를 선택해 주세요.")
            validate_review(candidate)
            candidate.status = CompanyLogoCandidate.Status.APPROVED
            candidate.reviewed_by, candidate.reviewed_at = actor, timezone.now()
        elif action == "apply":
            if candidate.status != CompanyLogoCandidate.Status.APPROVED or not candidate.reviewed_by_id or not candidate.reviewed_at:
                raise ValidationError("운영 검수에서 적용 승인된 후보만 적용할 수 있습니다.")
            content = validate_review(candidate)
            version = uuid.uuid4()
            CompanyDirectoryLogo.objects.update_or_create(entry_id=candidate.entry_id, defaults={"content": content, "version": version})
            candidate.status = CompanyLogoCandidate.Status.APPLIED
            candidate.applied_at, candidate.applied_version = timezone.now(), version
        else:
            candidate.status = CompanyLogoCandidate.Status.REJECTED
            candidate.reviewed_by, candidate.reviewed_at = actor, timezone.now()
        candidate.save()
        OperationLog.objects.create(actor=actor, directory_entry_id=candidate.entry_id, action={"approve": "로고 후보 적용 승인", "apply": "검수 로고 적용", "reject": "로고 후보 제외"}[action], reason=str(candidate.pk))
    return len(candidates)
