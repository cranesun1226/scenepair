import uuid
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from creative_agent.models import (
    CreativeAsset,
    CreativeDeletionJob,
    CreativeJob,
    CreativeProject,
    CreativeRegistration,
    CreativeRevision,
    CreativeRun,
    CreativeSource,
)

from .storage import delete_bytes


def schedule_asset_deletion(asset):
    provider_file_id = str(asset.metadata.get("provider_file_id", ""))[:128]
    return CreativeDeletionJob.objects.get_or_create(
        dedupe_key=f"{asset.storage_key}:{provider_file_id}",
        defaults={
            "advertiser": asset.project.advertiser,
            "asset": asset,
            "storage_key": asset.storage_key,
            "provider_file_id": provider_file_id,
            "next_run_at": timezone.now(),
        },
    )[0]


def purge_for_user(user):
    advertiser = getattr(user, "advertiser_account", None)
    if not advertiser:
        return 0
    with transaction.atomic():
        from seed_preparation.models import (
            SeedApprovalBatch,
            SeedEvent,
            SeedPreparation,
            SeedReview,
        )

        now = timezone.now()
        preparations = SeedPreparation.objects.select_for_update().filter(advertiser=advertiser)
        preparations.update(
            status=SeedPreparation.Status.ARCHIVED,
            current_product_review=None,
            current_batch=None,
            last_error_code="ACCOUNT_DELETED",
            prepared_at=None,
            archived_at=now,
            content_purged_at=now,
        )
        SeedReview.objects.filter(preparation__advertiser=advertiser).update(
            status=SeedReview.Status.CANCELLED,
            subject_snapshot={},
            subject_hash="",
            checklist={},
            cohort_snapshot={},
            public_reason="",
            internal_note="",
            requested_fields=[],
            problem_revision_ids=[],
            decided_at=now,
        )
        SeedApprovalBatch.objects.filter(preparation__advertiser=advertiser).update(
            snapshot={}, snapshot_hash="", revoked_at=now, revoke_reason="account_deleted"
        )
        SeedEvent.objects.filter(preparation__advertiser=advertiser).update(public_reason="")
        projects = CreativeProject.objects.select_for_update().filter(advertiser=advertiser)
        project_ids = list(projects.values_list("id", flat=True))
        projects.update(status=CreativeProject.Status.DELETING, manual_input={}, destination_config={}, source_url="", title="")
        CreativeRun.objects.filter(project_id__in=project_ids).update(
            status=CreativeRun.Status.CANCELLED,
            input_snapshot={},
            analysis={},
            missing_fields=[],
            warnings=[],
            error_code="ACCOUNT_DELETED",
            completed_at=timezone.now(),
        )
        CreativeJob.objects.filter(run__project_id__in=project_ids).exclude(
            status__in=[CreativeJob.Status.SUCCEEDED, CreativeJob.Status.FAILED, CreativeJob.Status.CANCELLED]
        ).update(status=CreativeJob.Status.CANCELLED, error_code="ACCOUNT_DELETED")
        CreativeSource.objects.filter(run__project_id__in=project_ids).update(
            requested_url="", final_url="", title="", excerpt="", metadata={}, error_code="ACCOUNT_DELETED"
        )
        CreativeRevision.objects.filter(draft__project_id__in=project_ids).update(
            payload={}, source_ids=[], claim_ids=[], validation={}, content_hash=""
        )
        for approval in user.creative_approvals.filter(project_id__in=project_ids):
            approval.snapshot = {}
            approval.snapshot_hash = ""
            approval.revoked_at = approval.revoked_at or timezone.now()
            approval.revoke_reason = "account_deleted"
            approval.save(update_fields=["snapshot", "snapshot_hash", "revoked_at", "revoke_reason"])
        CreativeRegistration.objects.filter(project_id__in=project_ids).update(
            snapshot={},
            snapshot_hash="",
            destination_url="",
            external_objects={},
            status=CreativeRegistration.Status.CANCELLED,
            error_code="ACCOUNT_DELETED",
        )
        assets = list(CreativeAsset.objects.select_for_update().filter(project_id__in=project_ids).exclude(status="deleted"))
        for asset in assets:
            schedule_asset_deletion(asset)
            asset.status = CreativeAsset.Status.DELETING
            asset.save(update_fields=["status"])
    return len(assets)


def claim_deletion(now=None):
    now = now or timezone.now()
    with transaction.atomic():
        job = (
            CreativeDeletionJob.objects.select_for_update(skip_locked=True)
            .filter(status__in=["pending", "retry"], next_run_at__lte=now)
            .order_by("next_run_at", "created_at")
            .first()
        )
        if not job:
            return None
        job.status = CreativeDeletionJob.Status.RUNNING
        job.attempts += 1
        job.lease_token = uuid.uuid4()
        job.lease_expires_at = now + timedelta(minutes=5)
        job.save(update_fields=["status", "attempts", "lease_token", "lease_expires_at"])
        return job.id, job.lease_token


def process_next_deletion():
    claim = claim_deletion()
    if not claim:
        return False
    job_id, token = claim
    job = CreativeDeletionJob.objects.get(pk=job_id)
    try:
        delete_bytes(job.storage_key)
        # 외부 provider file ID 삭제는 Files API 연동 시 전용 adapter에서 처리한다.
    except OSError as exc:
        with transaction.atomic():
            locked = CreativeDeletionJob.objects.select_for_update().get(pk=job_id)
            if locked.lease_token != token:
                return True
            locked.status = CreativeDeletionJob.Status.RETRY if locked.attempts < 3 else CreativeDeletionJob.Status.FAILED
            locked.next_run_at = timezone.now() + timedelta(minutes=locked.attempts)
            locked.error_code = type(exc).__name__[:64]
            locked.lease_token = None
            locked.lease_expires_at = None
            locked.save()
        return True
    with transaction.atomic():
        locked = CreativeDeletionJob.objects.select_for_update().get(pk=job_id)
        if locked.lease_token != token:
            return True
        if locked.asset_id:
            CreativeAsset.objects.filter(pk=locked.asset_id).update(status=CreativeAsset.Status.DELETED)
        locked.asset = None
        locked.status = CreativeDeletionJob.Status.COMPLETED
        locked.completed_at = timezone.now()
        locked.lease_token = None
        locked.lease_expires_at = None
        locked.save(
            update_fields=["asset", "status", "completed_at", "lease_token", "lease_expires_at"]
        )
    return True
