"""로고 후보를 명시적인 운영 검수·적용으로만 공개 이미지에 반영한다."""

import hashlib
import json
import uuid

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.utils import timezone

from .directory_services import require_directory_manager
from .logos import normalize_logo
from .models import (
    CompanyDirectoryEntry,
    CompanyDirectoryLogo,
    CompanyLogoCandidate,
    CompanyLogoReview,
    OperationLog,
)

REVIEW_FIELDS = (
    "source_url",
    "source_page_url",
    "usage_conditions",
    "rights_status",
    "rights_basis",
)


def application_snapshot(candidates):
    """확인한 후보·승인·실제 이미지와 검수 내용의 불변 지문. 인증정보는 포함하지 않는다."""
    snapshot = []
    for candidate in sorted(candidates, key=lambda item: str(item.pk)):
        review = candidate.reviews.filter(pk=candidate.approved_review).first()
        if candidate.status != CompanyLogoCandidate.Status.APPROVED or review is None:
            raise ValidationError("운영 검수에서 적용 승인된 후보만 적용할 수 있습니다.")
        values = {
            "candidate": {key: getattr(candidate, key) for key in REVIEW_FIELDS},
            "review": {key: getattr(review, key) for key in REVIEW_FIELDS},
            "reviewer": str(candidate.reviewed_by_id),
            "reviewed_at": str(candidate.reviewed_at),
            "review_reviewer": str(review.reviewed_by_id),
            "review_reviewed_at": str(review.reviewed_at),
            "review_content": hashlib.sha256(bytes(review.content)).hexdigest(),
        }
        snapshot.append(
            {
                "candidate": str(candidate.pk),
                "entry": str(candidate.entry_id),
                "review": str(review.pk),
                "image_sha256": hashlib.sha256(bytes(candidate.content or b"")).hexdigest(),
                "review_sha256": review.content_sha256,
                "evidence_sha256": hashlib.sha256(
                    json.dumps(values, sort_keys=True).encode()
                ).hexdigest(),
            }
        )
    if not snapshot:
        raise ValidationError("적용할 후보를 선택해 주세요.")
    return snapshot


def validate_review(candidate):
    candidate.full_clean()
    if not candidate.content:
        raise ValidationError("미리보기할 후보 이미지 파일을 먼저 등록해 주세요.")
    if (
        candidate.rights_status != CompanyLogoCandidate.Rights.REVIEWED
        or not candidate.rights_basis.strip()
    ):
        raise ValidationError(
            "출처 발견만으로 적용할 수 없습니다. 사용 범위와 권리 검토 근거를 먼저 기록해 주세요."
        )
    return normalize_logo(
        SimpleUploadedFile("candidate.webp", bytes(candidate.content), content_type="image/webp")
    )


@transaction.atomic
def transition_logo_candidates(
    actor, queryset, action, *, expected_snapshot=None, session_guard=None
):
    require_directory_manager(actor)
    if not actor.has_perm("matching.change_companylogocandidate"):
        raise PermissionDenied
    if action not in {"approve", "apply", "reject"}:
        raise ValidationError("지원하지 않는 로고 후보 작업입니다.")
    selected = list(queryset.values_list("pk", "entry_id"))
    if action == "apply" and len({entry for _, entry in selected}) != len(selected):
        raise ValidationError("기업마다 적용할 후보 하나만 선택해 주세요.")
    list(
        CompanyDirectoryEntry.objects.select_for_update()
        .filter(pk__in=[entry for _, entry in selected])
        .order_by("pk")
    )
    candidates = list(
        CompanyLogoCandidate.objects.select_for_update()
        .filter(pk__in=[pk for pk, _ in selected])
        .order_by("pk")
    )
    if expected_snapshot is not None and (
        action != "apply" or application_snapshot(candidates) != expected_snapshot
    ):
        raise ValidationError("확인한 로고 후보가 변경되었습니다. 목록에서 다시 확인해 주세요.")
    for candidate in candidates:
        if candidate.status == CompanyLogoCandidate.Status.APPLIED:
            raise ValidationError(
                "이미 적용한 후보의 기록은 변경하지 않습니다. 새 후보를 등록해 주세요."
            )
        if action == "approve":
            if candidate.status != CompanyLogoCandidate.Status.PENDING:
                raise ValidationError("검토 대기 후보를 선택해 주세요.")
            content = validate_review(candidate)
            candidate.status = CompanyLogoCandidate.Status.APPROVED
            candidate.reviewed_by, candidate.reviewed_at = actor, timezone.now()
            review = CompanyLogoReview.objects.create(
                candidate=candidate,
                content=content,
                content_sha256=hashlib.sha256(content).hexdigest(),
                reviewed_by=actor,
                reviewed_at=candidate.reviewed_at,
                **{key: getattr(candidate, key) for key in REVIEW_FIELDS},
            )
            candidate.approved_review = review.pk
        elif action == "apply":
            if (
                candidate.status != CompanyLogoCandidate.Status.APPROVED
                or not candidate.reviewed_by_id
                or not candidate.reviewed_at
            ):
                raise ValidationError("운영 검수에서 적용 승인된 후보만 적용할 수 있습니다.")
            content = validate_review(candidate)
            review = candidate.reviews.filter(pk=candidate.approved_review).first()
            matches_review = (
                review is not None
                and bytes(review.content) == content
                and review.content_sha256 == hashlib.sha256(content).hexdigest()
                and all(getattr(review, key) == getattr(candidate, key) for key in REVIEW_FIELDS)
                and (review.reviewed_by_id, review.reviewed_at)
                == (candidate.reviewed_by_id, candidate.reviewed_at)
            )
            if not matches_review:
                raise ValidationError(
                    "현재 후보가 승인 당시 검수 기록과 다릅니다. 다시 검수해 주세요."
                )
            version = uuid.uuid4()
            if session_guard is not None:
                # 현재 로고 행의 대기도 먼저 끝낸 뒤 실제 교체 바로 앞에서 MFA 세션을 확인한다.
                CompanyDirectoryLogo.objects.select_for_update().filter(
                    entry_id=candidate.entry_id
                ).first()
                session_guard()
            CompanyDirectoryLogo.objects.update_or_create(
                entry_id=candidate.entry_id, defaults={"content": content, "version": version}
            )
            if session_guard is not None:
                # 행이 없던 경우 생성/충돌 대기도 확인한다. 세션이 만료하면 임시 쓰기까지 함께 롤백한다.
                session_guard()
            candidate.status = CompanyLogoCandidate.Status.APPLIED
            candidate.applied_at, candidate.applied_version = timezone.now(), version
        else:
            candidate.status = CompanyLogoCandidate.Status.REJECTED
            candidate.reviewed_by, candidate.reviewed_at = actor, timezone.now()
            candidate.approved_review = None
        candidate.save()
        OperationLog.objects.create(
            actor=actor,
            directory_entry_id=candidate.entry_id,
            action={
                "approve": "로고 후보 적용 승인",
                "apply": "검수 로고 적용",
                "reject": "로고 후보 제외",
            }[action],
            reason=f"후보 {candidate.pk} · 검수 {candidate.approved_review or '—'}",
        )
    return len(candidates)
