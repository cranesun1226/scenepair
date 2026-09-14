from django.db import transaction
from django.utils import timezone

from accounts.models import AdvertiserAccount, IdempotencyRecord
from creative_agent.models import (
    CreativeApproval,
    CreativeJob,
    CreativeProject,
    CreativeRegistration,
    CreativeRevision,
    CreativeRun,
    CreativeSource,
)
from creative_agent.services.deletion import schedule_asset_deletion
from seed_enrollment.models import Order
from seed_preparation.models import SeedPreparation


def purge_due_preparations(*, batch_size=100):
    """휴지통 기한이 지난 광고 내용을 지우고 자산 파일 삭제를 예약한다."""
    due = SeedPreparation.objects.filter(
        status="trashed",
        purge_after__lte=timezone.now(),
        content_purged_at__isnull=True,
    ).exclude(pk__in=Order.objects.exclude(
        status__in=["refunded", "cancelled", "expired", "payment_failed"]
    ).values("preparation_id"))
    count = 0
    for preparation_id, advertiser_id in due.values_list("id", "advertiser_id")[:batch_size]:
        with transaction.atomic():
            AdvertiserAccount.objects.select_for_update().get(pk=advertiser_id)
            preparation = SeedPreparation.objects.select_for_update().select_related("project", "product").get(pk=preparation_id)
            # 후보 조회 후 복원되거나 삭제 시점이 바뀔 수 있어 잠금 안에서 다시 판정한다.
            if (preparation.status != "trashed" or preparation.content_purged_at
                    or not preparation.purge_after or preparation.purge_after > timezone.now()):
                continue
            CreativeProject.objects.select_for_update().get(pk=preparation.project_id)
            if preparation.seed_orders.exclude(status__in=["refunded", "cancelled", "expired", "payment_failed"]).exists():
                continue
            now = timezone.now()
            project_id = preparation.project_id
            for asset in preparation.project.assets.exclude(status__in=["deleting", "deleted"]):
                if (asset.contract_copies.filter(private_storage_key=asset.storage_key).exists()
                        or asset.final_revisions.exclude(draft__project_id=project_id).exists()
                        or asset.background_revisions.exclude(draft__project_id=project_id).exists()):
                    continue
                schedule_asset_deletion(asset)
                asset.status = "deleting"
                asset.original_url = ""
                asset.metadata = {}
                asset.save(update_fields=["status", "original_url", "metadata"])
            preparation.reviews.update(subject_snapshot={}, subject_hash="", checklist={}, cohort_snapshot={}, public_reason="", internal_note="", requested_fields=[], problem_revision_ids=[])
            preparation.approval_batches.update(snapshot={}, snapshot_hash="")
            preparation.events.update(public_reason="")
            # 재시도 응답에 저장된 예전 제품·소재 내용도 함께 제거한다.
            IdempotencyRecord.objects.filter(
                user_id=preparation.advertiser.owner_user_id,
                response_body__preparation__id=str(preparation.id),
            ).update(response_status=410, response_body={"error": {
                "code": "CONTENT_PURGED", "message": "광고 내용이 영구 삭제되었습니다."
            }})
            preparation.assessments.update(
                subject_snapshot={}, evidence=[], requested_fields=[], reason_codes=[], cohort_snapshot={},
                invalidated_at=now, invalidation_reason="content_purged",
            )
            CreativeRun.objects.filter(project_id=project_id).update(
                input_snapshot={},
                analysis={},
                missing_fields=[],
                warnings=[],
                error_code="CONTENT_PURGED",
            )
            CreativeJob.objects.filter(run__project_id=project_id).exclude(
                status__in=["succeeded", "failed", "cancelled"]
            ).update(status="cancelled", error_code="CONTENT_PURGED", completed_at=now)
            CreativeSource.objects.filter(run__project_id=project_id).update(
                requested_url="",
                final_url="",
                title="",
                excerpt="",
                metadata={},
                error_code="CONTENT_PURGED",
            )
            CreativeRevision.objects.filter(draft__project_id=project_id).update(
                payload={},
                source_ids=[],
                claim_ids=[],
                validation={},
                content_hash="",
            )
            CreativeApproval.objects.filter(project_id=project_id).update(
                snapshot={},
                snapshot_hash="",
            )
            CreativeApproval.objects.filter(
                project_id=project_id, revoked_at__isnull=True
            ).update(revoked_at=now, revoke_reason="content_purged")
            CreativeRegistration.objects.filter(project_id=project_id).update(
                snapshot={},
                snapshot_hash="",
                destination_url="",
                external_objects={},
                status="cancelled",
                error_code="CONTENT_PURGED",
            )
            preparation.current_product_assessment = None
            preparation.current_product_review = None
            preparation.current_batch = None
            preparation.project.status = "deleting"
            preparation.project.manual_input = {}
            preparation.project.source_url = ""
            preparation.project.destination_config = {}
            preparation.project.title = ""
            preparation.project.rights_attested_at = None
            preparation.project.rights_notice_version = ""
            preparation.project.save()
            preparation.product.url = f"https://deleted.invalid/{preparation.product_id}"
            preparation.product.name = ""
            preparation.product.description = ""
            preparation.product.save()
            preparation.content_purged_at = now
            preparation.lock_version += 1
            preparation.save()
            count += 1
    return count
