import hashlib
import io
import tempfile
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone
from PIL import Image

from creative_agent.models import (
    CreativeAsset,
    CreativeDraft,
    CreativeJob,
    CreativeProject,
    CreativeRevision,
    CreativeRun,
)
from creative_agent.services.common import content_hash
from creative_agent.services.pipeline import process_next_job
from creative_agent.services.storage import save_bytes
from growth.models import Product
from seed_preparation.legacy import migrate_seed_workflow
from seed_preparation.models import (
    SeedAssessment,
    SeedCohort,
    SeedLegacyLink,
    SeedPreparation,
    SeedReview,
)
from seed_preparation.services import decide_review, revalidate_import

from .base import SeedApiMixin


class SeedLegacyMigrationTests(SeedApiMixin, TestCase):
    def setUp(self):
        self.asset_root = tempfile.TemporaryDirectory()
        self.addCleanup(self.asset_root.cleanup)
        storage_override = override_settings(CREATIVE_STORAGE_ROOT=self.asset_root.name)
        storage_override.enable()
        self.addCleanup(storage_override.disable)
        self.user, self.advertiser = self.create_advertiser("legacy-owner")
        self.product = Product.objects.create(
            advertiser=self.advertiser,
            name="기존 제품",
            description="기존 설명",
            url="https://example.com/legacy",
        )
        self.project = CreativeProject.objects.create(
            advertiser=self.advertiser,
            product=self.product,
            source_url=self.product.url,
            title=self.product.name,
            input_mode=CreativeProject.InputMode.MIXED,
            manual_input={
                "product_name": self.product.name,
                "provider_name": "기존 제공자",
                "description": self.product.description,
                "target_audience": "작은 팀",
                "benefits": ["업무 정리"],
            },
            destination_config={"mode": "direct_product", "url": self.product.url},
            created_by=self.user,
        )

    def add_revision(self, *, store=True):
        output = io.BytesIO()
        Image.new("RGB", (1440, 1800), color=(210, 220, 230)).save(
            output, format="PNG"
        )
        raw = output.getvalue()
        key = f"legacy/{self.project.id}.png"
        if store:
            save_bytes(key, raw)
        asset = CreativeAsset.objects.create(
            project=self.project,
            kind=CreativeAsset.Kind.FINAL_CARD,
            storage_key=key,
            sha256=hashlib.sha256(raw).hexdigest(),
            mime_type="image/png",
            byte_size=len(raw),
            width=1440,
            height=1800,
            usage=CreativeAsset.Usage.CREATIVE_ALLOWED,
            rights_basis=CreativeAsset.RightsBasis.GENERATED,
            status=CreativeAsset.Status.READY,
        )
        draft = CreativeDraft.objects.create(
            project=self.project, slot=1, concept_type="benefit"
        )
        payload = {
            "schema_version": 1,
            "concept_type": "benefit",
            "copy": {"cta": "LEARN_MORE"},
            "destination": {"mode": "direct_product", "url": self.product.url},
        }
        revision = CreativeRevision.objects.create(
            draft=draft,
            number=1,
            input_version=1,
            payload=payload,
            final_asset=asset,
            content_hash=content_hash(payload),
            validation={"qa": "passed"},
            status=CreativeRevision.Status.READY,
            author_kind=CreativeRevision.AuthorKind.AI,
        )
        draft.current_revision = revision
        draft.save(update_fields=["current_revision"])
        return revision

    def test_dry_run_is_read_only_and_apply_is_idempotent(self):
        self.add_revision()
        original = {
            "name": self.product.name,
            "description": self.product.description,
            "url": self.product.url,
        }

        dry_run = migrate_seed_workflow(apply=False)
        self.assertEqual(dry_run["products"], 1)
        self.assertEqual(SeedLegacyLink.objects.count(), 0)
        self.assertEqual(SeedPreparation.objects.count(), 0)

        first = migrate_seed_workflow(apply=True)
        preparation = SeedPreparation.objects.get()
        self.assertEqual(first["ready"], 1)
        self.assertEqual(preparation.origin, SeedPreparation.Origin.LEGACY_IMPORT)
        self.assertEqual(preparation.status, SeedPreparation.Status.CREATIVE_EDITING)
        self.assertEqual(preparation.project.drafts.count(), 1)
        self.assertEqual(SeedLegacyLink.objects.count(), 2)

        second = migrate_seed_workflow(apply=True)
        self.assertEqual(second["copies"], 0)
        self.assertEqual(SeedPreparation.objects.count(), 1)
        self.assertEqual(preparation.project.drafts.count(), 1)
        self.product.refresh_from_db()
        self.assertEqual(
            {"name": self.product.name, "description": self.product.description, "url": self.product.url},
            original,
        )

    def test_public_product_without_advertiser_is_not_a_migration_candidate(self):
        Product.objects.create(
            name="공개 추천 제품",
            url="https://example.com/public",
            advertiser=None,
        )

        result = migrate_seed_workflow(apply=False)

        self.assertEqual(result["products"], 1)
        self.assertEqual(result["ready"], 1)

    def test_missing_file_is_failed_without_exposing_partial_target(self):
        self.add_revision(store=False)

        result = migrate_seed_workflow(apply=True)

        self.assertEqual(result["failed"], 1)
        self.assertEqual(SeedPreparation.objects.count(), 0)
        link = SeedLegacyLink.objects.get(source_kind="product")
        self.assertEqual(link.status, SeedLegacyLink.Status.FAILED)
        self.assertEqual(link.error_code, "ASSET_MISSING")

    def test_running_source_is_deferred_without_starting_new_work(self):
        CreativeRun.objects.create(
            project=self.project,
            sequence=1,
            kind=CreativeRun.Kind.INITIAL,
            input_version=1,
            input_snapshot={},
            input_hash="a" * 64,
            status=CreativeRun.Status.RUNNING,
            prompt_version="test",
            model_config={},
            budget_limit_usd=Decimal("1"),
            deadline_at=timezone.now(),
        )

        result = migrate_seed_workflow(apply=True)

        self.assertEqual(result["deferred"], 1)
        self.assertEqual(SeedPreparation.objects.count(), 0)
        self.assertTrue(
            SeedLegacyLink.objects.filter(status=SeedLegacyLink.Status.DEFERRED).exists()
        )

    @override_settings(AI_CREATIVE_ENABLED=True, OPENAI_API_KEY="test-key")
    def test_import_revalidation_keeps_revision_and_creates_no_image_job(self):
        from .test_unified_workflow import FakeSeedProvider

        original = self.add_revision()
        SeedCohort.objects.create(
            slug="legacy-team",
            name="작은 팀의 반복 업무 정리",
            target_customer="작은 팀 운영자",
            problem="반복 업무 정리",
            purchase_context="업무 관리 도구 선택",
            conversion_difficulty="medium",
            include_examples="업무 관리 서비스",
            exclude_examples="의료, 금융",
            status=SeedCohort.Status.ACTIVE,
        )
        migrate_seed_workflow(apply=True)
        preparation = SeedPreparation.objects.get()
        copied = preparation.project.drafts.get(slot=1).current_revision

        revalidate_import(
            preparation,
            {
                "expected_input_version": preparation.project.input_version,
                "rights_attested": True,
                "rights_notice_version": "creative-assets-2026-09.v1",
            },
        )
        with patch(
            "creative_agent.services.pipeline.collect_page",
            return_value={
                "excerpt": "반복 업무를 한 화면에서 정리합니다.",
                "final_url": preparation.project.source_url,
                "title": "제품",
                "links": [],
                "images": [],
            },
        ):
            for _ in range(20):
                if not process_next_job(provider=FakeSeedProvider()):
                    break
            else:
                self.fail("이관 검사 큐가 제한 횟수 안에 끝나지 않았습니다.")

        preparation.refresh_from_db()
        copied.refresh_from_db()
        self.assertEqual(preparation.status, SeedPreparation.Status.CREATIVE_EDITING)
        self.assertEqual(copied.id, preparation.project.drafts.get(slot=1).current_revision_id)
        self.assertEqual(
            CreativeRevision.objects.filter(draft__project=preparation.project).count(), 1
        )
        self.assertFalse(CreativeJob.objects.filter(kind=CreativeJob.Kind.IMAGE).exists())
        self.assertTrue(
            preparation.assessments.filter(
                stage=SeedAssessment.Stage.CREATIVE,
                revision=copied,
                outcome=SeedAssessment.Outcome.PASS,
            ).exists()
        )
        self.assertNotEqual(original.id, copied.id)

    @override_settings(AI_CREATIVE_ENABLED=True, OPENAI_API_KEY="test-key")
    def test_import_product_exception_resumes_validation_not_generation(self):
        from .test_unified_workflow import FakeSeedProvider

        self.add_revision()
        cohort = SeedCohort.objects.create(
            slug="legacy-review-team",
            name="작은 팀의 반복 업무 검토",
            target_customer="작은 팀 운영자",
            problem="반복 업무 정리",
            purchase_context="업무 관리 도구 선택",
            conversion_difficulty="medium",
            include_examples="업무 관리 서비스",
            exclude_examples="의료, 금융",
            status=SeedCohort.Status.ACTIVE,
        )
        migrate_seed_workflow(apply=True)
        preparation = SeedPreparation.objects.get()
        revalidate_import(
            preparation,
            {
                "expected_input_version": preparation.project.input_version,
                "rights_attested": True,
                "rights_notice_version": "creative-assets-2026-09.v1",
            },
        )
        with patch(
            "creative_agent.services.pipeline.collect_page",
            return_value={
                "excerpt": "반복 업무를 한 화면에서 정리합니다.",
                "final_url": preparation.project.source_url,
                "title": "제품",
                "links": [],
                "images": [],
            },
        ):
            self.assertTrue(process_next_job(provider=FakeSeedProvider(risk=True)))
            self.assertTrue(process_next_job(provider=FakeSeedProvider(risk=True)))

        preparation.refresh_from_db()
        review = SeedReview.objects.get(status=SeedReview.Status.PENDING)
        staff = get_user_model().objects.create_user("legacy-reviewer", is_staff=True)
        decide_review(
            review.id,
            actor=staff,
            expected_lock_version=preparation.lock_version,
            subject_hash=review.subject_hash,
            decision="approve",
            checklist={
                "landing": True,
                "category": True,
                "evidence": True,
                "comparability": True,
            },
            cohort=cohort,
            cohort_version=cohort.version,
            public_reason="제품과 경쟁군의 비교 근거를 확인하여 계속 진행합니다.",
        )

        preparation.refresh_from_db()
        resumed = preparation.project.runs.order_by("-sequence").first()
        self.assertEqual(preparation.status, SeedPreparation.Status.GENERATING)
        self.assertTrue(resumed.input_snapshot["revalidate_only"])
        self.assertEqual(
            resumed.jobs.filter(kind=CreativeJob.Kind.VALIDATE).count(), 1
        )
        self.assertFalse(resumed.jobs.filter(kind=CreativeJob.Kind.IMAGE).exists())
