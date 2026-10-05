"""미가입·무로고 공식 사실 소개 기업의 명시적 삭제. 감사 이력은 보존한다."""

import hashlib
import json

from django.core import signing
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.utils.crypto import constant_time_compare

from accounts.admin_security import digest, recent_auth
from accounts.models import AdminCredential
from automation.models import OfficialSourceCandidate
from automation.official_sources import fingerprint as source_fingerprint
from automation.official_sources import lock_pipeline, text_only, validate_payload
from compliance.advertiser_policy import advertiser_write, api_derived_entry

from .directory_services import require_directory_manager
from .logo_application import require_application_session
from .models import (
    CompanyAdvertisingEvidence,
    CompanyDirectoryDeletion,
    CompanyDirectoryEntry,
    OperationLog,
)

SALT = "porturun.directory-removal.v1"
MAX_TARGETS = 100


def require_removal_manager(actor):
    require_directory_manager(actor)
    # 기존 운영 그룹의 add/change 권한만으로 파괴적 작업을 추가하지 않는다.
    if not actor.has_perm("matching.delete_companydirectoryentry"):
        raise PermissionDenied("기업 삭제 권한이 필요합니다.")


def serialized(instance):
    values = {
        field.attname: getattr(instance, field.attname) for field in instance._meta.concrete_fields
    }
    return json.loads(json.dumps(values, cls=DjangoJSONEncoder))


def fingerprint(snapshot):
    return hashlib.sha256(
        json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def entry_snapshot(entry, *, lock=False):
    if entry.linked_business_id or entry.linked_at or entry.linked_by_id:
        raise ValidationError(f"{entry.name}: 가입 광고주 연결·이력이 있어 삭제할 수 없습니다.")
    # 기존 TEXT_ONLY 예외는 이미지 없이도 completed=True다. 표식을 낮추지 않는다.
    if (entry.logo_required and entry.logo_registration_completed) or api_derived_entry(entry):
        raise ValidationError(
            f"{entry.name}: 로고 완료 또는 API 파생 출처가 있어 삭제할 수 없습니다."
        )
    allowed = {CompanyAdvertisingEvidence, OperationLog, OfficialSourceCandidate}
    for relation in entry._meta.related_objects:
        if (
            relation.related_model not in allowed
            and relation.related_model.objects.filter(**{relation.field.name: entry}).exists()
        ):
            raise ValidationError(
                f"{entry.name}: {relation.related_model._meta.verbose_name} 관계가 있어 삭제할 수 없습니다."
            )
    candidates = OfficialSourceCandidate.objects.filter(company=entry)
    evidence = CompanyAdvertisingEvidence.objects.filter(entry=entry).order_by("pk")
    logs = OperationLog.objects.filter(directory_entry=entry).order_by("pk")
    if lock:
        candidates, evidence, logs = (qs.select_for_update() for qs in (candidates, evidence, logs))
    candidates, evidence, logs = list(candidates), list(evidence), list(logs)
    if (
        len(candidates) != 1
        or not text_only(candidates[0].payload)
        or candidates[0].payload.get("campaign", {}).get("kind") != "BUSINESS_PROFILE"
    ):
        raise ValidationError(
            f"{entry.name}: 독립 공식 자료의 로고 없는 사실 소개 기업만 삭제할 수 있습니다."
        )
    candidate = candidates[0]
    validate_payload(candidate.payload)
    review = candidate.approved_review
    if (
        not review
        or review.candidate_id != candidate.pk
        or review.digest != candidate.digest
        or source_fingerprint(candidate.payload, candidate.logo) != candidate.digest
        or source_fingerprint(review.payload, review.logo) != candidate.digest
    ):
        raise ValidationError(f"{entry.name}: 독립 공식 자료의 현재 승인 증빙이 일치하지 않습니다.")
    if (
        candidate.logo is not None
        or candidate.deleted_company_id
        or candidate.status != "REGISTERED"
    ):
        raise ValidationError(
            f"{entry.name}: 후보 이미지 또는 변경된 검수 상태를 먼저 확인해 주세요."
        )
    if any(log.offer_id or log.business_id or log.deleted_directory_id for log in logs):
        raise ValidationError(f"{entry.name}: 거래·가입 감사 관계가 있어 삭제할 수 없습니다.")
    # 검수 원문과 승인 기록은 해당 후보에 그대로 남는다.
    return {
        "company": serialized(entry),
        "evidence": [serialized(item) for item in evidence],
        "operation_logs": [serialized(item) for item in logs],
        "candidate": {
            "id": str(candidate.pk),
            "revision": candidate.revision,
            "digest": candidate.digest,
            "updated_at": candidate.updated_at.isoformat(),
            "approved_review_id": str(candidate.approved_review_id)
            if candidate.approved_review_id
            else None,
            "review_ids": [
                str(pk) for pk in candidate.reviews.order_by("pk").values_list("pk", flat=True)
            ],
        },
    }


def removal_snapshot(ids, *, lock=False):
    ids = [str(pk) for pk in ids]
    if not ids or len(ids) > MAX_TARGETS or len(set(ids)) != len(ids):
        raise ValidationError("삭제할 기업을 중복 없이 1~100개 명시적으로 선택해 주세요.")
    entries = CompanyDirectoryEntry.objects.filter(pk__in=ids).order_by("pk")
    if lock:
        entries = entries.select_for_update()
    entries = list(entries)
    if len(entries) != len(ids):
        raise ValidationError("대상 기업이 변경되었거나 이미 삭제되었습니다. 다시 확인해 주세요.")
    return [entry_snapshot(entry, lock=lock) for entry in entries]


def sign_removal(request, snapshot):
    require_removal_manager(request.user)
    require_application_session(request)
    if not recent_auth(request):
        raise PermissionDenied("기업 삭제에는 최근 본인 확인이 필요합니다.")
    return signing.dumps(
        {
            "actor": request.user.pk,
            "session": digest("directory-removal", request.session.session_key),
            "version": request.session["admin_auth"]["version"],
            "ids": [row["company"]["id"] for row in snapshot],
            "digest": fingerprint(snapshot),
        },
        salt=SALT,
        compress=True,
    )


def read_removal(request, token):
    require_application_session(request)
    try:
        data = signing.loads(token, salt=SALT, max_age=300)
        if (
            data["actor"] != request.user.pk
            or data["version"] != request.session["admin_auth"]["version"]
            or not constant_time_compare(
                data["session"], digest("directory-removal", request.session.session_key)
            )
        ):
            raise PermissionDenied
    except (signing.BadSignature, KeyError, TypeError) as exc:
        raise PermissionDenied(
            "삭제 확인이 유효하지 않습니다. 목록에서 다시 확인해 주세요."
        ) from exc
    return data


@transaction.atomic
@advertiser_write()
def remove_confirmed(request, token, reason):
    data = read_removal(request, token)
    reason = reason.strip()
    if not reason or len(reason) > 1000:
        raise ValidationError("삭제 사유를 1000자 이내로 입력해 주세요.")
    # auth_user까지 잠그면 기업을 먼저 잠근 감사 INSERT의 actor FK와 교착한다.
    credential = (
        AdminCredential.objects.select_for_update(of=("self",))
        .select_related("user")
        .filter(user=request.user)
        .first()
    )
    if credential is None:
        raise PermissionDenied

    def guard():
        actor = credential.user
        actor.refresh_from_db(fields=["is_active", "is_staff", "is_superuser"])
        for key in ("_perm_cache", "_user_perm_cache", "_group_perm_cache"):
            actor.__dict__.pop(key, None)
        require_application_session(request, credential)
        require_removal_manager(actor)
        read_removal(request, token)
        if not recent_auth(request):
            raise PermissionDenied("본인 확인이 만료되었습니다. 다시 확인해 주세요.")
        return actor

    actor = guard()
    lock_pipeline()
    snapshot = removal_snapshot(data["ids"], lock=True)
    if fingerprint(snapshot) != data["digest"]:
        raise ValidationError(
            "확인한 기업·검수·관계가 변경되었습니다. 삭제 대상을 다시 확인해 주세요."
        )
    guard()
    archives = []
    for row in snapshot:
        archive = CompanyDirectoryDeletion.objects.create(
            original_company_id=row["company"]["id"],
            name=row["company"]["name"],
            snapshot=row,
            digest=fingerprint(row),
            actor=actor,
            reason=reason,
        )
        candidate = OfficialSourceCandidate.objects.get(pk=row["candidate"]["id"])
        candidate.company = None
        candidate.deleted_company = archive
        candidate.status = "ARCHIVED"
        candidate.save(update_fields=["company", "deleted_company", "status"])
        for log_row in row["operation_logs"]:
            log = OperationLog.objects.get(pk=log_row["id"])
            log.directory_entry = None
            log.deleted_directory = archive
            log.save(update_fields=["directory_entry", "deleted_directory"])
        CompanyDirectoryEntry.objects.get(pk=row["company"]["id"]).delete()
        OperationLog.objects.create(
            deleted_directory=archive, actor=actor, action="미가입 무로고 기업 삭제", reason=reason
        )
        archives.append(archive)
    guard()
    return archives
