import hashlib
import io
import tempfile
from decimal import Decimal

from django.test import TestCase, override_settings
from django.utils import timezone
from PIL import Image

from creative_agent.models import (
    CreativeAsset,
    CreativeDraft,
    CreativeProject,
    CreativeRevision,
    CreativeRun,
)
from creative_agent.services.common import content_hash
from creative_agent.services.storage import save_bytes
from growth.models import Product
from seed_preparation.legacy import migrate_seed_workflow
from seed_preparation.models import SeedLegacyLink, SeedPreparation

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
