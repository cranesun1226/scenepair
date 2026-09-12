import copy
import hashlib
import io
import json
import uuid
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Max
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.cache import never_cache
from rest_framework import status
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    parser_classes,
    throttle_classes,
)
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response

from accounts.authentication import AdvertiserSessionAuthentication
from accounts.models import IdempotencyRecord
from accounts.views import api_error, csrf_failure, no_store
from creative_agent.models import (
    CreativeApproval,
    CreativeAsset,
    CreativeDraft,
    CreativeProject,
    CreativeRegistration,
    CreativeRevision,
    CreativeRun,
)
from creative_agent.serializers import (
    ApproveSerializer,
    CreativeDraftEditSerializer,
    CreativeProjectCreateSerializer,
    CreativeProjectUpdateSerializer,
    CreativeRunCreateSerializer,
    PublishActionSerializer,
    RegenerateSerializer,
    RegistrationCreateSerializer,
    RegistrationRetrySerializer,
    RevokeSerializer,
)
from creative_agent.services.assets import AssetError, remove_asset, store_upload
from creative_agent.services.common import canonical_json, content_hash
from creative_agent.services.exports import build_export
from creative_agent.services.projects import (
    CreativeServiceError,
    archive_project,
    create_project,
    next_run_or_conflict,
    start_run,
    update_project,
)
from creative_agent.services.storage import read_bytes
from growth.views import active_advertiser
from meta_ads.models import MetaAdAccount, MetaConnection, MetaPageAsset
from meta_ads.services.assets import missing_publish_permissions
from meta_ads.services.publishing import PublishingError, queue_registration

ERRORS = {
    "AI_NOT_ENABLED": ("AI 광고 초안 기능을 준비하고 있어요.", 404),
    "AI_CONFIGURATION_ERROR": ("AI 생성 기능 설정을 확인하고 있어요.", 503),
    "PRODUCT_NOT_FOUND": ("연결할 제품을 찾을 수 없어요.", 404),
    "PROJECT_NOT_ACTIVE": ("보관되거나 삭제 중인 프로젝트예요.", 409),
    "ACTIVE_RUN_EXISTS": ("이미 진행 중인 생성 작업이 있어요.", 409),
    "REVISION_CONFLICT": ("다른 곳에서 변경되었어요. 새 내용을 불러와주세요.", 412),
    "APPROVAL_STALE": ("현재 초안을 다시 확인한 뒤 승인해주세요.", 409),
    "ASSET_RIGHTS_REQUIRED": ("사용할 자료의 권리를 확인해주세요.", 409),
    "REGISTRATION_RUNNING": ("Meta 등록 상태를 확인한 뒤 수정해주세요.", 409),
    "DESTINATION_REQUIRED": ("실제 광고 목적지 주소가 필요합니다.", 409),
    "PRODUCT_REQUIRED": ("Meta 등록 전에 제품을 연결해주세요.", 409),
    "META_PUBLISH_NOT_CONFIGURED": ("Meta 자동 등록 설정을 확인하고 있어요.", 409),
    "META_WRITE_PERMISSION_REQUIRED": ("Meta 광고 등록 권한을 다시 연결해주세요.", 409),
    "META_ASSET_UNAVAILABLE": ("사용할 수 있는 광고 계정과 Facebook Page를 확인해주세요.", 409),
    "ASSET_IN_USE": ("현재 초안에서 사용하는 자료는 삭제할 수 없어요.", 409),
    "ASSET_QUOTA_EXCEEDED": ("프로젝트의 이미지 개수 또는 전체 용량을 초과했어요.", 413),
    "ASSET_INVALID": ("이미지 파일을 확인해주세요.", 400),
    "FILE_TOO_LARGE": ("이미지는 파일당 10 MiB까지 올릴 수 있어요.", 413),
    "UNSUPPORTED_MEDIA_TYPE": ("JPEG, PNG, WebP 이미지만 사용할 수 있어요.", 415),
    "META_PUBLISH_CONFIG_INVALID": ("Meta 등록 설정의 시각·예산·배치를 확인해주세요.", 409),
    "REGISTRATION_NOT_RETRYABLE": ("현재 등록 상태에서는 다시 전송할 수 없어요.", 409),
    "USE_SEED_WORKFLOW": ("Seed 광고 준비 화면에서 계속 진행해주세요.", 409),
    "PREPARATION_ONLY_APPROVAL": ("Seed 준비 승인은 광고 등록이나 집행에 사용할 수 없어요.", 403),
}


def creative_error(code, details=None):
    message, http_status = ERRORS.get(code, ("AI 광고 초안을 처리하지 못했어요.", 400))
    return no_store(api_error(code, message, http_status, details))


def require_creative():
    return None if settings.AI_CREATIVE_ENABLED else creative_error("AI_NOT_ENABLED")


def project_queryset(advertiser):
    return CreativeProject.objects.filter(advertiser=advertiser).select_related("product")


def seed_workflow_redirect(project):
    try:
        preparation = project.seed_preparation
    except Exception:
        return None
    return creative_error("USE_SEED_WORKFLOW", {"redirect_to": f"/advertiser/seed/{preparation.id}"})


def legacy_write_redirect(project=None):
    if settings.LEGACY_AD_WORKFLOW_WRITES_ENABLED:
        return None
    if project is not None and hasattr(project, "seed_preparation"):
        return None
    return creative_error("USE_SEED_WORKFLOW", {"redirect_to": "/advertiser/seed/new"})


def asset_data(asset):
    if not asset:
        return None
    return {
        "id": str(asset.id),
        "kind": asset.kind,
        "sha256": asset.sha256,
        "mime_type": asset.mime_type,
        "width": asset.width,
        "height": asset.height,
        "status": asset.status,
        "content_url": f"/api/advertiser/creative-projects/{asset.project_id}/assets/{asset.id}/content/",
    }


def revision_data(revision):
    return {
        "id": str(revision.id),
        "number": revision.number,
        "input_version": revision.input_version,
        "payload": revision.payload,
        "status": revision.status,
        "content_hash": revision.content_hash,
        "validation": revision.validation,
        "final_asset": asset_data(revision.final_asset),
        "created_at": revision.created_at,
    }


def draft_data(draft):
    return {
        "id": str(draft.id),
        "slot": draft.slot,
        "concept_type": draft.concept_type,
        "current_revision": revision_data(draft.current_revision) if draft.current_revision else None,
    }


def run_data(run):
    if not run:
        return None
    terminal = run.status in {
        CreativeRun.Status.NEEDS_INPUT,
        CreativeRun.Status.READY,
        CreativeRun.Status.PARTIAL,
        CreativeRun.Status.FAILED,
        CreativeRun.Status.CANCELLED,
    }
    return {
        "id": str(run.id),
        "sequence": run.sequence,
        "kind": run.kind,
        "status": run.status,
        "stage": run.stage,
        "missing_fields": run.missing_fields,
        "warnings": run.warnings,
        "error_code": run.error_code,
        "ready_count": run.revisions.filter(status=CreativeRevision.Status.READY).count(),
        "started_at": run.started_at,
        "completed_at": run.completed_at,
        "created_at": run.created_at,
        "next_poll_after_ms": None if terminal else 3000,
    }


def approval_data(approval):
    if not approval:
        return None
    return {
        "id": str(approval.id),
        "revision_id": str(approval.revision_id),
        "snapshot_hash": approval.snapshot_hash,
        "approved_at": approval.approved_at,
        "expires_at": approval.expires_at,
        "revoked_at": approval.revoked_at,
    }


def registration_data(registration):
    return {
        "id": str(registration.id),
        "approval_id": str(registration.approval_id),
        "channel": registration.channel,
        "destination_mode": registration.destination_mode,
        "destination_url": registration.destination_url,
        "snapshot_hash": registration.snapshot_hash,
        "snapshot": registration.snapshot,
        "status": registration.status,
        "publish_step": registration.publish_step,
        "external_objects": registration.external_objects,
        "error_code": registration.error_code,
        "created_at": registration.created_at,
        "updated_at": registration.updated_at,
    }


@never_cache
@api_view(["POST"])
@authentication_classes([AdvertiserSessionAuthentication])
@parser_classes([MultiPartParser, FormParser])
@throttle_classes([])
def upload_asset(request, project_id):
    advertiser, error = checked_context(request, mutate=True, allow_without_creative=True)
    if error:
        return error
    project = get_object_or_404(project_queryset(advertiser), pk=project_id)
    seed_preparation = getattr(project, "seed_preparation", None)
    if rejected := legacy_write_redirect(project):
        return rejected
    if not seed_preparation and (rejected := require_creative()):
        return rejected
    if seed_preparation:
        if parse_match(request) is None:
            return no_store(api_error("PRECONDITION_REQUIRED", "현재 버전 확인이 필요합니다.", 428))
        if parse_match(request) != seed_preparation.lock_version:
            return creative_error("REVISION_CONFLICT")
    uploaded = request.FILES.get("file")
    if not uploaded:
        return no_store(api_error("INVALID_REQUEST", "이미지 파일이 필요합니다.", 400))
    usage = request.data.get("usage", CreativeAsset.Usage.ANALYSIS_ONLY)
    if usage not in CreativeAsset.Usage.values:
        return no_store(api_error("INVALID_REQUEST", "자료 사용 범위를 확인해주세요.", 400))
    rights_attested = str(request.data.get("rights_attested", "")).lower() in {"1", "true", "yes"}
    rights_notice_version = str(request.data.get("rights_notice_version", ""))[:40]
    digest = hashlib.sha256()
    for chunk in uploaded.chunks():
        digest.update(chunk)
    uploaded.seek(0)

    def save():
        asset, updated_project = store_upload(
            project,
            uploaded,
            usage=usage,
            rights_attested=rights_attested,
            rights_notice_version=rights_notice_version,
        )
        body = {"asset": asset_data(asset), "lock_version": updated_project.lock_version}
        if seed_preparation:
            from seed_preparation.views import preparation_data

            seed_preparation.refresh_from_db()
            body["preparation"] = preparation_data(seed_preparation)
        return 201, body

    try:
        return idempotent_response(
            request,
            "creative_asset_upload",
            {
                "method": request.method,
                "path": request.path.rstrip("/"),
                "project_id": str(project.id),
                "sha256": digest.hexdigest(),
                "usage": usage,
                "rights_attested": rights_attested,
                "rights_notice_version": rights_notice_version,
                "if_match": parse_match(request) if seed_preparation else None,
            },
            save,
        )
    except AssetError as exc:
        return creative_error(exc.code)


@never_cache
@api_view(["DELETE"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def delete_asset(request, project_id, asset_id):
    advertiser, error = checked_context(request, mutate=True, allow_without_creative=True)
    if error:
        return error
    asset = get_object_or_404(
        CreativeAsset,
        pk=asset_id,
        project_id=project_id,
        project__advertiser=advertiser,
        status=CreativeAsset.Status.READY,
    )
    seed_preparation = getattr(asset.project, "seed_preparation", None)
    if rejected := legacy_write_redirect(asset.project):
        return rejected
    if not seed_preparation and (rejected := require_creative()):
        return rejected
    if seed_preparation:
        if parse_match(request) is None:
            return no_store(api_error("PRECONDITION_REQUIRED", "현재 버전 확인이 필요합니다.", 428))
        if parse_match(request) != seed_preparation.lock_version:
            return creative_error("REVISION_CONFLICT")
    try:
        remove_asset(asset)
    except AssetError as exc:
        return creative_error(exc.code)
    if seed_preparation:
        from seed_preparation.views import preparation_data

        seed_preparation.refresh_from_db()
        body = {"preparation": preparation_data(seed_preparation)}
        response = no_store(Response(body))
        response["ETag"] = f'"{body["preparation"]["lock_version"]}"'
        return response
    return no_store(Response(status=204))


@never_cache
@api_view(["GET"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def asset_content(request, project_id, asset_id):
    advertiser, error = checked_context(request, allow_without_creative=True)
    if error:
        return error
    asset = get_object_or_404(
        CreativeAsset,
        pk=asset_id,
        project_id=project_id,
        project__advertiser=advertiser,
        status=CreativeAsset.Status.READY,
    )
    if not getattr(asset.project, "seed_preparation", None) and (rejected := require_creative()):
        return rejected
    if request.query_params.get("variant") == "thumbnail":
        asset = asset.variants.filter(
            kind=CreativeAsset.Kind.THUMBNAIL, status=CreativeAsset.Status.READY
        ).first() or asset
    response = FileResponse(
        io.BytesIO(read_bytes(asset.storage_key)),
        content_type=asset.mime_type,
        filename=f"creative-{asset.id}{'.zip' if asset.mime_type == 'application/zip' else '.png'}",
    )
    return no_store(response)


def project_data(project, *, detailed=False):
    current_run = project.runs.order_by("-sequence").first()
    payload = {
        "id": str(project.id),
        "product_id": str(project.product_id) if project.product_id else None,
        "source_url": project.source_url,
        "title": project.title,
        "input_mode": project.input_mode,
        "manual_input": project.manual_input,
        "destination_config": project.destination_config,
        "input_version": project.input_version,
        "lock_version": project.lock_version,
        "status": project.status,
        "rights_attested_at": project.rights_attested_at,
        "updated_at": project.updated_at,
        "current_run": run_data(current_run),
    }
    if detailed:
        drafts = project.drafts.select_related("current_revision__final_asset").order_by("slot")
        approval = project.approvals.filter(revoked_at__isnull=True).order_by("-approved_at").first()
        registration = project.registrations.order_by("-created_at").first()
        payload.update(
            {
                "drafts": [draft_data(item) for item in drafts],
                "latest_approval": approval_data(approval),
                "registration": registration_data(registration) if registration else None,
            }
        )
    return payload


def parse_key(request):
    try:
        return uuid.UUID(request.headers.get("Idempotency-Key", ""))
    except ValueError:
        return None


def parse_match(request):
    value = request.headers.get("If-Match", "").strip().strip('"')
    try:
        return int(value)
    except ValueError:
        return None


def idempotent_response(request, operation, request_value, callback):
    key = parse_key(request)
    if not key:
        return no_store(api_error("IDEMPOTENCY_KEY_REQUIRED", "요청 키가 필요합니다.", 400))
    request_hash = content_hash(request_value)
    with transaction.atomic():
        record, created = IdempotencyRecord.objects.get_or_create(
            user=request.user,
            operation=operation,
            key=key,
            defaults={
                "request_hash": request_hash,
                "response_status": 0,
                "response_body": {},
                "expires_at": timezone.now() + timedelta(hours=24),
            },
        )
        record = IdempotencyRecord.objects.select_for_update().get(pk=record.pk)
        if not created:
            if record.request_hash != request_hash:
                return no_store(api_error("IDEMPOTENCY_CONFLICT", "같은 요청 키의 내용이 달라요.", 409))
            if record.response_status:
                response = no_store(Response(record.response_body, status=record.response_status))
                if record.response_body.get("preparation", {}).get("lock_version"):
                    response["ETag"] = f'"{record.response_body["preparation"]["lock_version"]}"'
                return response
        response_status, body = callback()
        body = json.loads(canonical_json(body))
        record.response_status = response_status
        record.response_body = body
        record.save(update_fields=["response_status", "response_body"])
    response = no_store(Response(body, status=response_status))
    if isinstance(body, dict) and body.get("preparation", {}).get("lock_version"):
        response["ETag"] = f'"{body["preparation"]["lock_version"]}"'
    return response


def checked_context(request, *, mutate=False, allow_without_creative=False):
    if not allow_without_creative and (rejected := require_creative()):
        return None, rejected
    if mutate and (rejected := csrf_failure(request)):
        return None, rejected
    advertiser, error = active_advertiser(request)
    return advertiser, no_store(error) if error else None


@never_cache
@api_view(["GET", "POST"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def projects(request):
    advertiser, error = checked_context(request, mutate=request.method == "POST")
    if error:
        return error
    if request.method == "GET":
        queryset = project_queryset(advertiser)
        product_id = request.query_params.get("product_id")
        if product_id:
            queryset = queryset.filter(product_id=product_id)
        try:
            page = max(int(request.query_params.get("page", "1")), 1)
        except ValueError:
            return creative_error("INVALID_PAGE")
        count = queryset.count()
        start = (page - 1) * 20
        results = [project_data(item) for item in queryset[start : start + 20]]
        return no_store(
            Response(
                {
                    "count": count,
                    "next": page + 1 if start + 20 < count else None,
                    "previous": page - 1 if page > 1 else None,
                    "results": results,
                }
            )
        )
    if rejected := legacy_write_redirect():
        return rejected
    serializer = CreativeProjectCreateSerializer(data=request.data)
    if not serializer.is_valid():
        return no_store(api_error("INVALID_REQUEST", "입력 내용을 확인해주세요.", 400, serializer.errors))

    def create():
        project, run = create_project(request.user, advertiser, serializer.validated_data)
        return (
            status.HTTP_202_ACCEPTED if run else status.HTTP_201_CREATED,
            {
                "project": project_data(project),
                "run": run_data(run),
                "redirect_to": f"/advertiser/creatives/{project.id}",
            },
        )

    try:
        return idempotent_response(request, "creative_project_create", serializer.validated_data, create)
    except CreativeServiceError as exc:
        return creative_error(exc.code, exc.details)


@never_cache
@api_view(["GET", "PATCH"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def project_detail(request, project_id):
    advertiser, error = checked_context(request, mutate=request.method == "PATCH")
    if error:
        return error
    project = get_object_or_404(project_queryset(advertiser), pk=project_id)
    if rejected := seed_workflow_redirect(project):
        return rejected
    if request.method == "PATCH" and (rejected := legacy_write_redirect(project)):
        return rejected
    if request.method == "GET":
        return no_store(Response(project_data(project, detailed=True)))
    serializer = CreativeProjectUpdateSerializer(data=request.data)
    if not serializer.is_valid():
        return no_store(api_error("INVALID_REQUEST", "수정 내용을 확인해주세요.", 400, serializer.errors))

    def update():
        if parse_match(request) is None:
            raise CreativeServiceError("PRECONDITION_REQUIRED")
        if parse_match(request) != project.lock_version:
            raise CreativeServiceError("REVISION_CONFLICT")
        updated = update_project(project, advertiser, serializer.validated_data)
        return 200, project_data(updated, detailed=True)

    try:
        return idempotent_response(
            request,
            "creative_project_update",
            {"project_id": str(project.id), **serializer.validated_data},
            update,
        )
    except CreativeServiceError as exc:
        if exc.code == "PRECONDITION_REQUIRED":
            return no_store(api_error(exc.code, "현재 버전 확인이 필요합니다.", 428))
        return creative_error(exc.code, exc.details)


@never_cache
@api_view(["POST"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def project_runs(request, project_id):
    advertiser, error = checked_context(request, mutate=True)
    if error:
        return error
    project = get_object_or_404(project_queryset(advertiser), pk=project_id)
    if rejected := seed_workflow_redirect(project):
        return rejected
    if rejected := legacy_write_redirect(project):
        return rejected
    serializer = CreativeRunCreateSerializer(data=request.data)
    if not serializer.is_valid():
        return no_store(api_error("INVALID_REQUEST", "생성 요청을 확인해주세요.", 400, serializer.errors))

    def create():
        run = start_run(project, serializer.validated_data["kind"], serializer.validated_data["expected_input_version"])
        return 202, run_data(run)

    try:
        return idempotent_response(
            request,
            "creative_run_create",
            {"project_id": str(project.id), **serializer.validated_data},
            create,
        )
    except CreativeServiceError as exc:
        return creative_error(exc.code, exc.details)


@never_cache
@api_view(["GET"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def run_detail(request, project_id, run_id):
    advertiser, error = checked_context(request)
    if error:
        return error
    run = get_object_or_404(CreativeRun, pk=run_id, project_id=project_id, project__advertiser=advertiser)
    if rejected := seed_workflow_redirect(run.project):
        return rejected
    return no_store(Response(run_data(run)))


@never_cache
@api_view(["POST"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def cancel_run(request, project_id, run_id):
    advertiser, error = checked_context(request, mutate=True)
    if error:
        return error
    run = get_object_or_404(CreativeRun, pk=run_id, project_id=project_id, project__advertiser=advertiser)
    if rejected := seed_workflow_redirect(run.project):
        return rejected

    def cancel():
        if run.status in {"queued", "running", "retry"}:
            run.status = CreativeRun.Status.CANCELLED
            run.completed_at = timezone.now()
            run.error_code = "USER_CANCELLED"
            run.save(update_fields=["status", "completed_at", "error_code"])
            run.jobs.filter(status__in=["queued", "running", "retry"]).update(status="cancelled")
        return 200, run_data(run)

    return idempotent_response(
        request, "creative_run_cancel", {"project_id": str(project_id), "run_id": str(run_id)}, cancel
    )


@never_cache
@api_view(["GET"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def sources(request, project_id):
    advertiser, error = checked_context(request)
    if error:
        return error
    project = get_object_or_404(project_queryset(advertiser), pk=project_id)
    if rejected := seed_workflow_redirect(project):
        return rejected
    queryset = project.runs.values_list("id", flat=True)
    from creative_agent.models import CreativeSource

    rows = CreativeSource.objects.filter(run_id__in=queryset).order_by("-fetched_at")
    run_id = request.query_params.get("run_id")
    if run_id:
        rows = rows.filter(run_id=run_id)
    return no_store(
        Response(
            {
                "count": rows.count(),
                "results": [
                    {
                        "id": str(item.id),
                        "run_id": str(item.run_id),
                        "kind": item.kind,
                        "title": item.title,
                        "url": item.final_url or item.requested_url,
                        "excerpt": item.excerpt,
                        "status": item.status,
                        "fetched_at": item.fetched_at,
                    }
                    for item in rows[:20]
                ],
            }
        )
    )


@never_cache
@api_view(["PATCH"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def edit_draft(request, draft_id):
    advertiser, error = checked_context(request, mutate=True)
    if error:
        return error
    draft = get_object_or_404(
        CreativeDraft.objects.select_related("project", "current_revision__final_asset"),
        pk=draft_id,
        project__advertiser=advertiser,
    )
    if rejected := seed_workflow_redirect(draft.project):
        return rejected
    if rejected := legacy_write_redirect(draft.project):
        return rejected
    serializer = CreativeDraftEditSerializer(data=request.data)
    if not serializer.is_valid():
        return no_store(api_error("INVALID_REQUEST", "수정 문구를 확인해주세요.", 400, serializer.errors))

    def edit():
        with transaction.atomic():
            project = CreativeProject.objects.select_for_update().get(pk=draft.project_id)
            locked = CreativeDraft.objects.select_for_update().select_related("current_revision__final_asset").get(pk=draft.id)
            if parse_match(request) is None:
                raise CreativeServiceError("PRECONDITION_REQUIRED")
            if parse_match(request) != project.lock_version or str(locked.current_revision_id) != str(
                serializer.validated_data["base_revision_id"]
            ):
                raise CreativeServiceError("REVISION_CONFLICT")
            base = locked.current_revision
            if not base or base.status != CreativeRevision.Status.READY:
                raise CreativeServiceError("APPROVAL_STALE")
            if serializer.validated_data.get("image_copy"):
                run = next_run_or_conflict(
                    project,
                    CreativeRun.Kind.RENDER,
                    target_draft=locked,
                    base_revision=base,
                    input_snapshot={**base.payload, "edits": serializer.validated_data},
                )
                return 202, run_data(run)
            payload = copy.deepcopy(base.payload)
            payload.setdefault("copy", {}).update(serializer.validated_data.get("copy", {}))
            number = (locked.revisions.aggregate(value=Max("number"))["value"] or 0) + 1
            revision_hash = content_hash(
                {"payload": payload, "asset_sha256": base.final_asset.sha256, "input_version": project.input_version}
            )
            revision = CreativeRevision.objects.create(
                draft=locked,
                number=number,
                input_version=project.input_version,
                payload=payload,
                source_ids=base.source_ids,
                claim_ids=base.claim_ids,
                background_asset=base.background_asset,
                final_asset=base.final_asset,
                content_hash=revision_hash,
                validation=base.validation,
                status=CreativeRevision.Status.READY,
                author_kind=CreativeRevision.AuthorKind.USER,
                created_by=request.user,
            )
            locked.current_revision = revision
            locked.save(update_fields=["current_revision"])
            project.lock_version += 1
            project.save(update_fields=["lock_version", "updated_at"])
            return 200, {"revision": revision_data(revision), "lock_version": project.lock_version}

    try:
        return idempotent_response(
            request, "creative_draft_edit", {"draft_id": str(draft.id), **serializer.validated_data}, edit
        )
    except CreativeServiceError as exc:
        if exc.code == "PRECONDITION_REQUIRED":
            return no_store(api_error(exc.code, "현재 버전 확인이 필요합니다.", 428))
        return creative_error(exc.code, exc.details)


@never_cache
@api_view(["POST"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def regenerate_draft(request, draft_id):
    advertiser, error = checked_context(request, mutate=True)
    if error:
        return error
    draft = get_object_or_404(CreativeDraft.objects.select_related("project"), pk=draft_id, project__advertiser=advertiser)
    if rejected := seed_workflow_redirect(draft.project):
        return rejected
    if rejected := legacy_write_redirect(draft.project):
        return rejected
    serializer = RegenerateSerializer(data=request.data)
    if not serializer.is_valid():
        return no_store(api_error("INVALID_REQUEST", "재생성 요청을 확인해주세요.", 400, serializer.errors))

    def regenerate():
        base = get_object_or_404(CreativeRevision, pk=serializer.validated_data["base_revision_id"], draft=draft)
        kind = {"copy": "copy", "image": "image", "concept": "concept"}[serializer.validated_data["scope"]]
        run = next_run_or_conflict(
            draft.project,
            kind,
            target_draft=draft,
            base_revision=base,
            input_snapshot={
                "base_revision_id": str(base.id),
                "instruction": serializer.validated_data.get("instruction", ""),
                "scope": serializer.validated_data["scope"],
            },
        )
        return 202, run_data(run)

    try:
        return idempotent_response(
            request, "creative_draft_regenerate", {"draft_id": str(draft.id), **serializer.validated_data}, regenerate
        )
    except CreativeServiceError as exc:
        return creative_error(exc.code, exc.details)


@never_cache
@api_view(["POST"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def approve_draft(request, draft_id):
    advertiser, error = checked_context(request, mutate=True)
    if error:
        return error
    draft = get_object_or_404(CreativeDraft.objects.select_related("project"), pk=draft_id, project__advertiser=advertiser)
    if rejected := seed_workflow_redirect(draft.project):
        return rejected
    if rejected := legacy_write_redirect(draft.project):
        return rejected
    serializer = ApproveSerializer(data=request.data)
    if not serializer.is_valid():
        return no_store(api_error("INVALID_REQUEST", "승인 확인을 완료해주세요.", 400, serializer.errors))

    def approve():
        if not serializer.validated_data["confirm_facts"]:
            raise CreativeServiceError("APPROVAL_STALE")
        if not serializer.validated_data["confirm_asset_rights"]:
            raise CreativeServiceError("ASSET_RIGHTS_REQUIRED")
        with transaction.atomic():
            project = CreativeProject.objects.select_for_update().get(pk=draft.project_id)
            locked = CreativeDraft.objects.select_for_update().get(pk=draft.id)
            revision = CreativeRevision.objects.select_related("final_asset").filter(
                pk=serializer.validated_data["revision_id"], draft=locked
            ).first()
            if not revision or locked.current_revision_id != revision.id or revision.status != "ready":
                raise CreativeServiceError("APPROVAL_STALE")
            if revision.input_version != project.input_version or not revision.final_asset:
                raise CreativeServiceError("APPROVAL_STALE")
            CreativeApproval.objects.filter(project=project, revoked_at__isnull=True).update(
                revoked_at=timezone.now(), revoke_reason="superseded"
            )
            snapshot = {
                "schema_version": 1,
                "project_id": str(project.id),
                "revision_id": str(revision.id),
                "revision_hash": revision.content_hash,
                "payload": revision.payload,
                "asset_id": str(revision.final_asset_id),
                "asset_sha256": revision.final_asset.sha256,
                "source_ids": revision.source_ids,
                "claim_ids": revision.claim_ids,
                "destination": project.destination_config,
                "rights_notice_version": project.rights_notice_version,
            }
            approval = CreativeApproval.objects.create(
                project=project,
                revision=revision,
                snapshot=snapshot,
                snapshot_hash=content_hash(snapshot),
                approved_by=request.user,
                expires_at=timezone.now() + timedelta(days=7),
            )
            project.lock_version += 1
            project.save(update_fields=["lock_version", "updated_at"])
            body = approval_data(approval)
            body["registration_url"] = f"/advertiser/creatives/{project.id}/registration"
            body["lock_version"] = project.lock_version
            return 201, body

    try:
        return idempotent_response(
            request, "creative_draft_approve", {"draft_id": str(draft.id), **serializer.validated_data}, approve
        )
    except CreativeServiceError as exc:
        return creative_error(exc.code, exc.details)


@never_cache
@api_view(["POST"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def revoke_approval(request, approval_id):
    advertiser, error = checked_context(request, mutate=True)
    if error:
        return error
    approval = get_object_or_404(CreativeApproval, pk=approval_id, project__advertiser=advertiser)
    if approval.scope == CreativeApproval.Scope.SEED_PREPARATION:
        return creative_error("USE_SEED_WORKFLOW", {"redirect_to": f"/advertiser/seed/{approval.project.seed_preparation.id}"})
    serializer = RevokeSerializer(data=request.data)
    if not serializer.is_valid():
        return no_store(api_error("INVALID_REQUEST", "취소 이유를 확인해주세요.", 400, serializer.errors))

    def revoke():
        if approval.registrations.filter(status=CreativeRegistration.Status.RUNNING).exists():
            raise CreativeServiceError("REGISTRATION_RUNNING")
        if not approval.revoked_at:
            approval.revoked_at = timezone.now()
            approval.revoke_reason = "user_revoked"
            approval.save(update_fields=["revoked_at", "revoke_reason"])
        return 200, approval_data(approval)

    try:
        return idempotent_response(
            request, "creative_approval_revoke", {"approval_id": str(approval.id), **serializer.validated_data}, revoke
        )
    except CreativeServiceError as exc:
        return creative_error(exc.code, exc.details)


@never_cache
@api_view(["POST"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def create_registration(request, approval_id):
    advertiser, error = checked_context(request, mutate=True)
    if error:
        return error
    approval = get_object_or_404(
        CreativeApproval.objects.select_related("project__product"),
        pk=approval_id,
        project__advertiser=advertiser,
        revoked_at__isnull=True,
    )
    if approval.scope == CreativeApproval.Scope.SEED_PREPARATION:
        return creative_error("PREPARATION_ONLY_APPROVAL")
    if rejected := legacy_write_redirect(approval.project):
        return rejected
    serializer = RegistrationCreateSerializer(data=request.data)
    if not serializer.is_valid():
        return no_store(api_error("INVALID_REQUEST", "등록 설정을 확인해주세요.", 400, serializer.errors))

    def create():
        project = approval.project
        destination = approval.snapshot.get("destination") or {}
        destination_url = destination.get("url", "")
        channel = serializer.validated_data["channel"]
        connection = None
        if channel == "meta_api":
            if not settings.META_PUBLISH_CONFIGURED:
                raise CreativeServiceError("META_PUBLISH_NOT_CONFIGURED")
            if not project.product_id:
                raise CreativeServiceError("PRODUCT_REQUIRED")
            if not destination_url:
                raise CreativeServiceError("DESTINATION_REQUIRED")
            config = serializer.validated_data["publish_config"]
            connection = MetaConnection.objects.filter(
                advertiser=project.advertiser, status=MetaConnection.Status.CONNECTED
            ).first()
            if not connection or missing_publish_permissions(connection):
                raise CreativeServiceError("META_WRITE_PERMISSION_REQUIRED")
            account = MetaAdAccount.objects.filter(
                pk=config["ad_account_id"], connection=connection
            ).first()
            page = MetaPageAsset.objects.filter(
                connection=connection,
                external_id=config["page_id"],
                inaccessible_at__isnull=True,
            ).first()
            if (
                not account
                or account.currency != "KRW"
                or account.timezone_name != "Asia/Seoul"
                or not page
                or not {"ADVERTISE", "MANAGE"}.intersection(page.tasks)
            ):
                raise CreativeServiceError("META_ASSET_UNAVAILABLE")
        else:
            connection = None
        snapshot = {
            "schema_version": 1,
            "approval_hash": approval.snapshot_hash,
            "publish_config": serializer.validated_data.get("publish_config"),
            "destination": destination,
        }
        snapshot = json.loads(canonical_json(snapshot))
        registration = CreativeRegistration.objects.create(
            project=project,
            approval=approval,
            destination_mode=destination.get("mode", "direct_product"),
            destination_url=destination_url,
            channel=channel,
            snapshot=snapshot,
            snapshot_hash=content_hash(snapshot),
            connection_generation=connection.generation if connection else None,
            dedupe_key=f"approval:{approval.id}:{channel}:{content_hash(snapshot)}",
        )
        return 201, registration_data(registration)

    try:
        return idempotent_response(
            request,
            "creative_registration_create",
            {"approval_id": str(approval.id), **serializer.validated_data},
            create,
        )
    except CreativeServiceError as exc:
        return creative_error(exc.code, exc.details)


@never_cache
@api_view(["GET"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def registration_detail(request, registration_id):
    advertiser, error = checked_context(request)
    if error:
        return error
    registration = get_object_or_404(CreativeRegistration, pk=registration_id, project__advertiser=advertiser)
    return no_store(Response(registration_data(registration)))


@never_cache
@api_view(["POST"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def export_registration(request, registration_id):
    advertiser, error = checked_context(request, mutate=True)
    if error:
        return error
    registration = get_object_or_404(
        CreativeRegistration.objects.select_related(
            "project", "approval__revision__final_asset"
        ),
        pk=registration_id,
        project__advertiser=advertiser,
    )

    def export():
        try:
            asset, _created = build_export(registration)
        except ValueError as exc:
            raise CreativeServiceError(str(exc)) from exc
        return 200, {"asset": asset_data(asset)}

    try:
        return idempotent_response(
            request,
            "creative_registration_export",
            {"registration_id": str(registration.id), "snapshot_hash": registration.snapshot_hash},
            export,
        )
    except CreativeServiceError as exc:
        return creative_error(exc.code, exc.details)


@never_cache
@api_view(["POST"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def publish_registration(request, registration_id):
    advertiser, error = checked_context(request, mutate=True)
    if error:
        return error
    registration = get_object_or_404(
        CreativeRegistration.objects.select_related(
            "project__advertiser", "approval__revision__final_asset"
        ),
        pk=registration_id,
        project__advertiser=advertiser,
    )
    serializer = PublishActionSerializer(data=request.data)
    if not serializer.is_valid():
        return no_store(api_error("INVALID_REQUEST", "PAUSED 등록 확인을 완료해주세요.", 400, serializer.errors))

    def publish():
        try:
            queued = queue_registration(registration, serializer.validated_data["snapshot_hash"])
        except PublishingError as exc:
            raise CreativeServiceError(exc.code) from exc
        return 202, registration_data(queued)

    try:
        return idempotent_response(
            request,
            "creative_registration_publish",
            {"registration_id": str(registration.id), **serializer.validated_data},
            publish,
        )
    except CreativeServiceError as exc:
        return creative_error(exc.code, exc.details)


@never_cache
@api_view(["POST"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def retry_registration(request, registration_id):
    advertiser, error = checked_context(request, mutate=True)
    if error:
        return error
    registration = get_object_or_404(
        CreativeRegistration.objects.select_related(
            "project__advertiser", "approval__revision__final_asset"
        ),
        pk=registration_id,
        project__advertiser=advertiser,
    )
    serializer = RegistrationRetrySerializer(data=request.data)
    if not serializer.is_valid():
        return no_store(api_error("INVALID_REQUEST", "재시도할 승인 버전을 확인해주세요.", 400, serializer.errors))

    def retry():
        try:
            queued = queue_registration(registration, serializer.validated_data["snapshot_hash"])
        except PublishingError as exc:
            raise CreativeServiceError(exc.code) from exc
        return 202, registration_data(queued)

    try:
        return idempotent_response(
            request,
            "creative_registration_retry",
            {"registration_id": str(registration.id), **serializer.validated_data},
            retry,
        )
    except CreativeServiceError as exc:
        return creative_error(exc.code, exc.details)


@never_cache
@api_view(["POST"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def cancel_registration(request, registration_id):
    advertiser, error = checked_context(request, mutate=True)
    if error:
        return error
    registration = get_object_or_404(
        CreativeRegistration, pk=registration_id, project__advertiser=advertiser
    )

    def cancel():
        with transaction.atomic():
            locked = CreativeRegistration.objects.select_for_update().get(pk=registration.id)
            if locked.status not in {"prepared", "queued", "cancelled"}:
                raise CreativeServiceError("REGISTRATION_NOT_RETRYABLE")
            locked.status = CreativeRegistration.Status.CANCELLED
            locked.next_run_at = None
            locked.error_code = "USER_CANCELLED"
            locked.save(update_fields=["status", "next_run_at", "error_code", "updated_at"])
        return 200, registration_data(locked)

    try:
        return idempotent_response(
            request,
            "creative_registration_cancel",
            {"registration_id": str(registration.id)},
            cancel,
        )
    except CreativeServiceError as exc:
        return creative_error(exc.code, exc.details)


@never_cache
@api_view(["POST"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def archive(request, project_id):
    advertiser, error = checked_context(request, mutate=True)
    if error:
        return error
    project = get_object_or_404(project_queryset(advertiser), pk=project_id)

    def perform():
        archived = archive_project(project)
        return 200, project_data(archived)

    return idempotent_response(
        request, "creative_project_archive", {"project_id": str(project.id)}, perform
    )
