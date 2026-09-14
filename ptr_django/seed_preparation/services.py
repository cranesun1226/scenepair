import copy
import hashlib
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.db.models import Max, Q
from django.utils import timezone

from accounts.models import AdvertiserAccount
from creative_agent.models import (
    CreativeApproval,
    CreativeDraft,
    CreativeJob,
    CreativeProject,
    CreativeRevision,
    CreativeRun,
)
from creative_agent.services.common import content_hash
from creative_agent.services.projects import _new_run, snapshot_for
from growth.models import Product

from .models import (
    SeedApprovalBatch,
    SeedApprovalItem,
    SeedAssessment,
    SeedCohort,
    SeedEvent,
    SeedLegacyLink,
    SeedPreparation,
    SeedReview,
    SeedWorkflowOperation,
)
from .validity import SeedValidityError, verify_asset

RIGHTS_NOTICE_VERSION = "creative-assets-2026-09.v1"
APPROVAL_NOTICE_VERSION = "seed-preparation-2026-09.v2"
APPROVAL_NOTICE_BODY = (
    "제품 사실과 자료 권리를 확인하며 선택한 소재가 향후 공개될 수 있음을 이해합니다. "
    "이 확인은 광고 집행 또는 결제 승인이 아닙니다."
)
UNIT_AMOUNT = 10_000
ACTIVE_RUN_STATUSES = [CreativeRun.Status.QUEUED, CreativeRun.Status.RUNNING, CreativeRun.Status.RETRY]


class SeedServiceError(Exception):
    def __init__(self, code, details=None):
        super().__init__(code)
        self.code = code
        self.details = details or {}


def assert_enabled(advertiser):
    # 통합 작업 공간의 저장과 조회는 계정별 베타 플래그에 의존하지 않는다.
    return advertiser


def assert_no_active_enrollment(preparation):
    from seed_enrollment.models import Order

    if Order.objects.filter(preparation=preparation).exclude(status__in=["refunded", "cancelled", "expired", "payment_failed"]).exists():
        raise SeedServiceError("ACTIVE_ENROLLMENT")


def assert_ai_available(advertiser):
    if not settings.AI_CREATIVE_ENABLED or not settings.OPENAI_API_KEY:
        raise SeedServiceError("AI_UNAVAILABLE")
    today = timezone.now().date()
    cost_kinds = {
        CreativeRun.Kind.ANALYZE_ONLY,
        CreativeRun.Kind.GENERATE_FROM_REVIEW,
        CreativeRun.Kind.GENERATE_FROM_ASSESSMENT,
        CreativeRun.Kind.COPY,
        CreativeRun.Kind.IMAGE,
        CreativeRun.Kind.CONCEPT,
    }
    count = SeedWorkflowOperation.objects.filter(
        preparation__advertiser=advertiser,
        action__in=[
            SeedWorkflowOperation.Action.INITIAL,
            SeedWorkflowOperation.Action.REGENERATE,
        ],
        created_at__date=today,
    ).count()
    legacy_count = CreativeRun.objects.filter(
        project__advertiser=advertiser,
        kind__in=cost_kinds,
        created_at__date=today,
    ).count()
    if max(count, legacy_count) >= 10:
        retry_at = timezone.now().replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
        raise SeedServiceError("GENERATION_LIMIT_REACHED", {"retry_at": retry_at.isoformat()})


def record_event(preparation, event_type, *, actor=None, actor_kind="system", before="", reason_code="", **ids):
    identifier = (
        ids.get("operation_id")
        or ids.get("run_id")
        or ids.get("assessment_id")
        or ids.get("review_id")
        or ids.get("batch_id")
    )
    dedupe_key = f"{preparation.id}:{event_type}" + (f":{identifier}" if identifier else "")
    return SeedEvent.objects.get_or_create(
        dedupe_key=dedupe_key,
        defaults={
            "preparation": preparation,
            "actor_kind": actor_kind,
            "actor": actor,
            "event_type": event_type,
            "from_status": before,
            "to_status": preparation.status,
            "input_version": preparation.project.input_version,
            "reason_code": reason_code,
            **ids,
        },
    )[0]


def cohort_snapshot(cohort):
    return {
        "id": str(cohort.id),
        "version": cohort.version,
        "name": cohort.name,
        "stage": cohort.stage,
        "target_customer": cohort.target_customer,
        "problem": cohort.problem,
        "purchase_context": cohort.purchase_context,
        "conversion_difficulty": cohort.conversion_difficulty,
    }


def resolved_product(run):
    manual = run.input_snapshot.get("manual_input", {})
    analysis = run.analysis or {}
    identity = analysis.get("identity", {})
    claims = analysis.get("claims", [])
    benefits = manual.get("benefits") or [
        claim["value"] for claim in claims
        if claim.get("kind") in {"feature", "usp"} and claim.get("verification") != "inferred"
    ][:5]
    return {
        "name": manual.get("product_name") or identity.get("product_name") or "",
        "provider_name": manual.get("provider_name") or "",
        "url": run.input_snapshot.get("source_url", ""),
        "description": manual.get("description") or identity.get("description") or "",
        "target_audience": manual.get("target_audience") or analysis.get("competitive_profile", {}).get("target_customer", ""),
        "benefits": benefits,
        "price_text": manual.get("price_text") or "",
    }


def invalidate_product_state(preparation, *, reason="input_changed"):
    now = timezone.now()
    preparation.reviews.filter(status=SeedReview.Status.PENDING).update(
        status=SeedReview.Status.CANCELLED, decided_at=now, reason_code=reason
    )
    if preparation.current_batch_id:
        revoke_batch(preparation, reason=reason)
    preparation.current_product_review = None
    from .assessment import invalidate_assessments

    invalidate_assessments(preparation, reason)
    preparation.current_product_assessment = None
    preparation.current_batch = None
    preparation.prepared_at = None
    preparation.project.runs.filter(status__in=ACTIVE_RUN_STATUSES).update(
        status=CreativeRun.Status.CANCELLED, completed_at=now, error_code=reason.upper()
    )
    CreativeRevision.objects.filter(
        draft__project=preparation.project, status=CreativeRevision.Status.READY
    ).update(status=CreativeRevision.Status.STALE)
    preparation.workflow_operations.filter(
        status__in=[
            SeedWorkflowOperation.Status.QUEUED,
            SeedWorkflowOperation.Status.RUNNING,
            SeedWorkflowOperation.Status.PAUSED,
        ]
    ).update(status=SeedWorkflowOperation.Status.CANCELLED, failure_reason=reason[:64])
    preparation.auto_continue_authorized_at = None
    preparation.auto_continue_input_version = None
    preparation.automation_state = SeedPreparation.AutomationState.IDLE
    preparation.pause_reason = ""


def create_preparation(user, advertiser, data):
    with transaction.atomic():
        advertiser = AdvertiserAccount.objects.select_for_update().get(pk=advertiser.pk)
        assert_enabled(advertiser)
        represented_products = {
            value
            for product_id, source_product_id in advertiser.seed_preparations.values_list(
                "product_id", "source_product_id"
            )
            for value in (product_id, source_product_id)
            if value
        }
        represented_projects = set(
            advertiser.seed_preparations.values_list("project_id", flat=True)
        ) | set(
            SeedLegacyLink.objects.filter(
                advertiser=advertiser,
                source_project__isnull=False,
                status=SeedLegacyLink.Status.READY,
                preparation__isnull=False,
            ).values_list("source_project_id", flat=True)
        )
        if (
            Product.objects.filter(advertiser=advertiser)
            .exclude(pk__in=represented_products)
            .exclude(pk=data.get("product_id"))
            .exists()
            or CreativeProject.objects.filter(advertiser=advertiser).exclude(
                pk__in=represented_projects
            ).exists()
        ):
            raise SeedServiceError("MIGRATION_IN_PROGRESS")
        if (
            advertiser.seed_preparations.exclude(status__in=["archived", "trashed"]).count()
            >= advertiser.seed_creation_limit
        ):
            raise SeedServiceError("LIMIT_REACHED")
        source = None
        if data.get("product_id"):
            source = Product.objects.filter(pk=data["product_id"], advertiser=advertiser).first()
            if not source:
                raise SeedServiceError("NOT_FOUND")
            if advertiser.seed_preparations.filter(source_product=source).exclude(status__in=["archived", "trashed"]).exists():
                raise SeedServiceError("PREPARATION_EXISTS")
        manual = dict(data.get("manual_input") or {})
        url = data["url"]
        product = Product.objects.create(
            advertiser=advertiser,
            receipt_enabled=False,
            url=url,
            name=manual.get("product_name") or (source.name if source else ""),
            description=manual.get("description") or (source.description if source else ""),
        )
        if source:
            manual.setdefault("product_name", source.name)
            manual.setdefault("description", source.description)
        project = CreativeProject.objects.create(
            advertiser=advertiser,
            product=product,
            source_url=url,
            title=manual.get("product_name") or "새 Seed 광고 준비",
            input_mode=CreativeProject.InputMode.MIXED if manual else CreativeProject.InputMode.URL,
            manual_input=manual,
            destination_config={"mode": "direct_product", "url": url},
            rights_attested_at=timezone.now(),
            rights_notice_version=data["rights_notice_version"],
            created_by=user,
        )
        preparation = SeedPreparation.objects.create(
            advertiser=advertiser,
            product=product,
            source_product=source,
            project=project,
            workflow_version=SeedPreparation.WorkflowVersion.UNIFIED,
            migration_state=SeedPreparation.MigrationState.READY,
        )
        record_event(preparation, "created", actor=user, actor_kind=SeedEvent.ActorKind.USER)
    return preparation


def update_preparation(preparation, data):
    with transaction.atomic():
        AdvertiserAccount.objects.select_for_update().get(pk=preparation.advertiser_id)
        locked = SeedPreparation.objects.select_for_update().select_related("project", "product", "advertiser").get(pk=preparation.pk)
        assert_enabled(locked.advertiser)
        assert_no_active_enrollment(locked)
        if locked.status not in {
            SeedPreparation.Status.DRAFT,
            SeedPreparation.Status.INPUT_REQUIRED,
            SeedPreparation.Status.PRODUCT_CHANGES_REQUESTED,
            SeedPreparation.Status.CREATIVE_EDITING,
            SeedPreparation.Status.PREPARED,
        }:
            raise SeedServiceError("INVALID_STATE")
        project = CreativeProject.objects.select_for_update().get(pk=locked.project_id)
        changed = False
        if "url" in data and data["url"] != project.source_url:
            project.source_url = data["url"]
            project.destination_config = {"mode": "direct_product", "url": data["url"]}
            changed = True
        if "manual_input" in data:
            # 폼이 생략된 선택 필드를 빈 값으로 보내도 실질적인 변경으로 보지 않는다.
            incoming = {key: value for key, value in data["manual_input"].items()
                        if key in project.manual_input or value not in ("", [])}
            merged = {**project.manual_input, **incoming}
            if merged != project.manual_input:
                project.manual_input = merged
                changed = True
        if changed and (
            not data.get("rights_attested")
            or data.get("rights_notice_version") != RIGHTS_NOTICE_VERSION
        ):
            raise SeedServiceError("RIGHTS_REQUIRED")
        if data.get("rights_attested"):
            project.rights_attested_at = timezone.now()
            project.rights_notice_version = data.get("rights_notice_version", RIGHTS_NOTICE_VERSION)
        if not changed:
            return locked
        if locked.status in {"creative_editing", "prepared"} and not data.get("confirm_invalidation"):
            raise SeedServiceError("CONFIRM_INVALIDATION_REQUIRED")
        before = locked.status
        invalidate_product_state(locked)
        project.input_version += 1
        project.lock_version += 1
        project.title = project.manual_input.get("product_name") or project.title
        project.save()
        locked.product.url = project.source_url
        locked.product.name = project.manual_input.get("product_name", "")
        locked.product.description = project.manual_input.get("description", "")
        locked.product.save(update_fields=["url", "name", "description", "updated_at"])
        locked.status = SeedPreparation.Status.DRAFT
        locked.lock_version += 1
        locked.save()
        record_event(locked, "input_updated", before=before, actor_kind=SeedEvent.ActorKind.USER)
    return locked


def _create_operation(preparation, *, action, auto_generate):
    now = timezone.now()
    operation = SeedWorkflowOperation.objects.create(
        preparation=preparation,
        input_version=preparation.project.input_version,
        action=action,
        status=SeedWorkflowOperation.Status.RUNNING,
        auto_generate=auto_generate,
        generation_authorized_at=now,
        authorization_expires_at=now + timedelta(hours=24),
        dedupe_key=f"{preparation.id}:{preparation.project.input_version}:{action}:{now.isoformat()}",
        budget_limit_usd=Decimal(settings.AI_CREATIVE_RUN_BUDGET_USD),
    )
    return operation


def start_analysis(preparation, expected_input_version, *, action="initial", auto_generate=True):
    with transaction.atomic():
        AdvertiserAccount.objects.select_for_update().get(pk=preparation.advertiser_id)
        locked = SeedPreparation.objects.select_for_update().select_related("project", "advertiser").get(pk=preparation.pk)
        assert_enabled(locked.advertiser)
        assert_no_active_enrollment(locked)
        assert_ai_available(locked.advertiser)
        project = CreativeProject.objects.select_for_update().get(pk=locked.project_id)
        allowed_statuses = {"draft", "input_required", "product_changes_requested"}
        if action == SeedWorkflowOperation.Action.REVALIDATE:
            allowed_statuses.add("creative_editing")
        if locked.status not in allowed_statuses:
            raise SeedServiceError("INVALID_STATE")
        if expected_input_version != project.input_version:
            raise SeedServiceError("VERSION_CONFLICT", {"lock_version": locked.lock_version})
        if not project.rights_attested_at or project.rights_notice_version != RIGHTS_NOTICE_VERSION:
            raise SeedServiceError("RIGHTS_REQUIRED")
        if not project.manual_input.get("provider_name"):
            raise SeedServiceError("INVALID_REQUEST", {"provider_name": "제품 제공자를 입력해주세요."})
        operation = None
        if locked.workflow_version == SeedPreparation.WorkflowVersion.UNIFIED:
            operation = _create_operation(
                locked,
                action=action,
                auto_generate=auto_generate,
            )
        before = locked.status
        analysis_snapshot = snapshot_for(project)
        analysis_snapshot["active_cohorts"] = [
            cohort_snapshot(item)
            for item in SeedCohort.objects.filter(status=SeedCohort.Status.ACTIVE).order_by("name", "id")[:100]
        ]
        run = _new_run(
            project,
            CreativeRun.Kind.ANALYZE_ONLY,
            input_snapshot=analysis_snapshot,
            workflow_operation=operation,
        )
        locked.status = SeedPreparation.Status.ANALYZING
        locked.automation_state = SeedPreparation.AutomationState.RUNNING
        locked.pause_reason = ""
        if operation:
            locked.auto_continue_authorized_at = operation.generation_authorized_at
            locked.auto_continue_input_version = project.input_version
        locked.lock_version += 1
        locked.last_error_code = ""
        locked.save()
        record_event(
            locked,
            "analysis_started",
            before=before,
            run_id=run.id,
            operation_id=operation.id if operation else None,
        )
    return locked, run


def resume_workflow(preparation, expected_input_version):
    return start_analysis(
        preparation,
        expected_input_version,
        action=SeedWorkflowOperation.Action.RESUME,
        auto_generate=True,
    )


def request_assessment_review(preparation, data, actor):
    from .assessment import create_exception_review

    allowed_codes = {"LANDING_UNREACHABLE", "COHORT_UNRESOLVED", "RIGHTS_RISK"}
    with transaction.atomic():
        AdvertiserAccount.objects.select_for_update().get(pk=preparation.advertiser_id)
        locked = SeedPreparation.objects.select_for_update().select_related("project").get(
            pk=preparation.pk
        )
        assert_no_active_enrollment(locked)
        if locked.status not in {"input_required", "product_changes_requested"}:
            raise SeedServiceError("INVALID_STATE")
        assessment = SeedAssessment.objects.select_for_update().filter(
            pk=data["assessment_id"],
            preparation=locked,
            input_version=locked.project.input_version,
            invalidated_at__isnull=True,
        ).first()
        if (
            not assessment
            or data["reason_code"] not in allowed_codes
            or data["reason_code"] not in assessment.reason_codes
        ):
            raise SeedServiceError("INVALID_REQUEST")
        review = create_exception_review(locked, assessment)
        review.public_reason = data["description"]
        review.save(update_fields=["public_reason", "updated_at"])
        before = locked.status
        locked.status = SeedPreparation.Status.PRODUCT_REVIEW_PENDING
        locked.automation_state = SeedPreparation.AutomationState.PAUSED
        locked.pause_reason = "REVIEW_REQUIRED"
        locked.lock_version += 1
        locked.save()
        record_event(
            locked,
            "review_requested",
            before=before,
            actor=actor,
            actor_kind=SeedEvent.ActorKind.USER,
            assessment_id=assessment.id,
            review_id=review.id,
            reason_code=data["reason_code"],
        )
    return locked, review


def revalidate_import(preparation, data):
    with transaction.atomic():
        locked = SeedPreparation.objects.select_for_update().select_related(
            "project", "advertiser"
        ).get(pk=preparation.pk)
        if (
            locked.origin != SeedPreparation.Origin.LEGACY_IMPORT
            or locked.status != SeedPreparation.Status.CREATIVE_EDITING
            or data["expected_input_version"] != locked.project.input_version
        ):
            raise SeedServiceError("INVALID_STATE")
        assert_ai_available(locked.advertiser)
        project = CreativeProject.objects.select_for_update().get(pk=locked.project_id)
        project.rights_attested_at = timezone.now()
        project.rights_notice_version = RIGHTS_NOTICE_VERSION
        project.save(update_fields=["rights_attested_at", "rights_notice_version", "updated_at"])
    return start_analysis(
        locked,
        data["expected_input_version"],
        action=SeedWorkflowOperation.Action.REVALIDATE,
        auto_generate=False,
    )


def start_generation(preparation, expected_input_version):
    with transaction.atomic():
        AdvertiserAccount.objects.select_for_update().get(pk=preparation.advertiser_id)
        locked = SeedPreparation.objects.select_for_update(of=("self",)).select_related(
            "project", "advertiser", "current_product_review__cohort"
        ).get(pk=preparation.pk)
        assert_enabled(locked.advertiser)
        assert_no_active_enrollment(locked)
        assert_ai_available(locked.advertiser)
        project = CreativeProject.objects.select_for_update().get(pk=locked.project_id)
        assessment = locked.current_product_assessment
        review = locked.current_product_review
        use_v2 = locked.workflow_version == SeedPreparation.WorkflowVersion.UNIFIED
        basis = assessment if use_v2 else review
        if (
            locked.status != SeedPreparation.Status.CREATIVE_EDITING
            or not basis
            or (use_v2 and assessment.outcome != SeedAssessment.Outcome.PASS)
            or (not use_v2 and review.status != SeedReview.Status.APPROVED)
        ):
            raise SeedServiceError("INVALID_STATE")
        if project.input_version != expected_input_version or basis.input_version != project.input_version:
            raise SeedServiceError("VERSION_CONFLICT")
        if project.drafts.filter(current_revision__status=CreativeRevision.Status.READY, current_revision__input_version=project.input_version).exists():
            raise SeedServiceError("INVALID_STATE", {"message": "실패한 슬롯은 개별 재생성을 이용해주세요."})
        cohort = basis.cohort
        if not cohort or cohort.status != SeedCohort.Status.ACTIVE or cohort.version != basis.cohort_snapshot.get("version"):
            raise SeedServiceError("COHORT_VERSION_CHANGED")
        snapshot = copy.deepcopy(basis.subject_snapshot.get("input_snapshot") or snapshot_for(project))
        snapshot["analysis"] = basis.subject_snapshot.get("analysis", {})
        snapshot["resolved_product"] = basis.subject_snapshot.get("resolved_product", {})
        snapshot["cohort"] = basis.cohort_snapshot
        run = _new_run(
            project,
            CreativeRun.Kind.GENERATE_FROM_ASSESSMENT if use_v2 else CreativeRun.Kind.GENERATE_FROM_REVIEW,
            input_snapshot=snapshot,
        )
        before = locked.status
        locked.status = SeedPreparation.Status.GENERATING
        locked.lock_version += 1
        locked.save()
        record_event(locked, "generation_started", before=before, run_id=run.id)
    return locked, run


def cancel_run(preparation, run_id):
    with transaction.atomic():
        AdvertiserAccount.objects.select_for_update().get(pk=preparation.advertiser_id)
        locked = SeedPreparation.objects.select_for_update().select_related("project").get(pk=preparation.pk)
        assert_no_active_enrollment(locked)
        run = CreativeRun.objects.select_for_update().filter(pk=run_id, project=locked.project).first()
        if not run:
            raise SeedServiceError("NOT_FOUND")
        if run.status in ACTIVE_RUN_STATUSES:
            run.status = CreativeRun.Status.CANCELLED
            run.completed_at = timezone.now()
            run.error_code = "USER_CANCELLED"
            run.save(update_fields=["status", "completed_at", "error_code"])
            run.jobs.filter(status__in=["queued", "running", "retry"]).update(status="cancelled", completed_at=timezone.now())
            before = locked.status
            locked.status = SeedPreparation.Status.INPUT_REQUIRED if run.kind == CreativeRun.Kind.ANALYZE_ONLY else SeedPreparation.Status.CREATIVE_EDITING
            locked.lock_version += 1
            locked.last_error_code = "USER_CANCELLED"
            locked.save()
            record_event(locked, "analysis_finished" if run.kind == CreativeRun.Kind.ANALYZE_ONLY else "generation_finished", before=before, run_id=run.id, reason_code="USER_CANCELLED")
    return locked


def revoke_batch(preparation, *, reason, actor=None):
    batch = preparation.current_batch
    if not batch or batch.revoked_at:
        return None
    now = timezone.now()
    batch.revoked_at = now
    batch.revoke_reason = reason[:64]
    batch.save(update_fields=["revoked_at", "revoke_reason", "updated_at"])
    CreativeApproval.objects.filter(seed_item__batch=batch, revoked_at__isnull=True).update(
        revoked_at=now, revoke_reason=reason[:64]
    )
    return batch


def cancel_review(preparation, review_id, actor):
    with transaction.atomic():
        AdvertiserAccount.objects.select_for_update().get(pk=preparation.advertiser_id)
        locked = SeedPreparation.objects.select_for_update(of=("self",)).select_related("project", "current_batch").get(pk=preparation.pk)
        assert_no_active_enrollment(locked)
        review = SeedReview.objects.select_for_update().filter(pk=review_id, preparation=locked, status="pending").first()
        if not review:
            raise SeedServiceError("REVIEW_ALREADY_DECIDED")
        before = locked.status
        review.status = SeedReview.Status.CANCELLED
        review.decided_at = timezone.now()
        review.reason_code = "USER_CANCELLED"
        review.save()
        if review.kind == SeedReview.Kind.PRODUCT:
            locked.status = SeedPreparation.Status.DRAFT
            locked.current_product_review = None
        else:
            revoke_batch(locked, reason="user_cancelled", actor=actor)
            locked.current_batch = None
            locked.prepared_at = None
            locked.status = SeedPreparation.Status.CREATIVE_EDITING
        locked.lock_version += 1
        locked.save()
        record_event(locked, "approval_revoked" if review.kind == "creative" else "product_review_cancelled", before=before, actor=actor, actor_kind=SeedEvent.ActorKind.USER, review_id=review.id)
    return locked


def edit_draft(preparation, draft_id, data, actor):
    with transaction.atomic():
        AdvertiserAccount.objects.select_for_update().get(pk=preparation.advertiser_id)
        locked = SeedPreparation.objects.select_for_update().select_related("project").get(pk=preparation.pk)
        assert_enabled(locked.advertiser)
        assert_no_active_enrollment(locked)
        if locked.status not in {"creative_editing", "prepared", "creative_review_pending"}:
            raise SeedServiceError("INVALID_STATE")
        project = CreativeProject.objects.select_for_update().get(pk=locked.project_id)
        if project.runs.filter(status__in=ACTIVE_RUN_STATUSES).exists():
            raise SeedServiceError("ACTIVE_RUN_EXISTS")
        draft = CreativeDraft.objects.select_for_update(of=("self",)).select_related(
            "current_revision__final_asset", "current_revision__background_asset"
        ).filter(pk=draft_id, project=project).first()
        if not draft:
            raise SeedServiceError("NOT_FOUND")
        base = draft.current_revision
        if not base or base.status != CreativeRevision.Status.READY or str(base.id) != str(data["base_revision_id"]):
            raise SeedServiceError("APPROVAL_STALE")
        payload = copy.deepcopy(base.payload)
        payload.setdefault("copy", {}).update(data.get("copy") or {})
        payload.setdefault("image_copy", {}).update(data.get("image_copy") or {})
        if payload == base.payload:
            return locked, base, None
        invalidate_creative_approval(locked, data, actor)
        run = _new_run(
            project,
            CreativeRun.Kind.RENDER,
            target_draft=draft,
            base_revision=base,
            input_snapshot={**base.payload, "edits": {**data, "base_revision_id": str(base.id)}},
        )
        before = locked.status
        locked.status = SeedPreparation.Status.GENERATING
        locked.automation_state = SeedPreparation.AutomationState.RUNNING
        locked.pause_reason = ""
        locked.lock_version += 1
        locked.save()
        record_event(
            locked,
            "generation_started",
            before=before,
            actor=actor,
            actor_kind=SeedEvent.ActorKind.USER,
            run_id=run.id,
        )
        return locked, None, run


def regenerate_draft(preparation, draft_id, data, actor):
    with transaction.atomic():
        AdvertiserAccount.objects.select_for_update().get(pk=preparation.advertiser_id)
        locked = SeedPreparation.objects.select_for_update(of=("self",)).select_related(
            "project", "advertiser", "current_product_review__cohort"
        ).get(pk=preparation.pk)
        assert_enabled(locked.advertiser)
        assert_no_active_enrollment(locked)
        assert_ai_available(locked.advertiser)
        if locked.status not in {"creative_editing", "prepared", "creative_review_pending"} or not locked.current_product_review_id:
            if not (
                locked.workflow_version == SeedPreparation.WorkflowVersion.UNIFIED
                and locked.status in {"creative_editing", "prepared", "creative_review_pending"}
                and locked.current_product_assessment_id
            ):
                raise SeedServiceError("INVALID_STATE")
        project = CreativeProject.objects.select_for_update().get(pk=locked.project_id)
        draft = CreativeDraft.objects.select_for_update().filter(pk=draft_id, project=project).first()
        if not draft:
            raise SeedServiceError("NOT_FOUND")
        base = None
        if data.get("base_revision_id"):
            base = CreativeRevision.objects.filter(pk=data["base_revision_id"], draft=draft).first()
            if not base or draft.current_revision_id != base.id:
                raise SeedServiceError("APPROVAL_STALE")
        elif draft.current_revision_id:
            raise SeedServiceError("APPROVAL_STALE")
        if not base and data["scope"] != "concept":
            raise SeedServiceError("INVALID_REQUEST", {"scope": "결과가 없는 슬롯은 새 방향으로 다시 만들어주세요."})
        kind = {
            "copy": CreativeRun.Kind.COPY,
            "image": CreativeRun.Kind.IMAGE,
            "concept": CreativeRun.Kind.CONCEPT,
        }[data["scope"]]
        basis = (
            locked.current_product_assessment
            if locked.workflow_version == SeedPreparation.WorkflowVersion.UNIFIED
            else locked.current_product_review
        )
        snapshot = copy.deepcopy(basis.subject_snapshot.get("input_snapshot", {}))
        snapshot.update({
            "analysis": basis.subject_snapshot.get("analysis", {}),
            "resolved_product": basis.subject_snapshot.get("resolved_product", {}),
            "cohort": basis.cohort_snapshot,
            "instruction": data.get("instruction", ""),
            "scope": data["scope"],
        })
        invalidate_creative_approval(locked, data, actor)
        run = _new_run(project, kind, target_draft=draft, base_revision=base, input_snapshot=snapshot)
        before = locked.status
        locked.status = SeedPreparation.Status.GENERATING
        locked.automation_state = SeedPreparation.AutomationState.RUNNING
        locked.lock_version += 1
        locked.save()
        record_event(locked, "generation_started", before=before, actor=actor, actor_kind=SeedEvent.ActorKind.USER, run_id=run.id)
    return locked, run


def approve_revisions(preparation, data, actor):
    with transaction.atomic():
        AdvertiserAccount.objects.select_for_update().get(pk=preparation.advertiser_id)
        locked = SeedPreparation.objects.select_for_update(of=("self",)).select_related(
            "project", "product", "current_product_review__cohort",
            "current_product_assessment__cohort",
        ).get(pk=preparation.pk)
        assert_enabled(locked.advertiser)
        assert_no_active_enrollment(locked)
        project = CreativeProject.objects.select_for_update().get(pk=locked.project_id)
        use_v2 = locked.workflow_version == SeedPreparation.WorkflowVersion.UNIFIED
        basis = locked.current_product_assessment if use_v2 else locked.current_product_review
        if locked.status != SeedPreparation.Status.CREATIVE_EDITING or not basis:
            raise SeedServiceError("INVALID_STATE")
        expected_notice = APPROVAL_NOTICE_VERSION if use_v2 else "seed-preparation-2026-09.v1"
        if data["notice_version"] != expected_notice:
            raise SeedServiceError("NOTICE_STALE")
        expected_basis_id = data.get("product_assessment_id") if use_v2 else data.get("product_review_id")
        if (
            data["expected_input_version"] != project.input_version
            or str(basis.id) != str(expected_basis_id)
            or (use_v2 and basis.outcome != SeedAssessment.Outcome.PASS)
            or basis.input_version != project.input_version
        ):
            raise SeedServiceError("APPROVAL_STALE")
        if not project.rights_attested_at or project.rights_notice_version != RIGHTS_NOTICE_VERSION:
            raise SeedServiceError("RIGHTS_REQUIRED")
        cohort = basis.cohort
        if not cohort or cohort.status != "active" or basis.cohort_snapshot.get("version") != cohort.version:
            raise SeedServiceError("COHORT_VERSION_CHANGED")
        revisions = list(
            CreativeRevision.objects.select_for_update(of=("self",)).select_related("draft", "final_asset")
            .filter(pk__in=data["revision_ids"], draft__project=project)
            .order_by("draft__slot")
        )
        if len(revisions) != len(data["revision_ids"]):
            raise SeedServiceError("NOT_FOUND")
        for revision in revisions:
            destination = revision.payload.get("destination", {})
            copy_payload = revision.payload.get("copy", {})
            if (
                revision.status != CreativeRevision.Status.READY
                or revision.input_version != project.input_version
                or revision.draft.current_revision_id != revision.id
                or not revision.final_asset_id
                or revision.final_asset.status != "ready"
                or (revision.final_asset.width, revision.final_asset.height) != (1440, 1800)
                or revision.final_asset.usage != "creative_allowed"
                or revision.final_asset.rights_basis == "unknown"
                or copy_payload.get("cta") != "LEARN_MORE"
                or destination.get("mode") != "direct_product"
                or destination.get("url") != basis.subject_snapshot["resolved_product"]["url"]
            ):
                raise SeedServiceError("APPROVAL_STALE")
            try:
                verify_asset(revision.final_asset)
            except SeedValidityError as exc:
                raise SeedServiceError(exc.code, exc.details) from exc
        sequence = (locked.approval_batches.aggregate(value=Max("sequence"))["value"] or 0) + 1
        creative_assessments = []
        if use_v2:
            for revision in revisions:
                assessment = (
                    SeedAssessment.objects.select_for_update()
                    .filter(
                        preparation=locked,
                        stage=SeedAssessment.Stage.CREATIVE,
                        revision=revision,
                        input_version=project.input_version,
                        invalidated_at__isnull=True,
                    )
                    .order_by("-created_at")
                    .first()
                )
                if (
                    not assessment
                    or assessment.subject_snapshot.get("revision_hash") != revision.content_hash
                ):
                    raise SeedServiceError(
                        "VALIDATION_FAILED", {"revision_id": str(revision.id)}
                    )
                if assessment.outcome == SeedAssessment.Outcome.BLOCK:
                    raise SeedServiceError(
                        "VALIDATION_FAILED",
                        {
                            "revision_id": str(revision.id),
                            "reason_codes": assessment.reason_codes,
                        },
                    )
                if assessment.outcome not in {
                    SeedAssessment.Outcome.PASS,
                    SeedAssessment.Outcome.REVIEW_REQUIRED,
                }:
                    raise SeedServiceError("APPROVAL_STALE")
                creative_assessments.append(assessment)
        product = basis.subject_snapshot["resolved_product"]
        items = [
            {
                "slot": revision.draft.slot,
                "revision_id": str(revision.id),
                "revision_hash": revision.content_hash,
                "payload": revision.payload,
                "asset_id": str(revision.final_asset_id),
                "asset_sha256": revision.final_asset.sha256,
                "asset_width": revision.final_asset.width,
                "asset_height": revision.final_asset.height,
                "destination_url": product["url"],
            }
            for revision in revisions
        ]
        budget = {
            "version": "seed-preparation-v1", "currency": "KRW", "unit_amount": UNIT_AMOUNT,
            "selected_count": len(items), "total_amount": UNIT_AMOUNT * len(items),
            "charged_amount": 0, "is_payment_authorization": False,
        }
        snapshot = {
            "schema_version": 2 if use_v2 else 1,
            "workflow_version": locked.workflow_version,
            "scope": "seed_preparation", "preparation_id": str(locked.id),
            "product_id": str(locked.product_id), "input_version": project.input_version,
            "product": {key: product[key] for key in ("name", "provider_name", "url")},
            "product_review_id": None if use_v2 else str(basis.id),
            "product_assessment_id": str(basis.id) if use_v2 else None,
            "cohort": basis.cohort_snapshot,
            "stage": "seed", "budget_notice": budget, "notice_version": data["notice_version"],
            "confirmations": data["confirmations"], "items": items,
        }
        batch = SeedApprovalBatch.objects.create(
            preparation=locked, sequence=sequence, input_version=project.input_version,
            schema_version=2 if use_v2 else 1,
            product_review=None if use_v2 else basis,
            product_assessment=basis if use_v2 else None,
            snapshot=snapshot,
            snapshot_hash=content_hash(snapshot),
            notice_version=data["notice_version"],
            notice_hash=hashlib.sha256(APPROVAL_NOTICE_BODY.encode()).hexdigest(),
            confirmations=copy.deepcopy(data["confirmations"]),
            approved_by=actor,
        )
        for index, (revision, item) in enumerate(zip(revisions, items, strict=True)):
            approval_snapshot = {**snapshot, "items": [item]}
            approval = CreativeApproval.objects.create(
                project=project, revision=revision, snapshot=approval_snapshot,
                snapshot_hash=content_hash(approval_snapshot),
                approved_by=actor, expires_at=None, scope=CreativeApproval.Scope.SEED_PREPARATION,
            )
            SeedApprovalItem.objects.create(
                batch=batch,
                approval=approval,
                slot=revision.draft.slot,
                assessment=creative_assessments[index] if use_v2 else None,
            )
        before = locked.status
        locked.current_batch = batch
        needs_review = use_v2 and any(
            assessment.outcome == SeedAssessment.Outcome.REVIEW_REQUIRED
            for assessment in creative_assessments
        )
        creative_review = None
        if not use_v2 or needs_review:
            creative_review = SeedReview.objects.create(
                preparation=locked,
                kind=SeedReview.Kind.CREATIVE,
                input_version=project.input_version,
                batch=batch,
                assessment=(
                    next(
                        item for item in creative_assessments
                        if item.outcome == SeedAssessment.Outcome.REVIEW_REQUIRED
                    )
                    if needs_review else None
                ),
                subject_snapshot=copy.deepcopy(snapshot),
                subject_hash=batch.snapshot_hash,
                reason_codes=(
                    [
                        code
                        for item in creative_assessments
                        if item.outcome == SeedAssessment.Outcome.REVIEW_REQUIRED
                        for code in item.reason_codes
                    ]
                    if needs_review else []
                ),
            )
            locked.status = SeedPreparation.Status.CREATIVE_REVIEW_PENDING
        else:
            locked.status = SeedPreparation.Status.PREPARED
            locked.prepared_at = timezone.now()
            locked.automation_state = SeedPreparation.AutomationState.FINISHED
            readiness = {
                "schema_version": 2,
                "product_assessment_id": str(basis.id),
                "product_assessment_hash": basis.subject_hash,
                "items": [
                    {
                        "slot": item["slot"],
                        "revision_hash": item["revision_hash"],
                        "asset_sha256": item["asset_sha256"],
                        "assessment_id": str(assessment.id),
                        "assessment_hash": assessment.subject_hash,
                    }
                    for item, assessment in zip(items, creative_assessments, strict=True)
                ],
            }
            batch.readiness_snapshot = readiness
            batch.readiness_hash = content_hash(readiness)
            batch.save(update_fields=["readiness_snapshot", "readiness_hash", "updated_at"])
        locked.lock_version += 1
        locked.save()
        record_event(
            locked,
            "approval_confirmed" if use_v2 and not needs_review else "approval_submitted",
            before=before,
            actor=actor,
            actor_kind=SeedEvent.ActorKind.USER,
            batch_id=batch.id,
            review_id=creative_review.id if creative_review else None,
        )
        if locked.status == SeedPreparation.Status.PREPARED:
            record_event(
                locked,
                "prepared",
                actor=actor,
                actor_kind=SeedEvent.ActorKind.USER,
                batch_id=batch.id,
            )
    return locked, batch


def revoke_approval(preparation, batch_id, reason, actor):
    with transaction.atomic():
        AdvertiserAccount.objects.select_for_update().get(pk=preparation.advertiser_id)
        locked = SeedPreparation.objects.select_for_update(of=("self",)).select_related("current_batch", "project").get(pk=preparation.pk)
        assert_no_active_enrollment(locked)
        if locked.status not in {SeedPreparation.Status.CREATIVE_REVIEW_PENDING, SeedPreparation.Status.PREPARED} or str(locked.current_batch_id) != str(batch_id):
            raise SeedServiceError("INVALID_STATE")
        before = locked.status
        batch = revoke_batch(locked, reason="user_revoked", actor=actor)
        locked.reviews.filter(kind="creative", status="pending").update(status="cancelled", decided_at=timezone.now(), public_reason=reason)
        locked.current_batch = None
        locked.prepared_at = None
        locked.status = SeedPreparation.Status.CREATIVE_EDITING
        locked.lock_version += 1
        locked.save()
        record_event(locked, "approval_revoked", before=before, actor=actor, actor_kind=SeedEvent.ActorKind.USER, batch_id=batch.id if batch else batch_id, reason_code="USER_REVOKED")
    return locked


def invalidate_creative_approval(preparation, data, actor):
    """제품 판정과 기존 소재는 유지하고, 실제 소재 변경 시 최종 승인만 해제한다."""
    if preparation.status not in {"prepared", "creative_review_pending"}:
        return
    if not data.get("confirm_invalidation"):
        raise SeedServiceError("CONFIRM_INVALIDATION_REQUIRED")
    before = preparation.status
    revoke_batch(preparation, reason="creative_edited", actor=actor)
    preparation.reviews.filter(kind="creative", status="pending").update(
        status="cancelled", decided_at=timezone.now(), reason_code="CREATIVE_EDITED"
    )
    preparation.current_batch = None
    preparation.prepared_at = None
    record_event(preparation, "creative_edit_started", before=before, actor=actor,
                 actor_kind=SeedEvent.ActorKind.USER)


def edit_product(preparation):
    """기존 진입 API는 권한만 확인한다. 무효화는 제품 변경 저장과 함께 수행한다."""
    assert_no_active_enrollment(preparation)
    if preparation.status not in {"creative_editing", "prepared"}:
        raise SeedServiceError("INVALID_STATE")
    return preparation


def park_preparation(preparation, actor, *, trash=False):
    with transaction.atomic():
        AdvertiserAccount.objects.select_for_update().get(pk=preparation.advertiser_id)
        locked = SeedPreparation.objects.select_for_update(of=("self",)).select_related(
            "project", "current_batch"
        ).get(pk=preparation.pk)
        assert_no_active_enrollment(locked)
        target = "trashed" if trash else "archived"
        if locked.content_purged_at or (locked.status == "trashed" and not trash):
            raise SeedServiceError("INVALID_STATE")
        if locked.status == target:
            return locked
        before = locked.status
        if before != "archived":
            locked.restore_status = {
                "analyzing": "input_required", "product_review_pending": "draft",
                "generating": "creative_editing", "creative_review_pending": "creative_editing",
                "prepared": "creative_editing",
            }.get(before, before)
        now = timezone.now()
        # 보관은 제품 판정·완성 소재를 지우지 않으며 진행 중 작업과 최종 승인만 종료한다.
        revoke_batch(locked, reason=target, actor=actor)
        locked.current_batch = None
        locked.prepared_at = None
        locked.reviews.filter(status="pending").update(
            status="cancelled", decided_at=now, reason_code=target.upper()
        )
        if before == "product_review_pending":
            locked.current_product_review = None
        CreativeJob.objects.filter(run__project=locked.project, status__in=["queued", "running", "retry"]).update(
            status="cancelled", completed_at=now, lease_token=None, lease_expires_at=None
        )
        locked.project.runs.filter(status__in=ACTIVE_RUN_STATUSES).update(
            status="cancelled", completed_at=now, error_code=target.upper()
        )
        locked.workflow_operations.filter(status__in=["queued", "running", "paused"]).update(
            status="cancelled", failure_reason=target.upper()
        )
        locked.auto_continue_authorized_at = None
        locked.auto_continue_input_version = None
        locked.automation_state = "idle"
        locked.pause_reason = ""
        locked.status = target
        if trash:
            locked.trashed_at = now
            locked.purge_after = now + timedelta(days=30)
        else:
            locked.archived_at = now
        locked.lock_version += 1
        locked.save()
        record_event(locked, target, before=before, actor=actor, actor_kind=SeedEvent.ActorKind.USER)
    return locked


def archive_preparation(preparation, actor):
    return park_preparation(preparation, actor)


def trash_preparation(preparation, actor):
    return park_preparation(preparation, actor, trash=True)


def restore_preparation(preparation, actor):
    with transaction.atomic():
        advertiser = AdvertiserAccount.objects.select_for_update().get(pk=preparation.advertiser_id)
        locked = SeedPreparation.objects.select_for_update(of=("self",)).select_related("project").get(pk=preparation.pk)
        assert_no_active_enrollment(locked)
        if locked.status not in {"archived", "trashed"}:
            raise SeedServiceError("INVALID_STATE")
        if locked.content_purged_at or (locked.purge_after and locked.purge_after <= timezone.now()):
            raise SeedServiceError("RESTORE_EXPIRED")
        active = advertiser.seed_preparations.exclude(status__in=["archived", "trashed"])
        if active.count() >= advertiser.seed_creation_limit:
            raise SeedServiceError("LIMIT_REACHED")
        duplicate = Q(product_id=locked.product_id)
        if locked.source_product_id:
            duplicate |= Q(source_product_id=locked.source_product_id)
        if active.filter(duplicate).exists():
            raise SeedServiceError("PREPARATION_EXISTS")
        before = locked.status
        target = locked.restore_status
        if target not in {"draft", "input_required", "product_changes_requested", "creative_editing", "rejected"}:
            target = "draft"
        if target == "creative_editing":
            basis = locked.current_product_assessment or locked.current_product_review
            if not basis or basis.input_version != locked.project.input_version or getattr(basis, "invalidated_at", None):
                target = "draft"
        locked.status = target
        locked.archived_at = None
        locked.trashed_at = None
        locked.purge_after = None
        locked.lock_version += 1
        locked.save()
        record_event(locked, "restored", before=before, actor=actor, actor_kind=SeedEvent.ActorKind.USER)
    return locked


def decide_review(review_id, *, actor, expected_lock_version, subject_hash, decision, checklist,
                  cohort=None, cohort_version=None, public_reason="", internal_note="",
                  requested_fields=None, return_to="", problem_revision_ids=None, reason_code=""):
    requested_fields = requested_fields or []
    problem_revision_ids = problem_revision_ids or []
    with transaction.atomic():
        preparation_id = SeedReview.objects.values_list("preparation_id", flat=True).get(pk=review_id)
        advertiser_id = SeedPreparation.objects.values_list("advertiser_id", flat=True).get(pk=preparation_id)
        AdvertiserAccount.objects.select_for_update().get(pk=advertiser_id)
        SeedPreparation.objects.select_for_update().get(pk=preparation_id)
        review = SeedReview.objects.select_for_update(of=("self",)).select_related(
            "preparation__advertiser__owner_user", "preparation__project", "batch", "cohort"
        ).get(pk=review_id)
        preparation = SeedPreparation.objects.select_for_update(of=("self",)).select_related(
            "project", "current_batch", "current_product_review"
        ).get(pk=review.preparation_id)
        assert_no_active_enrollment(preparation)
        if actor == preparation.advertiser.owner_user:
            raise SeedServiceError("INVALID_REQUEST", {"reviewer": "자신의 준비 건은 검토할 수 없습니다."})
        if review.status != SeedReview.Status.PENDING:
            raise SeedServiceError("REVIEW_ALREADY_DECIDED")
        if preparation.lock_version != expected_lock_version or review.subject_hash != subject_hash:
            raise SeedServiceError("VERSION_CONFLICT", {"lock_version": preparation.lock_version})
        if decision not in {"approve", "request_changes", "reject"}:
            raise SeedServiceError("INVALID_REQUEST")
        if len(public_reason) > 1500 or len(internal_note) > 3000:
            raise SeedServiceError("INVALID_REQUEST")
        before = preparation.status
        now = timezone.now()
        if review.kind == SeedReview.Kind.PRODUCT:
            if preparation.status != SeedPreparation.Status.PRODUCT_REVIEW_PENDING:
                raise SeedServiceError("INVALID_STATE")
            if decision == "approve":
                required = {"landing", "category", "evidence", "comparability"}
                if set(checklist) != required or not all(checklist.values()) or not cohort or not (10 <= len(public_reason) <= 1000):
                    raise SeedServiceError("INVALID_REQUEST", {"decision": "체크리스트, 경쟁군과 선택 이유를 확인해주세요."})
                if cohort.status != SeedCohort.Status.ACTIVE or cohort.version != cohort_version:
                    raise SeedServiceError("COHORT_VERSION_CHANGED")
                review.status = SeedReview.Status.APPROVED
                review.cohort = cohort
                review.cohort_snapshot = cohort_snapshot(cohort)
                if review.assessment_id:
                    assessment = SeedAssessment.objects.create(
                        preparation=preparation,
                        stage=SeedAssessment.Stage.PRODUCT,
                        origin=SeedAssessment.Origin.STAFF,
                        outcome=SeedAssessment.Outcome.PASS,
                        input_version=review.input_version,
                        analysis_run=review.analysis_run,
                        subject_snapshot=review.subject_snapshot,
                        subject_hash=review.subject_hash,
                        policy_version=review.assessment.policy_version,
                        reason_codes=[],
                        evidence=review.assessment.evidence,
                        cohort=cohort,
                        cohort_snapshot=review.cohort_snapshot,
                        review=review,
                        supersedes=review.assessment,
                        decision_key=str(review.id),
                    )
                    preparation.current_product_assessment = assessment
                    preparation.current_product_review = None
                    operation = preparation.workflow_operations.filter(
                        input_version=preparation.project.input_version,
                        authorization_expires_at__gt=now,
                        status__in=[
                            SeedWorkflowOperation.Status.RUNNING,
                            SeedWorkflowOperation.Status.PAUSED,
                        ],
                    ).filter(
                        Q(action=SeedWorkflowOperation.Action.REVALIDATE)
                        | Q(auto_generate=True)
                    ).order_by("-created_at").first()
                    if operation:
                        snapshot = copy.deepcopy(
                            assessment.subject_snapshot.get("input_snapshot", {})
                        )
                        snapshot.update(
                            {
                                "analysis": assessment.subject_snapshot.get("analysis", {}),
                                "resolved_product": assessment.subject_snapshot.get(
                                    "resolved_product", {}
                                ),
                                "cohort": assessment.cohort_snapshot,
                            }
                        )
                        generation = _new_run(
                            preparation.project,
                            CreativeRun.Kind.GENERATE_FROM_ASSESSMENT,
                            input_snapshot=snapshot,
                            workflow_operation=operation,
                        )
                        if operation.action == SeedWorkflowOperation.Action.REVALIDATE:
                            from creative_agent.services.pipeline import enqueue

                            generation.jobs.all().delete()
                            generation.input_snapshot["revalidate_only"] = True
                            generation.stage = CreativeRun.Stage.VALIDATE
                            generation.save(update_fields=["input_snapshot", "stage"])
                            drafts = preparation.project.drafts.filter(
                                current_revision__isnull=False,
                                current_revision__input_version=preparation.project.input_version,
                            )
                            for draft in drafts:
                                enqueue(generation, CreativeJob.Kind.VALIDATE, draft=draft)
                            if not drafts.exists():
                                enqueue(generation, CreativeJob.Kind.FINALIZE)
                        operation.status = SeedWorkflowOperation.Status.RUNNING
                        operation.failure_reason = ""
                        operation.save(
                            update_fields=["status", "failure_reason", "updated_at"]
                        )
                        preparation.status = SeedPreparation.Status.GENERATING
                        preparation.automation_state = SeedPreparation.AutomationState.RUNNING
                        preparation.pause_reason = ""
                        record_event(
                            preparation,
                            "generation_started",
                            actor=actor,
                            actor_kind=SeedEvent.ActorKind.STAFF,
                            run_id=generation.id,
                            assessment_id=assessment.id,
                            operation_id=operation.id,
                        )
                    else:
                        preparation.status = SeedPreparation.Status.CREATIVE_EDITING
                        preparation.automation_state = SeedPreparation.AutomationState.PAUSED
                        preparation.pause_reason = "CONTINUE_AUTHORIZATION_REQUIRED"
                else:
                    preparation.workflow_version = SeedPreparation.WorkflowVersion.LEGACY
                    preparation.current_product_review = review
                    preparation.status = SeedPreparation.Status.CREATIVE_EDITING
            elif decision == "request_changes":
                allowed = {"product_name", "provider_name", "description", "target_audience", "price_text", "benefits", "desired_direction", "url"}
                if not (10 <= len(public_reason) <= 1500) or not (1 <= len(requested_fields) <= 10) or not set(requested_fields) <= allowed:
                    raise SeedServiceError("INVALID_REQUEST", {"requested_fields": "보완할 입력 항목과 공개 사유를 확인해주세요."})
                review.status = SeedReview.Status.CHANGES_REQUESTED
                review.requested_fields = requested_fields
                preparation.status = SeedPreparation.Status.PRODUCT_CHANGES_REQUESTED
            else:
                allowed_codes = {"unsupported_category", "prohibited_product", "unverifiable_product", "rights_unresolved"}
                if reason_code not in allowed_codes or not (10 <= len(public_reason) <= 1500):
                    raise SeedServiceError("INVALID_REQUEST", {"reason_code": "거절 코드와 공개 사유를 확인해주세요."})
                review.status = SeedReview.Status.REJECTED
                preparation.status = SeedPreparation.Status.REJECTED
        else:
            if preparation.status != SeedPreparation.Status.CREATIVE_REVIEW_PENDING or preparation.current_batch_id != review.batch_id:
                raise SeedServiceError("INVALID_STATE")
            batch = SeedApprovalBatch.objects.select_for_update().get(pk=review.batch_id)
            if batch.revoked_at or batch.snapshot_hash != subject_hash or batch.input_version != preparation.project.input_version:
                raise SeedServiceError("APPROVAL_STALE")
            product_basis = (
                batch.product_assessment
                if batch.schema_version == 2
                else batch.product_review
            )
            master = product_basis.cohort
            version = product_basis.cohort_snapshot.get("version")
            if not master or master.status != SeedCohort.Status.ACTIVE or master.version != version:
                raise SeedServiceError("COHORT_VERSION_CHANGED")
            revision_ids = {item["revision_id"] for item in batch.snapshot.get("items", [])}
            if decision == "approve":
                if set(checklist) != revision_ids or any(
                    set(value) != {"facts", "rights", "destination", "provider_identity"} or not all(value.values())
                    for value in checklist.values()
                ):
                    raise SeedServiceError("INVALID_REQUEST", {"checklist": "모든 승인 소재의 검토 항목을 통과시켜주세요."})
                if batch.schema_version == 2:
                    for item in batch.items.select_for_update().select_related(
                        "assessment", "approval__revision__final_asset"
                    ):
                        original = item.assessment
                        if not original or original.outcome not in {
                            SeedAssessment.Outcome.PASS,
                            SeedAssessment.Outcome.REVIEW_REQUIRED,
                        }:
                            raise SeedServiceError("APPROVAL_STALE")
                        revision = item.approval.revision
                        try:
                            verify_asset(revision.final_asset)
                        except SeedValidityError as exc:
                            raise SeedServiceError(exc.code, exc.details) from exc
                        if original.outcome == SeedAssessment.Outcome.REVIEW_REQUIRED:
                            staff_assessment = SeedAssessment.objects.create(
                                preparation=preparation,
                                stage=SeedAssessment.Stage.CREATIVE,
                                origin=SeedAssessment.Origin.STAFF,
                                outcome=SeedAssessment.Outcome.PASS,
                                input_version=original.input_version,
                                revision=revision,
                                subject_snapshot=original.subject_snapshot,
                                subject_hash=original.subject_hash,
                                policy_version=original.policy_version,
                                reason_codes=[],
                                evidence=original.evidence,
                                review=review,
                                supersedes=original,
                                decision_key=str(review.id),
                            )
                            item.assessment = staff_assessment
                            item.save(update_fields=["assessment", "updated_at"])
                    readiness = {
                        "schema_version": 2,
                        "product_assessment_id": str(batch.product_assessment_id),
                        "product_assessment_hash": batch.product_assessment.subject_hash,
                        "items": [
                            {
                                "slot": item.slot,
                                "revision_hash": item.approval.revision.content_hash,
                                "asset_sha256": item.approval.revision.final_asset.sha256,
                                "assessment_id": str(item.assessment_id),
                                "assessment_hash": item.assessment.subject_hash,
                            }
                            for item in batch.items.select_related(
                                "assessment", "approval__revision__final_asset"
                            ).order_by("slot")
                        ],
                    }
                    batch.readiness_snapshot = readiness
                    batch.readiness_hash = content_hash(readiness)
                    batch.save(
                        update_fields=["readiness_snapshot", "readiness_hash", "updated_at"]
                    )
                review.status = SeedReview.Status.APPROVED
                preparation.status = SeedPreparation.Status.PREPARED
                preparation.prepared_at = now
            elif decision == "request_changes":
                if return_to not in {"creative", "product"} or not (10 <= len(public_reason) <= 1500):
                    raise SeedServiceError("INVALID_REQUEST")
                if return_to == "creative" and (not problem_revision_ids or not set(problem_revision_ids) <= revision_ids):
                    raise SeedServiceError("INVALID_REQUEST", {"problem_revision_ids": "보완할 소재를 선택해주세요."})
                review.status = SeedReview.Status.CHANGES_REQUESTED
                review.return_to = return_to
                review.problem_revision_ids = problem_revision_ids
                revoke_batch(preparation, reason=f"review_changes_{return_to}")
                preparation.current_batch = None
                preparation.prepared_at = None
                if return_to == "product":
                    preparation.current_product_review = None
                    preparation.status = SeedPreparation.Status.PRODUCT_CHANGES_REQUESTED
                else:
                    preparation.status = SeedPreparation.Status.CREATIVE_EDITING
            else:
                allowed_codes = {"prohibited_product", "rights_unresolved"}
                if reason_code not in allowed_codes or not (10 <= len(public_reason) <= 1500):
                    raise SeedServiceError("INVALID_REQUEST")
                review.status = SeedReview.Status.REJECTED
                revoke_batch(preparation, reason="review_rejected")
                preparation.current_batch = None
                preparation.prepared_at = None
                preparation.status = SeedPreparation.Status.REJECTED
        review.checklist = checklist
        review.public_reason = public_reason
        review.internal_note = internal_note
        review.reason_code = reason_code
        review.decided_at = now
        review.decided_by = actor
        review.save()
        preparation.lock_version += 1
        preparation.save()
        event_type = "product_review_decided" if review.kind == "product" else "creative_review_decided"
        record_event(preparation, event_type, before=before, actor=actor, actor_kind=SeedEvent.ActorKind.STAFF, review_id=review.id, reason_code=reason_code)
        if preparation.status == SeedPreparation.Status.PREPARED:
            record_event(preparation, "prepared", actor=actor, actor_kind=SeedEvent.ActorKind.STAFF, review_id=review.id)
    return review, preparation
