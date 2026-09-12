from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from creative_agent.models import (
    CreativeApproval,
    CreativeJob,
    CreativeRegistration,
    CreativeRevision,
    CreativeRun,
    CreativeSource,
)
from creative_agent.services.deletion import schedule_asset_deletion
from seed_preparation.models import SeedPreparation


class Command(BaseCommand):
    help = "보관 후 30일이 지난 Seed 준비 건의 개인·소재 내용을 삭제 대상으로 만듭니다."

    def handle(self, *args, **options):
        due = SeedPreparation.objects.filter(
            status="archived",
            archived_at__lte=timezone.now() - timedelta(days=30),
            content_purged_at__isnull=True,
        )
        count = 0
        for preparation_id in due.values_list("id", flat=True):
            with transaction.atomic():
                preparation = SeedPreparation.objects.select_for_update().select_related("project", "product").get(pk=preparation_id)
                if preparation.seed_orders.exclude(status__in=["refunded", "cancelled", "expired", "payment_failed"]).exists():
                    continue
                now = timezone.now()
                project_id = preparation.project_id
                for asset in preparation.project.assets.exclude(status__in=["deleting", "deleted"]):
                    schedule_asset_deletion(asset)
                    asset.status = "deleting"
                    asset.original_url = ""
                    asset.metadata = {}
                    asset.save(update_fields=["status", "original_url", "metadata"])
                preparation.reviews.update(subject_snapshot={}, subject_hash="", checklist={}, cohort_snapshot={}, public_reason="", internal_note="")
                preparation.approval_batches.update(snapshot={}, snapshot_hash="")
                preparation.events.update(public_reason="")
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
        self.stdout.write(self.style.SUCCESS(f"Seed 준비 내용 정리 완료 · {count}건"))
