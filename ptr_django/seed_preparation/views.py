import json
import uuid
from datetime import timedelta

from django.conf import settings
from django.core import signing
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.cache import never_cache
from rest_framework.decorators import api_view, authentication_classes, throttle_classes
from rest_framework.response import Response

from accounts.authentication import AdvertiserSessionAuthentication
from accounts.models import IdempotencyRecord
from accounts.views import api_error, csrf_failure, no_store
from creative_agent.models import CreativeProject, CreativeRevision
from creative_agent.services.common import canonical_json, content_hash
from creative_agent.views import revision_data, run_data
from growth.models import Product
from growth.views import active_advertiser

from .models import SeedAssessment, SeedLegacyLink, SeedPreparation
from .serializers import (
    ArchiveSerializer,
    CancelReviewSerializer,
    CancelRunSerializer,
    EditProductSerializer,
    ExpectedInputSerializer,
    RequestReviewSerializer,
    ResumeWorkflowSerializer,
    RevalidateImportSerializer,
    RevokeApprovalSerializer,
    SeedApproveSerializer,
    SeedCreateSerializer,
    SeedDraftEditSerializer,
    SeedRegenerateSerializer,
    SeedUpdateSerializer,
    StartWorkflowSerializer,
)
from .services import (
    SeedServiceError,
    approve_revisions,
    archive_preparation,
    cancel_review,
    cancel_run,
    create_preparation,
    edit_draft,
    edit_product,
    regenerate_draft,
    request_assessment_review,
    restore_preparation,
    resume_workflow,
    revalidate_import,
    revoke_approval,
    start_analysis,
    start_generation,
    trash_preparation,
    update_preparation,
)

ERRORS = {
    "RESTORE_EXPIRED": ("복원 기간이 지나 광고 내용을 복원할 수 없어요.", 409),
    "CONFIRM_INVALIDATION_REQUIRED": ("변경으로 해제되는 검토·승인 범위를 확인해주세요.", 409),
    "SEED_NOT_ENABLED": ("Seed 광고 준비 베타가 아직 이 계정에 열리지 않았어요.", 403),
    "ACCOUNT_NOT_ACTIVE": ("계정 상태를 먼저 확인해주세요.", 403),
    "NOT_FOUND": ("준비 건을 찾을 수 없어요.", 404),
    "INVALID_REQUEST": ("입력 내용을 확인해주세요.", 400),
    "UNSAFE_URL": ("공개된 HTTPS 제품 주소를 확인해주세요.", 400),
    "RIGHTS_REQUIRED": ("자료 사용 권리를 다시 확인해주세요.", 400),
    "VERSION_CONFLICT": ("다른 곳에서 내용이 변경됐어요. 최신 내용을 불러와주세요.", 409),
    "APPROVAL_STALE": ("최신 소재와 제품 검토를 다시 확인해주세요.", 409),
    "ASSET_INVALID": ("승인 소재 파일을 확인할 수 없어 다시 생성하거나 검토해야 해요.", 409),
    "PREPARATION_NOT_READY": ("참가 전에 Seed 준비 상태를 다시 확인해주세요.", 409),
    "REVIEW_ALREADY_DECIDED": ("이미 처리되었거나 취소된 검토입니다.", 409),
    "NOTICE_STALE": ("최신 안내를 확인한 뒤 다시 승인해주세요.", 409),
    "ACTIVE_RUN_EXISTS": ("이미 처리 중인 작업이 있어요.", 409),
    "ACTIVE_ENROLLMENT": ("참가 주문을 먼저 취소하거나 완료해주세요.", 409),
    "INVALID_STATE": ("현재 단계에서는 이 작업을 할 수 없어요.", 409),
    "COHORT_INACTIVE": ("비활성 경쟁군은 새 준비에 사용할 수 없어요.", 409),
    "COHORT_VERSION_CHANGED": ("경쟁군 기준이 변경되어 제품 재검토가 필요해요.", 409),
    "PREPARATION_EXISTS": ("이 제품으로 진행 중인 준비 건이 있어요.", 409),
    "LIMIT_REACHED": ("진행 중인 준비 건을 보관하면 새로 만들 수 있어요.", 409),
    "IDEMPOTENCY_CONFLICT": ("같은 요청 키의 내용이 달라요.", 409),
    "REQUEST_IN_PROGRESS": ("이 요청을 처리하고 있어요.", 409),
    "PRECONDITION_REQUIRED": ("최신 버전을 확인하기 위해 다시 불러와주세요.", 428),
    "AI_UNAVAILABLE": ("AI 기능을 준비하고 있어요. 입력은 안전하게 저장되어 있습니다.", 503),
    "GENERATION_LIMIT_REACHED": ("오늘 사용할 수 있는 AI 생성 횟수를 모두 사용했어요.", 429),
    "VALIDATION_FAILED": ("최신 소재 검사를 통과하지 못했어요.", 422),
    "INPUT_REQUIRED": ("제품 정보를 보완해주세요.", 422),
    "MIGRATION_IN_PROGRESS": ("이전 내용을 작업 공간에 연결하고 있어요.", 409),
    "MIGRATION_FAILED": ("이전 내용을 연결하지 못했어요.", 409),
}


def seed_error(code, details=None):
    message, status = ERRORS.get(code, ("Seed 광고 준비 요청을 처리하지 못했어요.", 400))
    return no_store(api_error(code, message, status, details))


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


def etagged(body, status=200):
    response = no_store(Response(body, status=status))
    preparation = body.get("preparation") if isinstance(body, dict) else None
    if preparation and preparation.get("lock_version"):
        response["ETag"] = f'"{preparation["lock_version"]}"'
    return response


def idempotent(request, operation, request_value, callback, *, preparation=None):
    key = parse_key(request)
    if not key:
        return no_store(api_error("IDEMPOTENCY_KEY_REQUIRED", "요청 키가 필요합니다.", 400))
    if preparation is not None:
        match = parse_match(request)
        if match is None:
            return seed_error("PRECONDITION_REQUIRED")
    else:
        match = None
    request_hash = content_hash({
        "method": request.method,
        "path": request.path.rstrip("/"),
        "if_match": match,
        "body": request_value,
    })
    with transaction.atomic():
        if preparation is not None:
            from accounts.models import AdvertiserAccount

            # 영구 삭제의 응답 내용 정리와 같은 계정→요청 기록 순서로 잠근다.
            AdvertiserAccount.objects.select_for_update().get(pk=preparation.advertiser_id)
        record, created = IdempotencyRecord.objects.get_or_create(
            user=request.user,
            operation=operation[:40],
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
                return seed_error("IDEMPOTENCY_CONFLICT")
            if record.response_status:
                return etagged(record.response_body, record.response_status)
            response = seed_error("REQUEST_IN_PROGRESS")
            response["Retry-After"] = "2"
            return response
        if preparation is not None:
            # If-Match 확인과 실제 변경이 같은 row lock 안에서 직렬화되어야 한다.
            preparation = SeedPreparation.objects.select_for_update().get(pk=preparation.pk)
            if match != preparation.lock_version:
                raise SeedServiceError("VERSION_CONFLICT", {"lock_version": preparation.lock_version})
        status, body = callback()
        body = json.loads(canonical_json(body))
        record.response_status = status
        record.response_body = body
        record.save(update_fields=["response_status", "response_body"])
    return etagged(body, status)


def context(request, *, mutate=False):
    if mutate and (rejected := csrf_failure(request)):
        return None, rejected
    advertiser, error = active_advertiser(request)
    return advertiser, no_store(error) if error else None


def queryset(advertiser):
    return SeedPreparation.objects.filter(advertiser=advertiser).select_related(
        "product", "project", "current_product_review__cohort",
        "current_product_review__analysis_run", "current_product_assessment__cohort",
        "current_product_assessment__analysis_run", "current_batch"
    )


def review_data(review):
    if not review:
        return None
    return {
        "id": str(review.id),
        "kind": review.kind,
        "status": review.status,
        "requested_at": review.requested_at,
        "decided_at": review.decided_at,
        "public_reason": review.public_reason,
        "requested_fields": review.requested_fields,
        "problem_revision_ids": review.problem_revision_ids,
        "return_to": review.return_to,
    }


def current_review_for(preparation):
    return preparation.reviews.order_by("-requested_at", "-id").first()


def draft_data(draft, input_version):
    revision = draft.current_revision
    selectable = bool(
        revision and revision.status == CreativeRevision.Status.READY and revision.input_version == input_version
    )
    return {
        "id": str(draft.id),
        "slot": draft.slot,
        "current_revision": revision_data(revision) if revision else None,
        "selectable": selectable,
        "unselectable_reason": None if selectable else "아직 사용할 수 있는 소재가 없습니다.",
    }


def allowed_actions(preparation):
    if preparation.content_purged_at:
        return []
    if preparation.seed_orders.exclude(status__in=["refunded", "cancelled", "expired", "payment_failed"]).exists():
        return []
    if preparation.status == "trashed":
        return ["restore"] if preparation.purge_after and preparation.purge_after > timezone.now() else []
    if preparation.status == "archived":
        return ["restore", "trash"]
    mutable = preparation.migration_state == SeedPreparation.MigrationState.READY
    status = preparation.status
    actions = []
    if mutable:
        actions += {
            "draft": ["update", "start", "archive"],
            "input_required": ["update", "resume", "archive"],
            "product_changes_requested": ["update", "resume", "archive"],
            "analyzing": ["cancel_run", "archive"],
            "product_review_pending": ["cancel_review", "archive"],
            "creative_editing": ["edit_draft", "regenerate", "approve", "edit_product", "archive"],
            "generating": ["cancel_run", "archive"],
            "creative_review_pending": ["edit_draft", "regenerate", "revoke_approval", "archive"],
            "prepared": ["edit_draft", "regenerate", "revoke_approval", "edit_product", "archive"],
            "rejected": ["archive"],
        }.get(status, [])
    else:
        if status in {"analyzing", "generating"}:
            actions.append("cancel_run")
        if status in {"creative_review_pending", "prepared"}:
            actions.append("revoke_approval")
        if status != "archived":
            actions.append("archive")
    if "archive" in actions:
        actions.append("trash")
    return actions


def preparation_data(preparation, *, detailed=True):
    project = preparation.project
    content_purged = preparation.content_purged_at is not None
    current_run = None if content_purged else project.runs.order_by("-sequence").first()
    review = current_review_for(preparation)
    cohort = None
    cohort_needs_review = False
    product_basis = (
        preparation.current_product_assessment
        if preparation.workflow_version == SeedPreparation.WorkflowVersion.UNIFIED
        else preparation.current_product_review
    )
    if product_basis and product_basis.cohort_snapshot:
        cohort = product_basis.cohort_snapshot
        master = product_basis.cohort
        cohort_needs_review = not master or master.status != "active" or master.version != cohort.get("version")
    can_enroll = False
    enrollment_block_reason = "PREPARATION_NOT_READY"
    if detailed:
        if settings.BILLING_MODE != "test" or not preparation.advertiser.seed_billing_enabled:
            enrollment_block_reason = "BILLING_DISABLED"
        elif preparation.seed_orders.exclude(status__in=["refunded", "cancelled", "expired", "payment_failed"]).exists():
            enrollment_block_reason = "ACTIVE_ENROLLMENT"
        else:
            from .validity import SeedValidityError, validate_prepared

            try:
                validate_prepared(preparation)
            except SeedValidityError as exc:
                enrollment_block_reason = exc.code
            else:
                can_enroll = True
                enrollment_block_reason = ""
    payload = {
        "id": str(preparation.id),
        "product_id": str(preparation.product_id),
        "project_id": str(preparation.project_id),
        "status": preparation.status,
        "status_label": preparation.get_status_display(),
        "lock_version": preparation.lock_version,
        "input_version": project.input_version,
        "workflow_version": preparation.workflow_version,
        "automation_state": preparation.automation_state,
        "pause_reason": preparation.pause_reason,
        "migration_state": preparation.migration_state,
        "origin": preparation.origin,
        "product_input": {
            "url": project.source_url,
            "manual_input": project.manual_input,
            "rights_attested_at": project.rights_attested_at,
            "rights_notice_version": project.rights_notice_version,
        },
        "resolved_product": (
            product_basis.subject_snapshot.get("resolved_product") if product_basis else None
        ),
        "analysis": (
            product_basis.subject_snapshot.get("analysis") if product_basis else None
        ),
        "analysis_sources": (
            [
                {
                    "id": str(source.id),
                    "kind": source.kind,
                    "title": source.title,
                    "url": source.final_url,
                    "status": source.status,
                }
                for source in product_basis.analysis_run.sources.all()
            ]
            if product_basis and product_basis.analysis_run_id else []
        ),
        "current_run": run_data(current_run),
        "cohort": cohort,
        "cohort_needs_review": cohort_needs_review,
        "current_product_review": (
            {
                "id": str(preparation.current_product_review_id),
                "kind": "product",
                "status": preparation.current_product_review.status,
            }
            if preparation.current_product_review_id else None
        ),
        "current_product_assessment": (
            {
                "id": str(preparation.current_product_assessment_id),
                "outcome": preparation.current_product_assessment.outcome,
                "reason_codes": preparation.current_product_assessment.reason_codes,
                "requested_fields": preparation.current_product_assessment.requested_fields,
                "policy_version": preparation.current_product_assessment.policy_version,
            }
            if preparation.current_product_assessment_id else None
        ),
        "current_review": review_data(review),
        "allowed_actions": allowed_actions(preparation),
        "capabilities": {
            "can_save": preparation.migration_state == SeedPreparation.MigrationState.READY,
            "can_start_ai": bool(settings.AI_CREATIVE_ENABLED and settings.OPENAI_API_KEY),
            "can_checkout": can_enroll,
        },
        "updated_at": preparation.updated_at,
        "prepared_at": preparation.prepared_at,
        "archived_at": preparation.archived_at,
        "trashed_at": preparation.trashed_at,
        "purge_after": preparation.purge_after,
        "content_purged_at": preparation.content_purged_at,
        "can_enroll": can_enroll,
        "enrollment_block_reason": enrollment_block_reason,
    }
    if not detailed:
        ready = 0 if content_purged else project.drafts.filter(
            current_revision__status="ready", current_revision__input_version=project.input_version
        ).count()
        selected = (
            preparation.current_batch.items.count()
            if preparation.current_batch_id and not content_purged
            else 0
        )
        thumbnail = None if content_purged else project.drafts.filter(
            current_revision__status="ready",
            current_revision__input_version=project.input_version,
            current_revision__final_asset__isnull=False,
        ).select_related("current_revision__final_asset").order_by("slot").first()
        active_order = preparation.seed_orders.exclude(
            status__in=["refunded", "cancelled", "expired", "payment_failed"]
        ).order_by("-created_at").first()
        payload = {
            "id": payload["id"],
            "kind": "preparation",
            "canonical_preparation_id": payload["id"],
            "migration_state": preparation.migration_state,
            "lock_version": preparation.lock_version,
            "allowed_actions": allowed_actions(preparation),
            "purge_after": preparation.purge_after,
            "product_name": "" if content_purged else project.manual_input.get("product_name") or preparation.product.name,
            "domain": "" if content_purged else project.source_url.split("/", 3)[2] if "://" in project.source_url else project.source_url,
            "status": preparation.status, "status_label": preparation.get_status_display(),
            "cohort_name": cohort.get("name") if cohort else None,
            "ready_count": ready, "selected_count": selected, "updated_at": preparation.updated_at,
            "next_action": allowed_actions(preparation)[0] if allowed_actions(preparation) else None,
            "thumbnail_url": (
                f"/api/advertiser/creative-projects/{project.id}/assets/"
                f"{thumbnail.current_revision.final_asset_id}/content/?variant=thumbnail"
                if thumbnail else None
            ),
            "active_order": (
                {
                    "id": str(active_order.id),
                    "status": active_order.status,
                    "status_label": active_order.get_status_display(),
                }
                if active_order else None
            ),
        }
        return payload
    drafts = (
        project.drafts.none()
        if content_purged
        else project.drafts.select_related("current_revision__final_asset").order_by("slot")
    )
    batch = preparation.current_batch
    payload["drafts"] = [draft_data(item, project.input_version) for item in drafts]
    assessment_by_revision = {
        str(item.revision_id): item
        for item in preparation.assessments.filter(
            stage=SeedAssessment.Stage.CREATIVE,
            input_version=project.input_version,
            invalidated_at__isnull=True,
        ).order_by("created_at")
    }
    for item in payload["drafts"]:
        revision = item.get("current_revision")
        assessment = assessment_by_revision.get(str(revision.get("id"))) if revision else None
        item["assessment"] = (
            {
                "id": str(assessment.id),
                "outcome": assessment.outcome,
                "reason_codes": assessment.reason_codes,
            }
            if assessment else None
        )
        if preparation.workflow_version == SeedPreparation.WorkflowVersion.UNIFIED:
            item["selectable"] = bool(
                item["selectable"]
                and assessment
                and assessment.outcome in {
                    SeedAssessment.Outcome.PASS,
                    SeedAssessment.Outcome.REVIEW_REQUIRED,
                }
            )
    payload["approval_readiness"] = {
        "eligible_revision_ids": [
            item["current_revision"]["id"]
            for item in payload["drafts"]
            if item["selectable"]
            and (
                preparation.workflow_version == SeedPreparation.WorkflowVersion.LEGACY
                or item["assessment"]["outcome"] == SeedAssessment.Outcome.PASS
            )
        ],
        "review_required_revision_ids": [
            item["current_revision"]["id"]
            for item in payload["drafts"]
            if item["selectable"]
            and item["assessment"]
            and item["assessment"]["outcome"] == SeedAssessment.Outcome.REVIEW_REQUIRED
        ],
        "blocked_revision_ids": [
            item["current_revision"]["id"]
            for item in payload["drafts"]
            if item["assessment"]
            and item["assessment"]["outcome"] == SeedAssessment.Outcome.BLOCK
        ],
    }
    payload["active_batch"] = None if not batch else {
        "id": str(batch.id), "snapshot_hash": batch.snapshot_hash, "approved_at": batch.approved_at,
        "items": [
            {
                **item,
                "content_url": (
                    f"/api/advertiser/creative-projects/{project.id}/assets/{item['asset_id']}/content/"
                ),
            }
            for item in batch.snapshot.get("items", [])
        ],
        "budget_notice": batch.snapshot.get("budget_notice", {}),
    }
    payload["public_history"] = [
        {"id": str(event.id), "event_type": event.event_type, "occurred_at": event.occurred_at,
         "public_reason": event.public_reason}
        for event in preparation.events.all()[:50]
    ]
    return payload


def success(preparation, run=None):
    preparation.refresh_from_db()
    preparation = queryset(preparation.advertiser).get(pk=preparation.pk)
    return {"preparation": preparation_data(preparation), "run": run_data(run) if run else None}


@never_cache
@api_view(["GET", "POST"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def preparations(request):
    advertiser, error = context(request, mutate=request.method == "POST")
    if error:
        return error
    if request.method == "GET":
        rows = queryset(advertiser).filter(content_purged_at__isnull=True)
        active_count = rows.exclude(status__in=["archived", "trashed"]).count()
        include_archived = request.query_params.get("include_archived", "false").lower() == "true"
        rows = rows if include_archived else rows.exclude(status__in=["archived", "trashed"])
        status_filter = request.query_params.get("status")
        if status_filter:
            if status_filter not in SeedPreparation.Status.values:
                return seed_error("INVALID_REQUEST", {"status": "올바른 상태를 선택해주세요."})
            rows = rows.filter(status=status_filter)
        cursor = request.query_params.get("cursor")
        if cursor:
            try:
                marker = signing.loads(cursor, salt="seed-list", max_age=86400)
                rows = rows.filter(Q(updated_at__lt=marker["updated_at"]) | Q(updated_at=marker["updated_at"], id__lt=marker["id"]))
            except signing.BadSignature:
                return seed_error("INVALID_REQUEST", {"cursor": "목록을 처음부터 다시 불러와주세요."})
        items = list(rows.order_by("-updated_at", "-id")[:21])
        next_cursor = None
        if len(items) > 20:
            marker = items[19]
            next_cursor = signing.dumps({"updated_at": marker.updated_at.isoformat(), "id": str(marker.id)}, salt="seed-list")
            items = items[:20]
        return no_store(Response({
            "items": [preparation_data(item, detailed=False) for item in items],
            "next_cursor": next_cursor,
            "active_count": active_count,
            "creation_limit": advertiser.seed_creation_limit,
        }))
    serializer = SeedCreateSerializer(data=request.data)
    if not serializer.is_valid():
        return seed_error("INVALID_REQUEST", serializer.errors)

    def create():
        preparation = create_preparation(request.user, advertiser, serializer.validated_data)
        return 201, success(preparation)

    try:
        return idempotent(request, "seed_create", serializer.validated_data, create)
    except SeedServiceError as exc:
        return seed_error(exc.code, exc.details)


@never_cache
@api_view(["GET"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def work_items(request):
    advertiser, error = context(request)
    if error:
        return error
    preparations = list(queryset(advertiser))
    items = [preparation_data(item, detailed=False) for item in preparations if not item.content_purged_at]
    represented_products = {
        value
        for preparation in preparations
        for value in (preparation.product_id, preparation.source_product_id)
        if value
    }
    legacy_products = list(Product.objects.filter(advertiser=advertiser).exclude(
        pk__in=represented_products
    ))
    legacy_product_ids = {item.id for item in legacy_products}
    for product in legacy_products:
        items.append(
            {
                "id": str(product.id),
                "kind": "legacy_product",
                "product_name": product.name,
                "domain": product.url.split("/", 3)[2] if "://" in product.url else product.url,
                "status": "migration_pending",
                "status_label": "이전 내용을 연결할 수 있어요",
                "migration_state": "pending",
                "next_action": "view_history",
                "updated_at": product.updated_at,
                "canonical_preparation_id": None,
                "thumbnail_url": None,
                "active_order": None,
            }
        )
    represented_projects = {item.project_id for item in preparations}
    linked_project_ids = set(
        SeedLegacyLink.objects.filter(
            advertiser=advertiser, source_project__isnull=False
        ).values_list("source_project_id", flat=True)
    )
    for project in CreativeProject.objects.filter(advertiser=advertiser).exclude(
        pk__in=represented_projects | linked_project_ids
    ):
        if project.product_id and project.product_id in represented_products | legacy_product_ids:
            continue
        items.append(
            {
                "id": str(project.id),
                "kind": "legacy_project",
                "product_name": project.title,
                "domain": project.source_url.split("/", 3)[2] if "://" in project.source_url else project.source_url,
                "status": "migration_pending",
                "status_label": "이전 제작 이력",
                "migration_state": "pending",
                "next_action": "view_history",
                "updated_at": project.updated_at,
                "canonical_preparation_id": None,
                "thumbnail_url": None,
                "active_order": None,
            }
        )
    items.sort(key=lambda item: (item["updated_at"], item["id"], item["kind"]), reverse=True)
    overall_active_count = sum(item["status"] not in {"archived", "trashed"} for item in items)
    state_filter = request.query_params.get("filter", "all")
    filters = {
        "mine": {"draft", "input_required", "product_changes_requested", "creative_editing", "migration_pending"},
        "ai": {"analyzing", "generating"},
        "review": {"product_review_pending", "creative_review_pending"},
        "prepared": {"prepared"},
        "archived": {"archived"},
        "trashed": {"trashed"},
    }
    counts = {"all": overall_active_count}
    for name, statuses in filters.items():
        counts[name] = sum(item["status"] in statuses for item in items)
    if state_filter in filters:
        items = [item for item in items if item["status"] in filters[state_filter]]
    elif state_filter == "all":
        items = [item for item in items if item["status"] not in {"archived", "trashed"}]
    else:
        return seed_error("INVALID_REQUEST", {"filter": "올바른 목록 필터를 선택해주세요."})
    cursor = request.query_params.get("cursor")
    if cursor:
        try:
            marker = signing.loads(cursor, salt="seed-work-items", max_age=86400)
            if marker.get("filter") != state_filter:
                raise signing.BadSignature
            marker_key = (marker["updated_at"], marker["id"], marker["kind"])
            items = [
                item for item in items
                if (item["updated_at"].isoformat(), item["id"], item["kind"]) < marker_key
            ]
        except (signing.BadSignature, KeyError, TypeError):
            return seed_error("INVALID_REQUEST", {"cursor": "목록을 처음부터 다시 불러와주세요."})
    page = items[:21]
    next_cursor = None
    if len(page) > 20:
        marker = page[19]
        next_cursor = signing.dumps(
            {
                "updated_at": marker["updated_at"].isoformat(),
                "id": marker["id"],
                "kind": marker["kind"],
                "filter": state_filter,
            },
            salt="seed-work-items",
        )
        page = page[:20]
    return no_store(
        Response(
            {
                "items": page,
                "next_cursor": next_cursor,
                "counts": counts,
                "active_count": overall_active_count,
                "creation_limit": advertiser.seed_creation_limit,
            }
        )
    )


@never_cache
@api_view(["GET"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def resolve_work_item(request):
    advertiser, error = context(request)
    if error:
        return error
    source_kind = request.query_params.get("kind")
    source_kind = {"legacy_product": "product", "legacy_project": "project"}.get(source_kind, source_kind)
    try:
        source_id = uuid.UUID(request.query_params.get("id", ""))
    except ValueError:
        return seed_error("INVALID_REQUEST")
    if source_kind == "preparation":
        preparation = get_object_or_404(queryset(advertiser), pk=source_id)
    else:
        preparation = (
            queryset(advertiser).filter(Q(product_id=source_id) | Q(source_product_id=source_id)).first()
            if source_kind == "product"
            else queryset(advertiser).filter(project_id=source_id).first()
            if source_kind == "project"
            else None
        )
        if preparation:
            return no_store(
                Response(
                    {
                        "preparation_id": str(preparation.id),
                        "redirect_to": f"/advertiser/seed/{preparation.id}",
                        "migration_state": preparation.migration_state,
            "lock_version": preparation.lock_version,
            "allowed_actions": allowed_actions(preparation),
            "purge_after": preparation.purge_after,
                    }
                )
            )
        link = SeedLegacyLink.objects.filter(
            advertiser=advertiser,
            source_kind=("product" if source_kind == "product" else "project"),
            source_id=source_id,
        ).select_related("preparation").first()
        if not link:
            owner_exists = (
                Product.objects.filter(pk=source_id, advertiser=advertiser).exists()
                if source_kind == "product"
                else CreativeProject.objects.filter(pk=source_id, advertiser=advertiser).exists()
                if source_kind == "project"
                else False
            )
            if not owner_exists:
                return seed_error("NOT_FOUND")
            return seed_error("MIGRATION_IN_PROGRESS", {"migration_state": "pending"})
        if link.status == SeedLegacyLink.Status.FAILED:
            return seed_error("MIGRATION_FAILED", {"error_code": link.error_code})
        if not link.preparation_id:
            return seed_error("MIGRATION_IN_PROGRESS", {"migration_state": link.status})
        preparation = link.preparation
    return no_store(
        Response(
            {
                "preparation_id": str(preparation.id),
                "redirect_to": f"/advertiser/seed/{preparation.id}",
                "migration_state": preparation.migration_state,
            "lock_version": preparation.lock_version,
            "allowed_actions": allowed_actions(preparation),
            "purge_after": preparation.purge_after,
            }
        )
    )


@never_cache
@api_view(["GET", "PATCH"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def preparation_detail(request, preparation_id):
    advertiser, error = context(request, mutate=request.method == "PATCH")
    if error:
        return error
    preparation = get_object_or_404(queryset(advertiser), pk=preparation_id)
    if request.method == "GET":
        return etagged({"preparation": preparation_data(preparation), "run": None})
    serializer = SeedUpdateSerializer(data=request.data)
    if not serializer.is_valid():
        return seed_error("INVALID_REQUEST", serializer.errors)

    def update():
        updated = update_preparation(preparation, serializer.validated_data)
        return 200, success(updated)

    try:
        return idempotent(request, "seed_update", serializer.validated_data, update, preparation=preparation)
    except SeedServiceError as exc:
        return seed_error(exc.code, exc.details)


def action(request, preparation_id, serializer_class, operation, callback):
    advertiser, error = context(request, mutate=True)
    if error:
        return error
    preparation = get_object_or_404(queryset(advertiser), pk=preparation_id)
    serializer = serializer_class(data=request.data)
    if not serializer.is_valid():
        return seed_error("INVALID_REQUEST", serializer.errors)
    try:
        return idempotent(
            request, operation, serializer.validated_data,
            lambda: callback(preparation, serializer.validated_data), preparation=preparation,
        )
    except SeedServiceError as exc:
        return seed_error(exc.code, exc.details)


@never_cache
@api_view(["POST"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def analyze(request, preparation_id):
    def perform(preparation, data):
        updated, run = start_analysis(preparation, data["expected_input_version"])
        return 202, success(updated, run)
    return action(request, preparation_id, ExpectedInputSerializer, "seed_analyze", perform)


@never_cache
@api_view(["POST"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def start(request, preparation_id):
    def perform(preparation, data):
        updated, run = start_analysis(
            preparation,
            data["expected_input_version"],
            action="initial",
            auto_generate=data["auto_generate"],
        )
        return 202, success(updated, run)

    return action(request, preparation_id, StartWorkflowSerializer, "seed_start", perform)


@never_cache
@api_view(["POST"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def resume(request, preparation_id):
    def perform(preparation, data):
        updated, run = resume_workflow(preparation, data["expected_input_version"])
        return 202, success(updated, run)

    return action(request, preparation_id, ResumeWorkflowSerializer, "seed_resume", perform)


@never_cache
@api_view(["POST"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def revalidate_import_view(request, preparation_id):
    def perform(preparation, data):
        updated, run = revalidate_import(preparation, data)
        return 202, success(updated, run)

    return action(
        request,
        preparation_id,
        RevalidateImportSerializer,
        "seed_revalidate_import",
        perform,
    )


@never_cache
@api_view(["POST"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def request_review(request, preparation_id):
    def perform(preparation, data):
        updated, review = request_assessment_review(
            preparation, data, request.user
        )
        body = success(updated)
        body["review_id"] = str(review.id)
        return 201, body

    return action(
        request,
        preparation_id,
        RequestReviewSerializer,
        "seed_request_review",
        perform,
    )


@never_cache
@api_view(["POST"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def generate(request, preparation_id):
    def perform(preparation, data):
        updated, run = start_generation(preparation, data["expected_input_version"])
        return 202, success(updated, run)
    return action(request, preparation_id, ExpectedInputSerializer, "seed_generate", perform)


@never_cache
@api_view(["POST"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def cancel_run_view(request, preparation_id):
    def perform(preparation, data):
        return 200, success(cancel_run(preparation, data["run_id"]))
    return action(request, preparation_id, CancelRunSerializer, "seed_cancel_run", perform)


@never_cache
@api_view(["POST"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def cancel_review_view(request, preparation_id):
    def perform(preparation, data):
        return 200, success(cancel_review(preparation, data["review_id"], request.user))
    return action(request, preparation_id, CancelReviewSerializer, "seed_cancel_review", perform)


@never_cache
@api_view(["POST"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def approve(request, preparation_id):
    def perform(preparation, data):
        updated, batch = approve_revisions(preparation, data, request.user)
        body = success(updated)
        body["batch_id"] = str(batch.id)
        return 201, body
    return action(request, preparation_id, SeedApproveSerializer, "seed_approve", perform)


@never_cache
@api_view(["PATCH"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def edit_draft_view(request, preparation_id, draft_id):
    def perform(preparation, data):
        updated, revision, run = edit_draft(preparation, draft_id, data, request.user)
        body = success(updated, run)
        body["revision"] = revision_data(revision) if revision else None
        return (202 if run else 200), body
    return action(request, preparation_id, SeedDraftEditSerializer, "seed_edit_draft", perform)


@never_cache
@api_view(["POST"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def regenerate_draft_view(request, preparation_id, draft_id):
    def perform(preparation, data):
        updated, run = regenerate_draft(preparation, draft_id, data, request.user)
        return 202, success(updated, run)
    return action(request, preparation_id, SeedRegenerateSerializer, "seed_regenerate", perform)


@never_cache
@api_view(["POST"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def revoke(request, preparation_id):
    def perform(preparation, data):
        return 200, success(revoke_approval(preparation, data["batch_id"], data["reason"], request.user))
    return action(request, preparation_id, RevokeApprovalSerializer, "seed_revoke", perform)


@never_cache
@api_view(["POST"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def edit_product_view(request, preparation_id):
    def perform(preparation, _data):
        return 200, success(edit_product(preparation))
    return action(request, preparation_id, EditProductSerializer, "seed_edit_product", perform)


@never_cache
@api_view(["POST"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def archive(request, preparation_id):
    def perform(preparation, _data):
        return 200, success(archive_preparation(preparation, request.user))
    return action(request, preparation_id, ArchiveSerializer, "seed_archive", perform)


@never_cache
@api_view(["POST"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def trash(request, preparation_id):
    def perform(preparation, _data):
        return 200, success(trash_preparation(preparation, request.user))
    return action(request, preparation_id, ArchiveSerializer, "seed_trash", perform)


@never_cache
@api_view(["POST"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def restore(request, preparation_id):
    def perform(preparation, _data):
        return 200, success(restore_preparation(preparation, request.user))
    return action(request, preparation_id, ArchiveSerializer, "seed_restore", perform)


@never_cache
@api_view(["GET"])
@authentication_classes([AdvertiserSessionAuthentication])
@throttle_classes([])
def history(request, preparation_id):
    advertiser, error = context(request)
    if error:
        return error
    preparation = get_object_or_404(queryset(advertiser), pk=preparation_id)
    rows = preparation.events.all()
    cursor = request.query_params.get("cursor")
    if cursor:
        try:
            marker = signing.loads(cursor, salt="seed-history", max_age=86400)
            rows = rows.filter(
                Q(occurred_at__lt=marker["occurred_at"])
                | Q(occurred_at=marker["occurred_at"], id__lt=marker["id"])
            )
        except signing.BadSignature:
            return seed_error("INVALID_REQUEST", {"cursor": "이력을 처음부터 다시 불러와주세요."})
    rows = list(rows.order_by("-occurred_at", "-id")[:51])
    next_cursor = None
    if len(rows) > 50:
        marker = rows[49]
        next_cursor = signing.dumps(
            {"occurred_at": marker.occurred_at.isoformat(), "id": str(marker.id)},
            salt="seed-history",
        )
        rows = rows[:50]
    return no_store(Response({
        "items": [{"id": str(item.id), "event_type": item.event_type, "occurred_at": item.occurred_at, "public_reason": item.public_reason} for item in rows],
        "next_cursor": next_cursor,
    }))
