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
)

from .base import SeedApiMixin


@override_settings(SEED_PREPARATION_ENABLED=True)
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

    def test_archived_content_purge_clears_related_creative_records(self):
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
        preparation = archive_preparation(preparation, self.user)
        preparation.archived_at = timezone.now() - timedelta(days=31)
        preparation.save(update_fields=["archived_at"])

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
