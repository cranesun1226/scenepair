from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from accounts.models import AdvertiserAccount
from creative_agent.models import (
    CreativeApproval,
    CreativeJob,
    CreativeProject,
    CreativeRegistration,
    CreativeRevision,
    CreativeRun,
)
from growth.models import Product

from .common import content_hash


class CreativeServiceError(Exception):
    def __init__(self, code, details=None):
        super().__init__(code)
        self.code = code
        self.details = details or {}


def snapshot_for(project):
    return {
        "schema_version": 1,
        "project_id": str(project.id),
        "product_id": str(project.product_id) if project.product_id else None,
        "source_url": project.source_url,
        "manual_input": project.manual_input,
        "destination_config": project.destination_config,
        "input_version": project.input_version,
        "rights_attested_at": (
            project.rights_attested_at.isoformat() if project.rights_attested_at else None
        ),
        "rights_notice_version": project.rights_notice_version,
    }


def _new_run(
    project,
    kind,
    *,
    target_draft=None,
    base_revision=None,
    input_snapshot=None,
    workflow_operation=None,
):
    active = project.runs.filter(
        status__in=[CreativeRun.Status.QUEUED, CreativeRun.Status.RUNNING, CreativeRun.Status.RETRY]
    ).exclude(kind=CreativeRun.Kind.EXPORT)
    if active.exists():
        raise CreativeServiceError("ACTIVE_RUN_EXISTS", {"run_id": str(active.first().id)})
    sequence = (project.runs.aggregate(value=Max("sequence"))["value"] or 0) + 1
    snapshot = input_snapshot or snapshot_for(project)
    run = CreativeRun.objects.create(
        project=project,
        sequence=sequence,
        kind=kind,
        input_version=project.input_version,
        input_snapshot=snapshot,
        input_hash=content_hash(snapshot),
        target_draft=target_draft,
        base_revision=base_revision,
        workflow_operation=workflow_operation,
        status=CreativeRun.Status.QUEUED,
        stage=(
            CreativeRun.Stage.RENDER
            if kind == CreativeRun.Kind.RENDER
            else CreativeRun.Stage.PLAN
            if kind in {
                CreativeRun.Kind.COPY,
                CreativeRun.Kind.IMAGE,
                CreativeRun.Kind.CONCEPT,
                CreativeRun.Kind.GENERATE_FROM_REVIEW,
                CreativeRun.Kind.GENERATE_FROM_ASSESSMENT,
            }
            else CreativeRun.Stage.COLLECT
        ),
        prompt_version=settings.AI_CREATIVE_PROMPT_VERSION,
        model_config={
            "text_model": settings.OPENAI_CREATIVE_TEXT_MODEL,
            "image_model": settings.OPENAI_CREATIVE_IMAGE_MODEL,
            "image_quality": settings.AI_CREATIVE_IMAGE_QUALITY,
            "image_size": settings.AI_CREATIVE_IMAGE_SIZE,
        },
        budget_limit_usd=Decimal(settings.AI_CREATIVE_RUN_BUDGET_USD),
        deadline_at=timezone.now() + timedelta(seconds=settings.AI_CREATIVE_MAX_RUN_SECONDS),
    )
    first_job = (
        CreativeJob.Kind.RENDER
        if kind == CreativeRun.Kind.RENDER
        else CreativeJob.Kind.PLAN
        if kind in {
            CreativeRun.Kind.COPY,
            CreativeRun.Kind.IMAGE,
            CreativeRun.Kind.CONCEPT,
            CreativeRun.Kind.GENERATE_FROM_REVIEW,
            CreativeRun.Kind.GENERATE_FROM_ASSESSMENT,
        }
        else CreativeJob.Kind.COLLECT
    )
    CreativeJob.objects.create(
        run=run,
        kind=first_job,
        draft=target_draft,
        dedupe_key=f"run:{run.id}:{first_job}",
        next_run_at=timezone.now(),
    )
    return run


def create_project(user, advertiser, data):
    with transaction.atomic():
        advertiser = AdvertiserAccount.objects.select_for_update().get(pk=advertiser.pk)
        product = None
        source_url = data.get("url", "")
        product_id = data.get("product_id")
        manual = data.get("manual_input") or {}
        if product_id:
            product = Product.objects.filter(id=product_id, advertiser=advertiser).first()
            if not product:
                raise CreativeServiceError("PRODUCT_NOT_FOUND")
            source_url = source_url or product.url
        elif source_url:
            product = Product.objects.create(
                advertiser=advertiser,
                receipt_enabled=False,
                url=source_url,
                name=manual.get("product_name", ""),
                description=manual.get("description", ""),
            )
        mode = (
            CreativeProject.InputMode.MIXED
            if source_url and manual
            else CreativeProject.InputMode.URL
            if source_url
            else CreativeProject.InputMode.MANUAL
        )
        rights_at = timezone.now() if data.get("rights_attested") else None
        project = CreativeProject(
            advertiser=advertiser,
            product=product,
            source_url=source_url,
            title=manual.get("product_name") or (product.name if product else "") or "새 AI 광고 초안",
            input_mode=mode,
            manual_input=manual,
            destination_config={"mode": "direct_product", "url": source_url} if source_url else {},
            rights_attested_at=rights_at,
            rights_notice_version=data.get("rights_notice_version", ""),
            created_by=user,
        )
        project.full_clean()
        project.save()
        run = _new_run(project, CreativeRun.Kind.INITIAL) if data.get("start", True) else None
    return project, run


def start_run(project, kind, expected_input_version):
    with transaction.atomic():
        project = CreativeProject.objects.select_for_update().get(pk=project.pk)
        if hasattr(project, "seed_preparation"):
            raise CreativeServiceError("USE_SEED_WORKFLOW")
        if project.status != CreativeProject.Status.ACTIVE:
            raise CreativeServiceError("PROJECT_NOT_ACTIVE")
        if project.input_version != expected_input_version:
            raise CreativeServiceError("REVISION_CONFLICT")
        return _new_run(project, kind)


def update_project(project, advertiser, data):
    with transaction.atomic():
        project = CreativeProject.objects.select_for_update().get(pk=project.pk, advertiser=advertiser)
        if hasattr(project, "seed_preparation"):
            raise CreativeServiceError("USE_SEED_WORKFLOW")
        if project.registrations.filter(status=CreativeRegistration.Status.RUNNING).exists():
            raise CreativeServiceError("REGISTRATION_RUNNING")
        if "product_id" in data:
            product_id = data["product_id"]
            if product_id:
                product = Product.objects.filter(pk=product_id, advertiser=advertiser).first()
                if not product:
                    raise CreativeServiceError("PRODUCT_NOT_FOUND")
                project.product = product
            else:
                project.product = None
        for field in ("source_url", "manual_input", "destination_config"):
            if field in data:
                setattr(project, field, data[field])
        if not project.source_url and not project.manual_input:
            raise CreativeServiceError("INVALID_REQUEST")
        project.input_mode = (
            CreativeProject.InputMode.MIXED
            if project.source_url and project.manual_input
            else CreativeProject.InputMode.URL
            if project.source_url
            else CreativeProject.InputMode.MANUAL
        )
        project.input_version += 1
        project.lock_version += 1
        project.full_clean()
        project.save()
        now = timezone.now()
        project.runs.filter(
            status__in=[CreativeRun.Status.QUEUED, CreativeRun.Status.RUNNING, CreativeRun.Status.RETRY]
        ).update(
            status=CreativeRun.Status.CANCELLED,
            completed_at=now,
            error_code="INPUT_CHANGED",
        )
        CreativeApproval.objects.filter(project=project, revoked_at__isnull=True).update(
            revoked_at=now, revoke_reason="input_changed"
        )
        CreativeRevision.objects.filter(
            draft__project=project, status=CreativeRevision.Status.READY
        ).update(status=CreativeRevision.Status.STALE)
        project.registrations.filter(
            status__in=[CreativeRegistration.Status.PREPARED, CreativeRegistration.Status.QUEUED]
        ).update(status=CreativeRegistration.Status.CANCELLED, error_code="INPUT_CHANGED")
    return project


def next_run_or_conflict(
    project, kind, *, target_draft=None, base_revision=None, input_snapshot=None
):
    with transaction.atomic():
        project = CreativeProject.objects.select_for_update().get(pk=project.pk)
        if hasattr(project, "seed_preparation"):
            raise CreativeServiceError("USE_SEED_WORKFLOW")
        if project.status != CreativeProject.Status.ACTIVE:
            raise CreativeServiceError("PROJECT_NOT_ACTIVE")
        return _new_run(
            project,
            kind,
            target_draft=target_draft,
            base_revision=base_revision,
            input_snapshot=input_snapshot,
        )


def archive_project(project):
    with transaction.atomic():
        project = CreativeProject.objects.select_for_update().get(pk=project.pk)
        if hasattr(project, "seed_preparation"):
            raise CreativeServiceError("USE_SEED_WORKFLOW")
        project.status = CreativeProject.Status.ARCHIVED
        project.lock_version += 1
        project.save(update_fields=["status", "lock_version", "updated_at"])
        project.runs.filter(status__in=["queued", "running", "retry"]).update(
            status=CreativeRun.Status.CANCELLED,
            completed_at=timezone.now(),
            error_code="PROJECT_ARCHIVED",
        )
        project.registrations.filter(status__in=["prepared", "queued"]).update(
            status=CreativeRegistration.Status.CANCELLED,
            error_code="PROJECT_ARCHIVED",
        )
    return project
