import hashlib
import io
import tempfile
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from PIL import Image

from creative_agent.models import (
    CreativeAsset,
    CreativeDraft,
    CreativeRevision,
    CreativeRun,
    CreativeSource,
)
from creative_agent.services.common import content_hash
from creative_agent.services.storage import delete_bytes, save_bytes
from seed_preparation.models import SeedApprovalBatch, SeedCohort, SeedPreparation, SeedReview
from seed_preparation.services import (
    SeedServiceError,
    approve_revisions,
    archive_preparation,
    create_preparation,
    decide_review,
    edit_draft,
    edit_product,
    restore_preparation,
    trash_preparation,
    update_preparation,
)

from .base import SeedApiMixin


class SeedPreparationServiceTests(SeedApiMixin, TestCase):
    def setUp(self):
        self.asset_root = tempfile.TemporaryDirectory()
        self.addCleanup(self.asset_root.cleanup)
        storage_override = override_settings(CREATIVE_STORAGE_ROOT=self.asset_root.name)
        storage_override.enable()
        self.addCleanup(storage_override.disable)
        self.user, self.advertiser = self.create_advertiser("service-owner")
        self.reviewer = get_user_model().objects.create_user("seed-reviewer", is_staff=True)
        self.cohort = SeedCohort.objects.create(
            slug="solo-content",
            name="1인 사업자의 반복 콘텐츠 제작",
            target_customer="1인 사업자",
            problem="콘텐츠 제작 시간 부족",
            purchase_context="홍보 문구 준비",
            conversion_difficulty="medium",
            include_examples="콘텐츠 초안 자동화",
            exclude_examples="오프라인 물품",
            status="active",
        )
        self.preparation = create_preparation(self.user, self.advertiser, self.seed_payload())
        snapshot = {
            "input_version": 1,
            "input_snapshot": {
                "source_url": self.preparation.project.source_url,
                "manual_input": self.preparation.project.manual_input,
            },
            "analysis_run_id": None,
            "analysis": {},
            "resolved_product": {
                "name": "Seed 제품 one", "provider_name": "예시 제공자",
                "url": "https://example.com/one", "description": "설명",
                "target_audience": "작은 팀", "benefits": ["정리"], "price_text": "",
            },
        }
        run = CreativeRun.objects.create(
            project=self.preparation.project, sequence=1, kind="analyze_only", input_version=1,
            input_snapshot=snapshot["input_snapshot"], input_hash=content_hash(snapshot["input_snapshot"]),
            status="ready", stage="finalize", prompt_version="test", model_config={},
            budget_limit_usd=Decimal("1.5"), deadline_at=timezone.now(),
        )
        snapshot["analysis_run_id"] = str(run.id)
        review = SeedReview.objects.create(
            preparation=self.preparation, kind="product", input_version=1, analysis_run=run,
            subject_snapshot=snapshot, subject_hash=content_hash(snapshot),
        )
        self.preparation.status = "product_review_pending"
        self.preparation.current_product_review = review
        self.preparation.save()
        self.review = review

    def approve_product(self):
        review, preparation = decide_review(
            self.review.id,
            actor=self.reviewer,
            expected_lock_version=self.preparation.lock_version,
            subject_hash=self.review.subject_hash,
            decision="approve",
            checklist={"landing": True, "category": True, "evidence": True, "comparability": True},
            cohort=self.cohort,
            cohort_version=self.cohort.version,
            public_reason="고객과 해결 문제가 같아 비교 가능한 경쟁군입니다.",
        )
        self.preparation = preparation
        self.review = review

    def create_revision(self, slot):
        output = io.BytesIO()
        Image.new("RGB", (1440, 1800), color=(220, 230, 220)).save(output, format="PNG")
        raw = output.getvalue()
        storage_key = f"test/{slot}.png"
        save_bytes(storage_key, raw)
        draft = CreativeDraft.objects.create(project=self.preparation.project, slot=slot, concept_type="benefit")
        asset = CreativeAsset.objects.create(
            project=self.preparation.project, kind="final_card", storage_key=storage_key,
            sha256=hashlib.sha256(raw).hexdigest(), mime_type="image/png", byte_size=len(raw), width=1440, height=1800,
            usage="creative_allowed", rights_basis="generated", status="ready",
        )
        payload = {
            "schema_version": 1, "concept_type": "benefit", "concept_title": f"방향 {slot}",
            "key_message": "업무를 정리하세요", "copy": {"primary_text": "본문", "headline": "제목", "description": "설명", "cta": "LEARN_MORE"},
            "image_copy": {"headline": "제목", "supporting": "보조", "badge": None, "cta_label": "자세히"},
            "strategy": {"audience": "작은 팀", "hook": "정리", "benefit": "시간 절약", "intent": "확인", "claim_ids": []},
            "visual": {}, "destination": {"mode": "direct_product", "url": "https://example.com/one"},
            "claim_bindings": [], "review_items": [],
        }
        revision = CreativeRevision.objects.create(
            draft=draft, number=1, input_version=1, payload=payload,
            final_asset=asset, content_hash=content_hash(payload), validation={"qa": "passed"},
            status="ready", author_kind="ai",
        )
        draft.current_revision = revision
        draft.save(update_fields=["current_revision"])
        return revision

    def test_multi_approval_snapshot_and_final_review_are_atomic(self):
        self.approve_product()
        revisions = [self.create_revision(1), self.create_revision(3)]
        preparation, batch = approve_revisions(
            self.preparation,
            {
                "expected_input_version": 1,
                "revision_ids": [item.id for item in revisions],
                "product_review_id": self.review.id,
                "notice_version": "seed-preparation-2026-09.v1",
                "confirmations": {"facts": True, "rights": True, "future_visibility_notice": True, "preparation_only": True},
            },
            self.user,
        )
        self.assertEqual(preparation.status, "creative_review_pending")
        self.assertEqual(batch.items.count(), 2)
        self.assertEqual(batch.snapshot["budget_notice"]["total_amount"], 20_000)
        self.assertEqual(batch.snapshot["budget_notice"]["charged_amount"], 0)
        self.assertEqual([item["slot"] for item in batch.snapshot["items"]], [1, 3])
        self.assertEqual(SeedReview.objects.filter(kind="creative", status="pending").count(), 1)

    def test_prepared_requires_all_creatives_to_pass(self):
        self.approve_product()
        revision = self.create_revision(1)
        preparation, batch = approve_revisions(
            self.preparation,
            {"expected_input_version": 1, "revision_ids": [revision.id], "product_review_id": self.review.id,
             "notice_version": "seed-preparation-2026-09.v1",
             "confirmations": {"facts": True, "rights": True, "future_visibility_notice": True, "preparation_only": True}},
            self.user,
        )
        creative_review = batch.reviews.get()
        _, prepared = decide_review(
            creative_review.id, actor=self.reviewer, expected_lock_version=preparation.lock_version,
            subject_hash=batch.snapshot_hash, decision="approve",
            checklist={str(revision.id): {"facts": True, "rights": True, "destination": True, "provider_identity": True}},
            public_reason="승인된 소재의 사실과 권리, 목적지를 모두 확인했습니다.",
        )
        self.assertEqual(prepared.status, SeedPreparation.Status.PREPARED)
        self.assertIsNotNone(prepared.prepared_at)
        self.assertEqual(SeedApprovalBatch.objects.filter(revoked_at__isnull=True).count(), 1)

    def test_approval_rechecks_destination_cta_and_asset_contract(self):
        self.approve_product()
        revision = self.create_revision(1)
        revision.payload["copy"]["cta"] = "SHOP_NOW"
        revision.save(update_fields=["payload"])
        with self.assertRaisesMessage(SeedServiceError, "APPROVAL_STALE"):
            approve_revisions(
                self.preparation,
                {
                    "expected_input_version": 1,
                    "revision_ids": [revision.id],
                    "product_review_id": self.review.id,
                    "notice_version": "seed-preparation-2026-09.v1",
                    "confirmations": {
                        "facts": True,
                        "rights": True,
                        "future_visibility_notice": True,
                        "preparation_only": True,
                    },
                },
                self.user,
            )
        self.assertEqual(SeedApprovalBatch.objects.count(), 0)

    def test_approval_rejects_missing_asset_file(self):
        self.approve_product()
        revision = self.create_revision(1)
        delete_bytes(revision.final_asset.storage_key)

        with self.assertRaisesMessage(SeedServiceError, "ASSET_INVALID"):
            approve_revisions(
                self.preparation,
                {
                    "expected_input_version": 1,
                    "revision_ids": [revision.id],
                    "product_review_id": self.review.id,
                    "notice_version": "seed-preparation-2026-09.v1",
                    "confirmations": {
                        "facts": True,
                        "rights": True,
                        "future_visibility_notice": True,
                        "preparation_only": True,
                    },
                },
                self.user,
            )
        self.assertEqual(SeedApprovalBatch.objects.count(), 0)

    def test_trashed_content_purge_clears_related_creative_records(self):
        self.approve_product()
        revision = self.create_revision(1)
        preparation, batch = approve_revisions(
            self.preparation,
            {
                "expected_input_version": 1,
                "revision_ids": [revision.id],
                "product_review_id": self.review.id,
                "notice_version": "seed-preparation-2026-09.v1",
                "confirmations": {
                    "facts": True,
                    "rights": True,
                    "future_visibility_notice": True,
                    "preparation_only": True,
                },
            },
            self.user,
        )
        source = CreativeSource.objects.create(
            run=self.review.analysis_run,
            kind=CreativeSource.Kind.PAGE,
            requested_url="https://example.com/private",
            final_url="https://example.com/private",
            title="수집 제목",
            excerpt="수집 원문",
            content_hash="b" * 64,
            status=CreativeSource.Status.OK,
            metadata={"private": "value"},
        )
        revision.final_asset.original_url = "https://example.com/private-image.png"
        revision.final_asset.metadata = {"private": "value"}
        revision.final_asset.save(update_fields=["original_url", "metadata"])
        preparation = trash_preparation(preparation, self.user)
        preparation.purge_after = timezone.now() - timedelta(days=1)
        preparation.save(update_fields=["purge_after"])

        call_command("purge_seed_preparations", stdout=io.StringIO())

        preparation.refresh_from_db()
        preparation.project.refresh_from_db()
        self.review.analysis_run.refresh_from_db()
        source.refresh_from_db()
        revision.refresh_from_db()
        revision.final_asset.refresh_from_db()
        approval = batch.items.get().approval
        approval.refresh_from_db()
        self.assertIsNotNone(preparation.content_purged_at)
        self.assertEqual(preparation.project.manual_input, {})
        self.assertEqual(self.review.analysis_run.input_snapshot, {})
        self.assertEqual(self.review.analysis_run.analysis, {})
        self.assertEqual(source.requested_url, "")
        self.assertEqual(source.excerpt, "")
        self.assertEqual(revision.payload, {})
        self.assertEqual(approval.snapshot, {})
        self.assertEqual(revision.final_asset.original_url, "")
        self.assertEqual(revision.final_asset.metadata, {})

        from seed_preparation.views import preparation_data

        self.assertEqual(preparation_data(preparation)["drafts"], [])

    def prepare_with_batch(self):
        self.approve_product()
        revision = self.create_revision(1)
        preparation, batch = approve_revisions(
            self.preparation,
            {"expected_input_version": 1, "revision_ids": [revision.id], "product_review_id": self.review.id,
             "notice_version": "seed-preparation-2026-09.v1",
             "confirmations": {"facts": True, "rights": True, "future_visibility_notice": True, "preparation_only": True}},
            self.user,
        )
        preparation.status = "prepared"
        preparation.save(update_fields=["status"])
        return preparation, batch, revision

    def test_product_edit_entry_and_noop_preserve_approval(self):
        preparation, batch, revision = self.prepare_with_batch()
        edit_product(preparation)
        unchanged = update_preparation(preparation, {"manual_input": {**preparation.project.manual_input, "desired_direction": "", "price_text": ""}})
        self.assertEqual(unchanged.status, "prepared")
        batch.refresh_from_db()
        self.assertIsNone(batch.revoked_at)
        revision.refresh_from_db()
        self.assertEqual(revision.status, "ready")

    def test_product_change_invalidates_only_on_confirmed_save(self):
        preparation, batch, revision = self.prepare_with_batch()
        data = {"manual_input": {"product_name": "변경된 제품"}, "rights_attested": True,
                "rights_notice_version": "creative-assets-2026-09.v1"}
        with self.assertRaisesMessage(SeedServiceError, "CONFIRM_INVALIDATION_REQUIRED"):
            update_preparation(preparation, data)
        updated = update_preparation(preparation, data | {"confirm_invalidation": True})
        self.assertEqual(updated.status, "draft")
        self.assertIsNone(updated.current_product_review_id)
        batch.refresh_from_db()
        revision.refresh_from_db()
        self.assertIsNotNone(batch.revoked_at)
        self.assertEqual(revision.status, "stale")
        updated.project.refresh_from_db()
        self.assertEqual(updated.project.input_version, 2)

    def test_creative_edit_retains_product_and_other_material(self):
        preparation, batch, revision = self.prepare_with_batch()
        other = self.create_revision(2)
        data = {"base_revision_id": revision.id, "copy": {"headline": "바꾼 문구"}}
        with self.assertRaisesMessage(SeedServiceError, "CONFIRM_INVALIDATION_REQUIRED"):
            edit_draft(preparation, revision.draft_id, data, self.user)
        updated, _, run = edit_draft(preparation, revision.draft_id, data | {"confirm_invalidation": True}, self.user)
        self.assertEqual(updated.status, "generating")
        self.assertEqual(updated.current_product_review_id, self.review.id)
        self.assertEqual(updated.project.input_version, 1)
        self.assertEqual(run.base_revision_id, revision.id)
        batch.refresh_from_db()
        other.refresh_from_db()
        revision.refresh_from_db()
        self.assertIsNotNone(batch.revoked_at)
        self.assertEqual(other.status, "ready")
        self.assertEqual(revision.status, "ready")

    def test_creative_noop_preserves_approval_without_confirmation(self):
        preparation, batch, revision = self.prepare_with_batch()
        updated, _, run = edit_draft(preparation, revision.draft_id,
            {"base_revision_id": revision.id, "copy": revision.payload["copy"]}, self.user)
        self.assertIsNone(run)
        self.assertEqual(updated.status, "prepared")
        batch.refresh_from_db()
        self.assertIsNone(batch.revoked_at)

    def test_archive_keeps_content_and_restores_without_approval(self):
        preparation, batch, revision = self.prepare_with_batch()
        archived = archive_preparation(preparation, self.user)
        archived.archived_at = timezone.now() - timedelta(days=90)
        archived.save(update_fields=["archived_at"])
        revision.final_asset.expires_at = timezone.now() - timedelta(days=1)
        revision.final_asset.save(update_fields=["expires_at"])
        call_command("purge_seed_preparations", stdout=io.StringIO())
        call_command("purge_creative_data", stdout=io.StringIO())
        archived.refresh_from_db()
        revision.final_asset.refresh_from_db()
        self.assertIsNone(archived.content_purged_at)
        self.assertEqual(revision.final_asset.status, "ready")
        restored = restore_preparation(archived, self.user)
        self.assertEqual(restored.status, "creative_editing")
        self.assertEqual(restored.current_product_review_id, self.review.id)
        self.assertIsNone(restored.current_batch_id)
        revision.refresh_from_db()
        self.assertEqual(revision.status, "ready")

    def test_trash_expiry_and_restore_capacity(self):
        trashed = trash_preparation(self.preparation, self.user)
        self.advertiser.seed_creation_limit = 1
        self.advertiser.save(update_fields=["seed_creation_limit"])
        create_preparation(self.user, self.advertiser, self.seed_payload("other"))
        with self.assertRaisesMessage(SeedServiceError, "LIMIT_REACHED"):
            restore_preparation(trashed, self.user)
        trashed.purge_after = timezone.now()
        trashed.save(update_fields=["purge_after"])
        with self.assertRaisesMessage(SeedServiceError, "RESTORE_EXPIRED"):
            restore_preparation(trashed, self.user)

    def test_restored_item_is_not_purged_and_retrash_resets_deadline(self):
        trashed = trash_preparation(self.preparation, self.user)
        original_deadline = trashed.purge_after
        restored = restore_preparation(trashed, self.user)
        call_command("purge_seed_preparations", stdout=io.StringIO())
        restored.refresh_from_db()
        self.assertIsNone(restored.content_purged_at)
        trashed_again = trash_preparation(restored, self.user)
        self.assertGreater(trashed_again.purge_after, original_deadline)

    def test_legacy_archive_migration_preserves_deadline(self):
        import importlib

        from django.apps import apps

        archived = archive_preparation(self.preparation, self.user)
        timestamp = timezone.now() - timedelta(days=10)
        archived.archived_at = timestamp
        archived.save(update_fields=["archived_at"])
        migration = importlib.import_module("seed_preparation.migrations.0003_advertising_lifecycle")
        migration.migrate_legacy_archives(apps, None)
        archived.refresh_from_db()
        self.assertEqual(archived.status, "trashed")
        self.assertEqual(archived.purge_after, timestamp + timedelta(days=30))
        self.assertEqual(restore_preparation(archived, self.user).status, "draft")

    def test_trash_cancels_worker_lease_and_late_result(self):
        import uuid

        from creative_agent.models import CreativeJob
        from creative_agent.services.openai_client import ProviderError
        from creative_agent.services.pipeline import finalize

        self.approve_product()
        run = self.review.analysis_run
        run.kind = "generate_from_review"
        run.status = "running"
        run.save(update_fields=["kind", "status"])
        self.preparation.status = "generating"
        self.preparation.save(update_fields=["status"])
        token = uuid.uuid4()
        job = CreativeJob.objects.create(run=run, kind="finalize", status="running",
            dedupe_key=f"trash:{run.id}", lease_token=token,
            lease_expires_at=timezone.now() + timedelta(minutes=5))
        trashed = trash_preparation(self.preparation, self.user)
        with self.assertRaisesMessage(ProviderError, "STALE_JOB"):
            finalize(job, token)
        job.refresh_from_db()
        trashed.refresh_from_db()
        self.assertIsNone(job.lease_token)
        self.assertEqual(trashed.status, "trashed")

    def test_expired_trash_deletes_file_and_cached_response(self):
        import uuid

        from accounts.models import IdempotencyRecord
        from creative_agent.services.deletion import process_next_deletion
        from creative_agent.services.storage import read_bytes

        self.approve_product()
        revision = self.create_revision(1)
        cached = IdempotencyRecord.objects.create(user=self.user, operation="seed_update", key=uuid.uuid4(),
            request_hash="d" * 64, response_status=200,
            response_body={"preparation": {"id": str(self.preparation.id), "product_input": {"private": "지울 내용"}}},
            expires_at=timezone.now() + timedelta(days=1))
        trashed = trash_preparation(self.preparation, self.user)
        trashed.purge_after = timezone.now() - timedelta(seconds=1)
        trashed.save(update_fields=["purge_after"])
        call_command("purge_seed_preparations", stdout=io.StringIO())
        while process_next_deletion():
            pass
        with self.assertRaises(FileNotFoundError):
            read_bytes(revision.final_asset.storage_key)
        cached.refresh_from_db()
        self.assertEqual(cached.response_status, 410)
        self.assertNotIn("preparation", cached.response_body)
        with self.assertRaisesMessage(SeedServiceError, "RESTORE_EXPIRED"):
            restore_preparation(trashed, self.user)
