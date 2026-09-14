import hashlib
import uuid
from datetime import timedelta

from django.db import transaction
from django.db.models import F, Max
from django.utils import timezone
from pydantic import ValidationError

from accounts.models import AccountProfile
from creative_agent.models import (
    CreativeAsset,
    CreativeDraft,
    CreativeJob,
    CreativeRevision,
    CreativeRun,
    CreativeSource,
)
from creative_agent.schemas import AnalysisV1, AnalysisV3, CreativePayloadV1

from .assets import sanitize_image, store_asset
from .common import content_hash
from .crawl import collect_page
from .openai_client import OpenAICreativeProvider, ProviderError
from .projects import _new_run
from .render import RenderError, render_card
from .url_safety import UnsafeUrlError

TERMINAL_RUNS = {
    CreativeRun.Status.NEEDS_INPUT,
    CreativeRun.Status.READY,
    CreativeRun.Status.PARTIAL,
    CreativeRun.Status.FAILED,
    CreativeRun.Status.CANCELLED,
}


def provider_for_runtime():
    return OpenAICreativeProvider()


def enqueue(run, kind, *, draft=None):
    return CreativeJob.objects.get_or_create(
        dedupe_key=f"run:{run.id}:{kind}:{draft.id if draft else 'all'}",
        defaults={
            "run": run,
            "kind": kind,
            "draft": draft,
            "next_run_at": timezone.now(),
        },
    )[0]


def claim_next_job(now=None):
    now = now or timezone.now()
    with transaction.atomic():
        job = (
            CreativeJob.objects.select_for_update(skip_locked=True)
            .filter(status__in=[CreativeJob.Status.QUEUED, CreativeJob.Status.RETRY], next_run_at__lte=now)
            .order_by("next_run_at", "created_at")
            .first()
        )
        if not job:
            return None
        token = uuid.uuid4()
        job.status = CreativeJob.Status.RUNNING
        job.attempts += 1
        job.lease_token = token
        job.lease_expires_at = now + timedelta(seconds=360)
        job.heartbeat_at = now
        job.save(
            update_fields=["status", "attempts", "lease_token", "lease_expires_at", "heartbeat_at"]
        )
        run = CreativeRun.objects.select_for_update().get(pk=job.run_id)
        if run.status == CreativeRun.Status.QUEUED:
            run.status = CreativeRun.Status.RUNNING
            run.started_at = now
            run.save(update_fields=["status", "started_at"])
        return job.id, token


def _ensure_current(job, token):
    job.refresh_from_db()
    # 결과 저장 트랜잭션과 보관·삭제가 같은 준비 건 잠금으로 직렬화되어야 한다.
    if transaction.get_connection().in_atomic_block:
        from seed_preparation.models import SeedPreparation

        SeedPreparation.objects.select_for_update().filter(project_id=job.run.project_id).first()
        job.refresh_from_db()
    run = job.run
    profile = run.project.advertiser.owner_user.account_profile
    seed_preparation = getattr(run.project, "seed_preparation", None)
    seed_allowed = (
        not seed_preparation
        or (
            (
                seed_preparation.workflow_version
                == seed_preparation.WorkflowVersion.UNIFIED
                or run.project.advertiser.seed_preparation_enabled
            )
            and seed_preparation.status not in {"archived", "trashed", "rejected"}
        )
    )
    if (
        job.status != CreativeJob.Status.RUNNING
        or job.lease_token != token
        or job.lease_expires_at <= timezone.now()
        or run.status in TERMINAL_RUNS
        or run.project.status != "active"
        or run.input_version != run.project.input_version
        or profile.status != AccountProfile.Status.ACTIVE
        or not seed_allowed
    ):
        raise ProviderError("STALE_JOB")
    return run


def _complete(job, token):
    updated = CreativeJob.objects.filter(
        pk=job.pk, status=CreativeJob.Status.RUNNING, lease_token=token
    ).update(
        status=CreativeJob.Status.SUCCEEDED,
        lease_token=None,
        lease_expires_at=None,
        completed_at=timezone.now(),
    )
    if not updated:
        raise ProviderError("STALE_JOB")


def _source_payload(run):
    return [
        {
            "source_id": str(item.id),
            "kind": item.kind,
            "url": item.final_url or item.requested_url,
            "title": item.title,
            "excerpt": item.excerpt,
            "status": item.status,
        }
        for item in run.sources.order_by("created_at" if hasattr(CreativeSource, "created_at") else "fetched_at")
    ]


def collect(job, token):
    run = _ensure_current(job, token)
    project = run.project
    manual = project.manual_input
    if manual:
        excerpt = "\n".join(
            f"{key}: {value}" for key, value in manual.items() if value not in (None, "", [])
        )[:20000]
        CreativeSource.objects.get_or_create(
            run=run,
            kind=CreativeSource.Kind.MANUAL,
            content_hash=hashlib.sha256(excerpt.encode()).hexdigest(),
            final_url="",
            defaults={
                "title": "광고주 직접 제공 자료",
                "excerpt": excerpt,
                "status": CreativeSource.Status.OK,
                "metadata": {"verification": "user_supplied"},
            },
        )
    if project.source_url:
        try:
            page = collect_page(
                project.source_url,
                strict_seed=run.kind == CreativeRun.Kind.ANALYZE_ONLY,
            )
            excerpt = page["excerpt"]
            CreativeSource.objects.get_or_create(
                run=run,
                kind=CreativeSource.Kind.PAGE,
                content_hash=hashlib.sha256(excerpt.encode()).hexdigest(),
                final_url=page["final_url"],
                defaults={
                    "requested_url": project.source_url,
                    "title": page["title"],
                    "excerpt": excerpt,
                    "status": CreativeSource.Status.OK,
                    "metadata": {"links": page["links"], "images": page["images"]},
                },
            )
        except UnsafeUrlError as exc:
            CreativeSource.objects.get_or_create(
                run=run,
                kind=CreativeSource.Kind.PAGE,
                content_hash=hashlib.sha256(f"{project.source_url}:{exc.code}".encode()).hexdigest(),
                final_url="",
                defaults={
                    "requested_url": project.source_url,
                    "status": CreativeSource.Status.BLOCKED,
                    "error_code": exc.code,
                },
            )
    with transaction.atomic():
        _ensure_current(job, token)
        _complete(job, token)
        run.stage = CreativeRun.Stage.ANALYZE
        run.save(update_fields=["stage"])
        enqueue(run, CreativeJob.Kind.ANALYZE)


def analyze(job, token, provider):
    run = _ensure_current(job, token)
    common = {
        "sources": _source_payload(run),
        "manual_input": run.input_snapshot.get("manual_input", run.project.manual_input),
        "asset_ids": [str(value) for value in run.project.assets.filter(status="ready").values_list("id", flat=True)],
    }
    if run.kind == CreativeRun.Kind.ANALYZE_ONLY:
        raw = provider.analyze_seed(
            **common, cohorts=run.input_snapshot.get("active_cohorts", [])
        )
        analysis = AnalysisV3.model_validate(raw).model_dump(mode="json", by_alias=True)
        allowed_cohorts = {item["id"] for item in run.input_snapshot.get("active_cohorts", [])}
        if any(item["cohort_id"] not in allowed_cohorts for item in analysis["cohort_candidates"]):
            raise ValueError("존재하지 않는 경쟁군 후보입니다.")
    else:
        raw = provider.analyze(**common)
        analysis = AnalysisV1.model_validate(raw).model_dump(mode="json", by_alias=True)
    with transaction.atomic():
        _ensure_current(job, token)
        run.analysis = analysis
        run.missing_fields = analysis["missing_fields"]
        run.warnings = analysis["warnings"]
        if run.kind == CreativeRun.Kind.ANALYZE_ONLY:
            from seed_preparation.assessment import (
                create_exception_review,
                decide_product_assessment,
            )
            from seed_preparation.models import (
                SeedAssessment,
                SeedPreparation,
                SeedReview,
                SeedWorkflowOperation,
            )
            from seed_preparation.services import record_event, resolved_product

            preparation = SeedPreparation.objects.select_for_update().get(project=run.project)
            product = resolved_product(run)
            if preparation.workflow_version == SeedPreparation.WorkflowVersion.UNIFIED:
                assessment = decide_product_assessment(preparation, run, product, analysis)
                run.status = (
                    CreativeRun.Status.READY
                    if assessment.outcome in {
                        SeedAssessment.Outcome.PASS,
                        SeedAssessment.Outcome.REVIEW_REQUIRED,
                    }
                    else CreativeRun.Status.NEEDS_INPUT
                )
                run.completed_at = timezone.now()
                run.stage = CreativeRun.Stage.FINALIZE
                run.error_code = (
                    assessment.reason_codes[0]
                    if assessment.outcome != SeedAssessment.Outcome.PASS
                    and assessment.reason_codes
                    else ""
                )
                run.save(
                    update_fields=[
                        "analysis", "missing_fields", "warnings", "status", "stage",
                        "completed_at", "error_code",
                    ]
                )
                _complete(job, token)
                before = preparation.status
                preparation.current_product_assessment = assessment
                preparation.last_error_code = run.error_code
                operation = run.workflow_operation
                if assessment.outcome == SeedAssessment.Outcome.PASS:
                    revalidating = bool(
                        operation
                        and operation.action == SeedWorkflowOperation.Action.REVALIDATE
                    )
                    authorized = bool(
                        operation
                        and operation.auto_generate
                        and operation.status == SeedWorkflowOperation.Status.RUNNING
                        and operation.input_version == run.input_version
                        and operation.authorization_expires_at
                        and operation.authorization_expires_at > timezone.now()
                    )
                    if revalidating:
                        snapshot = dict(assessment.subject_snapshot["input_snapshot"])
                        snapshot.update(
                            {
                                "analysis": analysis,
                                "resolved_product": product,
                                "cohort": assessment.cohort_snapshot,
                                "revalidate_only": True,
                            }
                        )
                        generation = _new_run(
                            run.project,
                            CreativeRun.Kind.GENERATE_FROM_ASSESSMENT,
                            input_snapshot=snapshot,
                            workflow_operation=operation,
                        )
                        generation.jobs.all().delete()
                        generation.stage = CreativeRun.Stage.VALIDATE
                        generation.save(update_fields=["stage"])
                        drafts = run.project.drafts.filter(
                            current_revision__isnull=False,
                            current_revision__input_version=run.input_version,
                        )
                        for draft in drafts:
                            enqueue(generation, CreativeJob.Kind.VALIDATE, draft=draft)
                        if not drafts.exists():
                            enqueue(generation, CreativeJob.Kind.FINALIZE)
                        preparation.status = SeedPreparation.Status.GENERATING
                        preparation.automation_state = SeedPreparation.AutomationState.RUNNING
                        preparation.pause_reason = ""
                    elif authorized:
                        snapshot = dict(assessment.subject_snapshot["input_snapshot"])
                        snapshot.update(
                            {
                                "analysis": analysis,
                                "resolved_product": product,
                                "cohort": assessment.cohort_snapshot,
                            }
                        )
                        generation = _new_run(
                            run.project,
                            CreativeRun.Kind.GENERATE_FROM_ASSESSMENT,
                            input_snapshot=snapshot,
                            workflow_operation=operation,
                        )
                        preparation.status = SeedPreparation.Status.GENERATING
                        preparation.automation_state = SeedPreparation.AutomationState.RUNNING
                        preparation.pause_reason = ""
                    else:
                        generation = None
                        preparation.status = SeedPreparation.Status.CREATIVE_EDITING
                        preparation.automation_state = SeedPreparation.AutomationState.PAUSED
                        preparation.pause_reason = "CONTINUE_AUTHORIZATION_REQUIRED"
                        if operation:
                            operation.status = SeedWorkflowOperation.Status.PAUSED
                            operation.failure_reason = preparation.pause_reason
                            operation.save(update_fields=["status", "failure_reason", "updated_at"])
                elif assessment.outcome == SeedAssessment.Outcome.REVIEW_REQUIRED:
                    review = create_exception_review(preparation, assessment)
                    generation = None
                    preparation.status = SeedPreparation.Status.PRODUCT_REVIEW_PENDING
                    preparation.automation_state = SeedPreparation.AutomationState.PAUSED
                    preparation.pause_reason = "REVIEW_REQUIRED"
                    if operation:
                        operation.status = SeedWorkflowOperation.Status.PAUSED
                        operation.failure_reason = preparation.pause_reason
                        operation.save(update_fields=["status", "failure_reason", "updated_at"])
                elif assessment.outcome == SeedAssessment.Outcome.BLOCK:
                    generation = None
                    preparation.status = SeedPreparation.Status.REJECTED
                    preparation.automation_state = SeedPreparation.AutomationState.FINISHED
                    preparation.pause_reason = ""
                    if operation:
                        operation.status = SeedWorkflowOperation.Status.FAILED
                        operation.failure_reason = run.error_code
                        operation.save(update_fields=["status", "failure_reason", "updated_at"])
                else:
                    generation = None
                    preparation.status = SeedPreparation.Status.INPUT_REQUIRED
                    preparation.automation_state = SeedPreparation.AutomationState.PAUSED
                    preparation.pause_reason = run.error_code or "INPUT_REQUIRED"
                    if operation:
                        operation.status = SeedWorkflowOperation.Status.PAUSED
                        operation.failure_reason = preparation.pause_reason
                        operation.save(update_fields=["status", "failure_reason", "updated_at"])
                preparation.lock_version += 1
                preparation.save()
                record_event(
                    preparation,
                    "analysis_completed",
                    before=before,
                    run_id=run.id,
                    assessment_id=assessment.id,
                    operation_id=operation.id if operation else None,
                    reason_code=run.error_code,
                )
                if generation:
                    record_event(
                        preparation,
                        "generation_started",
                        run_id=generation.id,
                        assessment_id=assessment.id,
                        operation_id=operation.id,
                    )
                elif assessment.outcome == SeedAssessment.Outcome.REVIEW_REQUIRED:
                    record_event(
                        preparation,
                        "review_requested",
                        assessment_id=assessment.id,
                        review_id=review.id,
                        operation_id=operation.id if operation else None,
                        reason_code=run.error_code,
                    )
                return
            ready = all([
                product["name"], product["provider_name"], product["description"],
                product["target_audience"], product["benefits"],
            ]) and analysis["sufficiency"]["ready"]
            if not ready:
                run.status = CreativeRun.Status.NEEDS_INPUT
                run.completed_at = timezone.now()
                run.error_code = "CONTENT_INSUFFICIENT"
                run.save(update_fields=["analysis", "missing_fields", "warnings", "status", "completed_at", "error_code"])
                before = preparation.status
                preparation.status = SeedPreparation.Status.INPUT_REQUIRED
                preparation.last_error_code = "CONTENT_INSUFFICIENT"
                preparation.lock_version += 1
                preparation.save()
                _complete(job, token)
                record_event(preparation, "analysis_finished", before=before, run_id=run.id, reason_code="CONTENT_INSUFFICIENT")
                return
            subject = {
                "input_version": run.input_version,
                "input_snapshot": run.input_snapshot,
                "analysis_run_id": str(run.id),
                "analysis": analysis,
                "resolved_product": product,
            }
            review = SeedReview.objects.create(
                preparation=preparation,
                kind=SeedReview.Kind.PRODUCT,
                input_version=run.input_version,
                analysis_run=run,
                subject_snapshot=subject,
                subject_hash=content_hash(subject),
            )
            run.status = CreativeRun.Status.READY
            run.completed_at = timezone.now()
            run.stage = CreativeRun.Stage.FINALIZE
            run.save(update_fields=["analysis", "missing_fields", "warnings", "status", "stage", "completed_at"])
            before = preparation.status
            preparation.status = SeedPreparation.Status.PRODUCT_REVIEW_PENDING
            preparation.current_product_review = review
            preparation.last_error_code = ""
            preparation.lock_version += 1
            preparation.save()
            _complete(job, token)
            record_event(preparation, "analysis_finished", before=before, run_id=run.id)
            record_event(preparation, "product_review_requested", run_id=run.id, review_id=review.id)
            return
        if not analysis["sufficiency"]["ready"]:
            run.status = CreativeRun.Status.NEEDS_INPUT
            run.completed_at = timezone.now()
            run.error_code = "CONTENT_INSUFFICIENT"
            run.save(update_fields=["analysis", "missing_fields", "warnings", "status", "completed_at", "error_code"])
            _complete(job, token)
            return
        run.stage = CreativeRun.Stage.PLAN
        run.save(update_fields=["analysis", "missing_fields", "warnings", "stage"])
        _complete(job, token)
        enqueue(run, CreativeJob.Kind.PLAN)


def _new_revision(run, draft, payload):
    number = (draft.revisions.aggregate(value=Max("number"))["value"] or 0) + 1
    return CreativeRevision.objects.create(
        draft=draft,
        run=run,
        number=number,
        input_version=run.input_version,
        payload=payload,
        source_ids=[str(item.id) for item in run.sources.all()],
        claim_ids=payload.get("strategy", {}).get("claim_ids", []),
        content_hash=content_hash({"payload": payload, "input_version": run.input_version}),
        status=CreativeRevision.Status.PROCESSING,
        author_kind=CreativeRevision.AuthorKind.AI,
    )


def plan(job, token, provider):
    run = _ensure_current(job, token)
    base = run.base_revision
    scope = run.kind if run.kind in {"copy", "image", "concept"} else None
    raw_payloads = provider.plan(
        analysis=run.analysis or run.input_snapshot.get("analysis") or (base.run.analysis if base and base.run else {}),
        destination=run.project.destination_config,
        count=1 if run.target_draft_id else 3,
        base_payload=base.payload if base else None,
        scope=scope,
        instruction=run.input_snapshot.get("instruction", ""),
    )
    payloads = [
        CreativePayloadV1.model_validate(item).model_dump(mode="json", by_alias=True)
        for item in raw_payloads[:3]
    ]
    with transaction.atomic():
        _ensure_current(job, token)
        drafts = []
        if run.target_draft_id:
            drafts = [run.target_draft]
            payloads = payloads[:1]
        else:
            for slot, payload in enumerate(payloads, 1):
                draft, _ = CreativeDraft.objects.get_or_create(
                    project=run.project,
                    slot=slot,
                    defaults={"concept_type": payload["concept_type"]},
                )
                drafts.append(draft)
        for draft, payload in zip(drafts, payloads, strict=True):
            if run.kind == CreativeRun.Kind.COPY and base:
                payload["image_copy"] = base.payload["image_copy"]
                payload["visual"] = base.payload["visual"]
            revision = _new_revision(run, draft, payload)
            if run.kind == CreativeRun.Kind.COPY and base and base.final_asset_id:
                revision.background_asset = base.background_asset
                revision.final_asset = base.final_asset
                revision.status = CreativeRevision.Status.PROCESSING
                revision.content_hash = content_hash(
                    {"payload": payload, "asset_sha256": base.final_asset.sha256, "input_version": run.input_version}
                )
                revision.validation = {"qa": "pending", "reason": "revision_changed"}
                revision.save(
                    update_fields=["background_asset", "final_asset", "status", "content_hash", "validation"]
                )
                draft.current_revision = revision
                draft.save(update_fields=["current_revision"])
                enqueue(run, CreativeJob.Kind.VALIDATE, draft=draft)
            else:
                enqueue(run, CreativeJob.Kind.IMAGE, draft=draft)
        run.stage = CreativeRun.Stage.IMAGE
        run.save(update_fields=["stage"])
        _complete(job, token)


def image(job, token, provider):
    run = _ensure_current(job, token)
    revision = run.revisions.filter(draft=job.draft).order_by("-number").first()
    raw = provider.generate_background(revision.payload)
    data, width, height = sanitize_image(raw)
    background = store_asset(
        run.project,
        data,
        kind=CreativeAsset.Kind.GENERATED_BACKGROUND,
        run=run,
        usage=CreativeAsset.Usage.CREATIVE_ALLOWED,
        rights_basis=CreativeAsset.RightsBasis.GENERATED,
        width=width,
        height=height,
    )
    with transaction.atomic():
        _ensure_current(job, token)
        revision.background_asset = background
        revision.save(update_fields=["background_asset"])
        run.stage = CreativeRun.Stage.RENDER
        run.save(update_fields=["stage"])
        _complete(job, token)
        enqueue(run, CreativeJob.Kind.RENDER, draft=job.draft)


def render(job, token):
    run = _ensure_current(job, token)
    revision = run.revisions.filter(draft=job.draft).order_by("-number").first()
    if not revision and run.kind == CreativeRun.Kind.RENDER and run.base_revision:
        payload = dict(run.base_revision.payload)
        edits = run.input_snapshot.get("edits", {})
        payload["copy"] = {**payload.get("copy", {}), **edits.get("copy", {})}
        payload["image_copy"] = {**payload.get("image_copy", {}), **edits.get("image_copy", {})}
        revision = _new_revision(run, job.draft, payload)
        revision.background_asset = run.base_revision.background_asset
        revision.save(update_fields=["background_asset"])
    final_asset, _thumbnail, manifest = render_card(
        run.project,
        revision.payload,
        run=run,
        background_asset=revision.background_asset,
    )
    with transaction.atomic():
        _ensure_current(job, token)
        revision.final_asset = final_asset
        revision.validation = {"qa": "pending", "render_manifest": manifest}
        revision.content_hash = content_hash(
            {
                "payload": revision.payload,
                "source_ids": revision.source_ids,
                "claim_ids": revision.claim_ids,
                "input_version": revision.input_version,
                "final_asset_sha256": final_asset.sha256,
            }
        )
        revision.status = CreativeRevision.Status.PROCESSING
        revision.full_clean()
        revision.save(update_fields=["final_asset", "validation", "content_hash", "status"])
        draft = CreativeDraft.objects.select_for_update().get(pk=revision.draft_id)
        if not run.base_revision_id or draft.current_revision_id == run.base_revision_id:
            draft.current_revision = revision
            draft.concept_type = revision.payload["concept_type"]
            draft.save(update_fields=["current_revision", "concept_type"])
            run.project.lock_version += 1
            run.project.save(update_fields=["lock_version", "updated_at"])
        else:
            revision.status = CreativeRevision.Status.STALE
            revision.save(update_fields=["status"])
        _complete(job, token)
        enqueue(run, CreativeJob.Kind.VALIDATE, draft=job.draft)


def validate_creative(job, token):
    run = _ensure_current(job, token)
    revision = run.revisions.filter(draft=job.draft).order_by("-number").first()
    if not revision and run.input_snapshot.get("revalidate_only"):
        revision = job.draft.current_revision
    if not revision or not revision.final_asset_id:
        raise ProviderError("ASSET_INVALID")
    from seed_preparation.validity import SeedValidityError, verify_asset

    try:
        verify_asset(revision.final_asset)
    except SeedValidityError as exc:
        raise ProviderError(exc.code) from exc
    with transaction.atomic():
        _ensure_current(job, token)
        revision = CreativeRevision.objects.select_for_update(of=("self",)).select_related(
            "draft__project", "final_asset"
        ).get(pk=revision.pk)
        validation = {**revision.validation, "qa": "passed"}
        preparation = getattr(run.project, "seed_preparation", None)
        if (
            preparation
            and preparation.workflow_version == preparation.WorkflowVersion.UNIFIED
        ):
            from seed_preparation.assessment import assess_creative_revision

            assessment = assess_creative_revision(
                preparation,
                revision,
                asset_already_verified=True,
            )
            validation["seed_assessment_id"] = str(assessment.id)
            validation["seed_assessment_outcome"] = assessment.outcome
        revision.validation = validation
        revision.status = CreativeRevision.Status.READY
        revision.full_clean()
        revision.save(update_fields=["validation", "status"])
        _complete(job, token)
        unfinished = run.jobs.filter(
            kind=CreativeJob.Kind.VALIDATE,
            status__in=[
                CreativeJob.Status.QUEUED,
                CreativeJob.Status.RUNNING,
                CreativeJob.Status.RETRY,
            ],
        ).exclude(pk=job.pk)
        if not unfinished.exists():
            enqueue(run, CreativeJob.Kind.FINALIZE)


def finalize(job, token):
    with transaction.atomic():
        run = _ensure_current(job, token)
        if run.input_snapshot.get("revalidate_only"):
            revisions = CreativeRevision.objects.filter(
                draft__jobs__run=run,
                draft__current_revision_id=F("id"),
                input_version=run.input_version,
            ).distinct()
            ready_count = revisions.filter(status=CreativeRevision.Status.READY).count()
            expected = run.jobs.filter(kind=CreativeJob.Kind.VALIDATE).count()
        else:
            ready_count = run.revisions.filter(status=CreativeRevision.Status.READY).count()
            expected = 1 if run.target_draft_id else min(3, run.revisions.count())
        run.stage = CreativeRun.Stage.FINALIZE
        run.status = (
            CreativeRun.Status.READY
            if ready_count and ready_count >= expected
            else CreativeRun.Status.PARTIAL
            if ready_count
            else CreativeRun.Status.FAILED
        )
        run.completed_at = timezone.now()
        run.save(update_fields=["stage", "status", "completed_at"])
        if run.kind in {
            CreativeRun.Kind.GENERATE_FROM_REVIEW,
            CreativeRun.Kind.GENERATE_FROM_ASSESSMENT,
            CreativeRun.Kind.COPY,
            CreativeRun.Kind.IMAGE,
            CreativeRun.Kind.CONCEPT,
            CreativeRun.Kind.RENDER,
        } and hasattr(run.project, "seed_preparation"):
            from seed_preparation.models import SeedPreparation
            from seed_preparation.services import record_event

            preparation = SeedPreparation.objects.select_for_update().get(project=run.project)
            if preparation.status == SeedPreparation.Status.GENERATING:
                before = preparation.status
                preparation.status = SeedPreparation.Status.CREATIVE_EDITING
                preparation.automation_state = SeedPreparation.AutomationState.FINISHED
                preparation.pause_reason = ""
                preparation.last_error_code = run.error_code
                preparation.lock_version += 1
                preparation.save()
                if run.workflow_operation_id:
                    run.workflow_operation.status = "succeeded"
                    run.workflow_operation.failure_reason = ""
                    run.workflow_operation.save(
                        update_fields=["status", "failure_reason", "updated_at"]
                    )
                record_event(
                    preparation,
                    "generation_finished",
                    before=before,
                    run_id=run.id,
                    reason_code=run.error_code,
                )
        _complete(job, token)


def execute_claim(claim, provider=None):
    if not claim:
        return False
    job_id, token = claim
    job = CreativeJob.objects.select_related(
        "run__project__advertiser__owner_user__account_profile", "draft", "run__base_revision"
    ).get(pk=job_id)
    provider = provider or provider_for_runtime()
    handlers = {
        CreativeJob.Kind.COLLECT: lambda: collect(job, token),
        CreativeJob.Kind.ANALYZE: lambda: analyze(job, token, provider),
        CreativeJob.Kind.PLAN: lambda: plan(job, token, provider),
        CreativeJob.Kind.IMAGE: lambda: image(job, token, provider),
        CreativeJob.Kind.RENDER: lambda: render(job, token),
        CreativeJob.Kind.VALIDATE: lambda: validate_creative(job, token),
        CreativeJob.Kind.FINALIZE: lambda: finalize(job, token),
    }
    try:
        handler = handlers.get(job.kind)
        if not handler:
            raise ProviderError("UNSUPPORTED_JOB")
        handler()
    except (ProviderError, ValidationError, RenderError, ValueError) as exc:
        code = getattr(exc, "code", "AI_OUTPUT_INVALID")
        retryable = getattr(exc, "retryable", False)
        with transaction.atomic():
            from seed_preparation.models import SeedPreparation

            SeedPreparation.objects.select_for_update().filter(project_id=job.run.project_id).first()
            locked = CreativeJob.objects.select_for_update().get(pk=job.id)
            if locked.lease_token != token:
                return True
            if retryable and locked.attempts < 3 and locked.run.deadline_at > timezone.now():
                locked.status = CreativeJob.Status.RETRY
                locked.next_run_at = timezone.now() + timedelta(seconds=(30, 120)[min(locked.attempts - 1, 1)])
                locked.error_code = code
                locked.lease_token = None
                locked.lease_expires_at = None
                locked.save()
            else:
                locked.status = CreativeJob.Status.FAILED
                locked.error_code = code
                locked.completed_at = timezone.now()
                locked.save(update_fields=["status", "error_code", "completed_at"])
                run = locked.run
                ready = run.revisions.filter(status=CreativeRevision.Status.READY).count()
                run.status = CreativeRun.Status.PARTIAL if ready else CreativeRun.Status.FAILED
                run.error_code = code
                run.completed_at = timezone.now()
                run.save(update_fields=["status", "error_code", "completed_at"])
                if hasattr(run.project, "seed_preparation"):
                    from seed_preparation.models import SeedPreparation
                    from seed_preparation.services import record_event

                    preparation = SeedPreparation.objects.select_for_update().get(project=run.project)
                    if preparation.status in {SeedPreparation.Status.ANALYZING, SeedPreparation.Status.GENERATING}:
                        before = preparation.status
                        preparation.status = (
                            SeedPreparation.Status.INPUT_REQUIRED
                            if run.kind == CreativeRun.Kind.ANALYZE_ONLY
                            else SeedPreparation.Status.CREATIVE_EDITING
                        )
                        preparation.last_error_code = code
                        preparation.automation_state = SeedPreparation.AutomationState.PAUSED
                        preparation.pause_reason = code
                        preparation.lock_version += 1
                        preparation.save()
                        if run.workflow_operation_id:
                            run.workflow_operation.status = "paused"
                            run.workflow_operation.failure_reason = code
                            run.workflow_operation.save(
                                update_fields=["status", "failure_reason", "updated_at"]
                            )
                        record_event(
                            preparation,
                            "analysis_finished" if run.kind == CreativeRun.Kind.ANALYZE_ONLY else "generation_finished",
                            before=before,
                            run_id=run.id,
                            reason_code=code,
                        )
    return True


def process_next_job(provider=None):
    return execute_claim(claim_next_job(), provider=provider)
