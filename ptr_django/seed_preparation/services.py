import copy
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from accounts.models import AdvertiserAccount
from creative_agent.models import (
    CreativeApproval,
    CreativeDraft,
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
    SeedCohort,
    SeedEvent,
    SeedPreparation,
    SeedReview,
)
from .validity import SeedValidityError, verify_asset

RIGHTS_NOTICE_VERSION = "creative-assets-2026-09.v1"
APPROVAL_NOTICE_VERSION = "seed-preparation-2026-09.v1"
UNIT_AMOUNT = 10_000
ACTIVE_RUN_STATUSES = [CreativeRun.Status.QUEUED, CreativeRun.Status.RUNNING, CreativeRun.Status.RETRY]


class SeedServiceError(Exception):
    def __init__(self, code, details=None):
        super().__init__(code)
        self.code = code
        self.details = details or {}


def assert_enabled(advertiser):
    if not settings.SEED_PREPARATION_ENABLED or not advertiser.seed_preparation_enabled:
        raise SeedServiceError("SEED_NOT_ENABLED")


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
        CreativeRun.Kind.COPY,
        CreativeRun.Kind.IMAGE,
        CreativeRun.Kind.CONCEPT,
    }
    count = CreativeRun.objects.filter(
        project__advertiser=advertiser,
        kind__in=cost_kinds,
        created_at__date=today,
    ).count()
    if count >= 10:
        retry_at = timezone.now().replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
        raise SeedServiceError("GENERATION_LIMIT_REACHED", {"retry_at": retry_at.isoformat()})


def record_event(preparation, event_type, *, actor=None, actor_kind="system", before="", reason_code="", **ids):
    identifier = ids.get("run_id") or ids.get("review_id") or ids.get("batch_id")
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
    preparation.current_batch = None
    preparation.prepared_at = None
    preparation.project.runs.filter(status__in=ACTIVE_RUN_STATUSES).update(
        status=CreativeRun.Status.CANCELLED, completed_at=now, error_code=reason.upper()
    )
    CreativeRevision.objects.filter(
        draft__project=preparation.project, status=CreativeRevision.Status.READY
    ).update(status=CreativeRevision.Status.STALE)


def create_preparation(user, advertiser, data):
    with transaction.atomic():
        advertiser = AdvertiserAccount.objects.select_for_update().get(pk=advertiser.pk)
        assert_enabled(advertiser)
        if advertiser.seed_preparations.exclude(status=SeedPreparation.Status.ARCHIVED).count() >= 5:
            raise SeedServiceError("LIMIT_REACHED")
        source = None
        if data.get("product_id"):
            source = Product.objects.filter(pk=data["product_id"], advertiser=advertiser).first()
            if not source:
                raise SeedServiceError("NOT_FOUND")
            if advertiser.seed_preparations.filter(source_product=source).exclude(status="archived").exists():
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
        }:
            raise SeedServiceError("INVALID_STATE")
        project = CreativeProject.objects.select_for_update().get(pk=locked.project_id)
        changed = False
        if "url" in data and data["url"] != project.source_url:
            project.source_url = data["url"]
            project.destination_config = {"mode": "direct_product", "url": data["url"]}
            changed = True
        if "manual_input" in data:
            merged = {**project.manual_input, **data["manual_input"]}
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


def start_analysis(preparation, expected_input_version):
    with transaction.atomic():
        AdvertiserAccount.objects.select_for_update().get(pk=preparation.advertiser_id)
        locked = SeedPreparation.objects.select_for_update().select_related("project", "advertiser").get(pk=preparation.pk)
        assert_enabled(locked.advertiser)
        assert_no_active_enrollment(locked)
        assert_ai_available(locked.advertiser)
        project = CreativeProject.objects.select_for_update().get(pk=locked.project_id)
        if locked.status not in {"draft", "input_required", "product_changes_requested"}:
            raise SeedServiceError("INVALID_STATE")
        if expected_input_version != project.input_version:
            raise SeedServiceError("VERSION_CONFLICT", {"lock_version": locked.lock_version})
        if not project.rights_attested_at or project.rights_notice_version != RIGHTS_NOTICE_VERSION:
            raise SeedServiceError("RIGHTS_REQUIRED")
        if not project.manual_input.get("provider_name"):
            raise SeedServiceError("INVALID_REQUEST", {"provider_name": "제품 제공자를 입력해주세요."})
        before = locked.status
        analysis_snapshot = snapshot_for(project)
        analysis_snapshot["active_cohorts"] = [
            cohort_snapshot(item)
            for item in SeedCohort.objects.filter(status=SeedCohort.Status.ACTIVE).order_by("name", "id")[:100]
        ]
        run = _new_run(project, CreativeRun.Kind.ANALYZE_ONLY, input_snapshot=analysis_snapshot)
        locked.status = SeedPreparation.Status.ANALYZING
        locked.lock_version += 1
        locked.last_error_code = ""
        locked.save()
        record_event(locked, "analysis_started", before=before, run_id=run.id)
    return locked, run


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
        review = locked.current_product_review
        if locked.status != SeedPreparation.Status.CREATIVE_EDITING or not review or review.status != SeedReview.Status.APPROVED:
            raise SeedServiceError("INVALID_STATE")
        if project.input_version != expected_input_version or review.input_version != project.input_version:
            raise SeedServiceError("VERSION_CONFLICT")
        if project.drafts.filter(current_revision__status=CreativeRevision.Status.READY, current_revision__input_version=project.input_version).exists():
            raise SeedServiceError("INVALID_STATE", {"message": "실패한 슬롯은 개별 재생성을 이용해주세요."})
        cohort = review.cohort
        if not cohort or cohort.status != SeedCohort.Status.ACTIVE or cohort.version != review.cohort_snapshot.get("version"):
            raise SeedServiceError("COHORT_VERSION_CHANGED")
        snapshot = copy.deepcopy(review.subject_snapshot.get("input_snapshot") or snapshot_for(project))
        snapshot["analysis"] = review.subject_snapshot.get("analysis", {})
        snapshot["resolved_product"] = review.subject_snapshot.get("resolved_product", {})
        snapshot["cohort"] = review.cohort_snapshot
        run = _new_run(project, CreativeRun.Kind.GENERATE_FROM_REVIEW, input_snapshot=snapshot)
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
        if locked.status != SeedPreparation.Status.CREATIVE_EDITING:
            raise SeedServiceError("INVALID_STATE")
        project = CreativeProject.objects.select_for_update().get(pk=locked.project_id)
        if project.runs.filter(status__in=ACTIVE_RUN_STATUSES).exists():
            raise SeedServiceError("ACTIVE_RUN_EXISTS")
        draft = CreativeDraft.objects.select_for_update().select_related(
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
        if data.get("image_copy"):
            run = _new_run(
                project,
                CreativeRun.Kind.RENDER,
                target_draft=draft,
                base_revision=base,
                input_snapshot={**base.payload, "edits": data},
            )
            before = locked.status
            locked.status = SeedPreparation.Status.GENERATING
            locked.lock_version += 1
            locked.save()
            record_event(locked, "generation_started", before=before, actor=actor, actor_kind=SeedEvent.ActorKind.USER, run_id=run.id)
            return locked, None, run
        number = (draft.revisions.aggregate(value=Max("number"))["value"] or 0) + 1
        revision = CreativeRevision.objects.create(
            draft=draft,
            number=number,
            input_version=project.input_version,
            payload=payload,
            source_ids=base.source_ids,
            claim_ids=base.claim_ids,
            background_asset=base.background_asset,
            final_asset=base.final_asset,
            content_hash=content_hash({
                "payload": payload,
                "asset_sha256": base.final_asset.sha256,
                "input_version": project.input_version,
            }),
            validation=base.validation,
            status=CreativeRevision.Status.READY,
            author_kind=CreativeRevision.AuthorKind.USER,
            created_by=actor,
        )
        draft.current_revision = revision
        draft.save(update_fields=["current_revision"])
        project.lock_version += 1
        project.save(update_fields=["lock_version", "updated_at"])
        locked.lock_version += 1
        locked.save(update_fields=["lock_version", "updated_at"])
    return locked, revision, None


def regenerate_draft(preparation, draft_id, data, actor):
    with transaction.atomic():
        AdvertiserAccount.objects.select_for_update().get(pk=preparation.advertiser_id)
        locked = SeedPreparation.objects.select_for_update(of=("self",)).select_related(
            "project", "advertiser", "current_product_review__cohort"
        ).get(pk=preparation.pk)
        assert_enabled(locked.advertiser)
        assert_no_active_enrollment(locked)
        assert_ai_available(locked.advertiser)
        if locked.status != SeedPreparation.Status.CREATIVE_EDITING or not locked.current_product_review_id:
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
        review = locked.current_product_review
        snapshot = copy.deepcopy(review.subject_snapshot.get("input_snapshot", {}))
        snapshot.update({
            "analysis": review.subject_snapshot.get("analysis", {}),
            "resolved_product": review.subject_snapshot.get("resolved_product", {}),
            "cohort": review.cohort_snapshot,
            "instruction": data.get("instruction", ""),
            "scope": data["scope"],
        })
        run = _new_run(project, kind, target_draft=draft, base_revision=base, input_snapshot=snapshot)
        before = locked.status
        locked.status = SeedPreparation.Status.GENERATING
        locked.lock_version += 1
        locked.save()
        record_event(locked, "generation_started", before=before, actor=actor, actor_kind=SeedEvent.ActorKind.USER, run_id=run.id)
    return locked, run


def approve_revisions(preparation, data, actor):
    with transaction.atomic():
        AdvertiserAccount.objects.select_for_update().get(pk=preparation.advertiser_id)
        locked = SeedPreparation.objects.select_for_update(of=("self",)).select_related(
            "project", "product", "current_product_review__cohort"
        ).get(pk=preparation.pk)
        assert_enabled(locked.advertiser)
        assert_no_active_enrollment(locked)
        project = CreativeProject.objects.select_for_update().get(pk=locked.project_id)
        review = locked.current_product_review
        if locked.status != SeedPreparation.Status.CREATIVE_EDITING or not review:
            raise SeedServiceError("INVALID_STATE")
        if data["expected_input_version"] != project.input_version or str(review.id) != str(data["product_review_id"]):
            raise SeedServiceError("APPROVAL_STALE")
        if not project.rights_attested_at or project.rights_notice_version != RIGHTS_NOTICE_VERSION:
            raise SeedServiceError("RIGHTS_REQUIRED")
        cohort = review.cohort
        if not cohort or cohort.status != "active" or review.cohort_snapshot.get("version") != cohort.version:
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
                or destination.get("url") != review.subject_snapshot["resolved_product"]["url"]
            ):
                raise SeedServiceError("APPROVAL_STALE")
            try:
                verify_asset(revision.final_asset)
            except SeedValidityError as exc:
                raise SeedServiceError(exc.code, exc.details) from exc
        sequence = (locked.approval_batches.aggregate(value=Max("sequence"))["value"] or 0) + 1
        product = review.subject_snapshot["resolved_product"]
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
            "schema_version": 1, "scope": "seed_preparation", "preparation_id": str(locked.id),
            "product_id": str(locked.product_id), "input_version": project.input_version,
            "product": {key: product[key] for key in ("name", "provider_name", "url")},
            "product_review_id": str(review.id), "cohort": review.cohort_snapshot,
            "stage": "seed", "budget_notice": budget, "notice_version": data["notice_version"],
            "confirmations": data["confirmations"], "items": items,
        }
        batch = SeedApprovalBatch.objects.create(
            preparation=locked, sequence=sequence, input_version=project.input_version,
            product_review=review, snapshot=snapshot, snapshot_hash=content_hash(snapshot),
            approved_by=actor,
        )
        for revision, item in zip(revisions, items, strict=True):
            approval_snapshot = {**snapshot, "items": [item]}
            approval = CreativeApproval.objects.create(
                project=project, revision=revision, snapshot=approval_snapshot,
                snapshot_hash=content_hash(approval_snapshot),
                approved_by=actor, expires_at=None, scope=CreativeApproval.Scope.SEED_PREPARATION,
            )
            SeedApprovalItem.objects.create(batch=batch, approval=approval, slot=revision.draft.slot)
        creative_review = SeedReview.objects.create(
            preparation=locked, kind=SeedReview.Kind.CREATIVE, input_version=project.input_version,
            batch=batch, subject_snapshot=copy.deepcopy(snapshot), subject_hash=batch.snapshot_hash,
        )
        before = locked.status
        locked.current_batch = batch
        locked.status = SeedPreparation.Status.CREATIVE_REVIEW_PENDING
        locked.lock_version += 1
        locked.save()
        record_event(locked, "approval_submitted", before=before, actor=actor, actor_kind=SeedEvent.ActorKind.USER, batch_id=batch.id, review_id=creative_review.id)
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


def edit_product(preparation):
    with transaction.atomic():
        AdvertiserAccount.objects.select_for_update().get(pk=preparation.advertiser_id)
        locked = SeedPreparation.objects.select_for_update(of=("self",)).select_related("project", "current_batch").get(pk=preparation.pk)
        assert_no_active_enrollment(locked)
        if locked.status not in {SeedPreparation.Status.CREATIVE_EDITING, SeedPreparation.Status.PREPARED}:
            raise SeedServiceError("INVALID_STATE")
        before = locked.status
        invalidate_product_state(locked, reason="product_edit_started")
        locked.status = SeedPreparation.Status.DRAFT
        locked.lock_version += 1
        locked.save()
        record_event(locked, "product_edit_started", before=before, actor_kind=SeedEvent.ActorKind.USER)
    return locked


def archive_preparation(preparation, actor):
    with transaction.atomic():
        AdvertiserAccount.objects.select_for_update().get(pk=preparation.advertiser_id)
        locked = SeedPreparation.objects.select_for_update(of=("self",)).select_related("project", "current_batch").get(pk=preparation.pk)
        assert_no_active_enrollment(locked)
        if locked.status == SeedPreparation.Status.ARCHIVED:
            return locked
        before = locked.status
        invalidate_product_state(locked, reason="archived")
        locked.status = SeedPreparation.Status.ARCHIVED
        locked.archived_at = timezone.now()
        locked.lock_version += 1
        locked.save()
        record_event(locked, "archived", before=before, actor=actor, actor_kind=SeedEvent.ActorKind.USER)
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
            master = batch.product_review.cohort
            version = batch.product_review.cohort_snapshot.get("version")
            if not master or master.status != SeedCohort.Status.ACTIVE or master.version != version:
                raise SeedServiceError("COHORT_VERSION_CHANGED")
            revision_ids = {item["revision_id"] for item in batch.snapshot.get("items", [])}
            if decision == "approve":
                if set(checklist) != revision_ids or any(
                    set(value) != {"facts", "rights", "destination", "provider_identity"} or not all(value.values())
                    for value in checklist.values()
                ):
                    raise SeedServiceError("INVALID_REQUEST", {"checklist": "모든 승인 소재의 검토 항목을 통과시켜주세요."})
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
