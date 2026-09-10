import hashlib
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from accounts.models import AdvertiserAccount
from creative_agent.models import (
    CreativeAsset,
    CreativeDraft,
    CreativeProject,
    CreativeRevision,
    CreativeRun,
)
from growth.models import Product


class CreativeModelTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("creative-owner")
        self.advertiser = AdvertiserAccount.objects.create(owner_user=self.user)
        self.project = CreativeProject.objects.create(
            advertiser=self.advertiser,
            input_mode=CreativeProject.InputMode.MANUAL,
            manual_input={"product_name": "테스트 제품", "description": "제품 설명"},
            created_by=self.user,
        )

    def make_run(self, *, sequence=1, status=CreativeRun.Status.QUEUED):
        snapshot = {"manual_input": self.project.manual_input}
        return CreativeRun.objects.create(
            project=self.project,
            sequence=sequence,
            kind=CreativeRun.Kind.INITIAL,
            input_version=1,
            input_snapshot=snapshot,
            input_hash=hashlib.sha256(str(snapshot).encode()).hexdigest(),
            status=status,
            prompt_version="creative-v1",
            model_config={"text_model": "test"},
            budget_limit_usd=Decimal("1.5000"),
            deadline_at=timezone.now() + timedelta(minutes=10),
        )

    def test_manual_project_does_not_require_product(self):
        self.project.full_clean()
        self.assertIsNone(self.project.product_id)

    def test_project_rejects_product_from_another_advertiser(self):
        other_user = get_user_model().objects.create_user("creative-other")
        other_advertiser = AdvertiserAccount.objects.create(owner_user=other_user)
        product = Product.objects.create(
            advertiser=other_advertiser,
            receipt_enabled=False,
            url="https://other.example/product",
        )
        self.project.product = product
        with self.assertRaises(ValidationError):
            self.project.full_clean()

    def test_project_allows_only_one_active_generation_run(self):
        self.make_run()
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make_run(sequence=2, status=CreativeRun.Status.RUNNING)

    def test_ready_revision_requires_ready_final_asset(self):
        run = self.make_run(status=CreativeRun.Status.READY)
        draft = CreativeDraft.objects.create(project=self.project, slot=1, concept_type="benefit")
        revision = CreativeRevision(
            draft=draft,
            run=run,
            number=1,
            input_version=1,
            payload={},
            content_hash="a" * 64,
            status=CreativeRevision.Status.READY,
            author_kind=CreativeRevision.AuthorKind.AI,
        )
        with self.assertRaises(ValidationError):
            revision.full_clean()

        asset = CreativeAsset.objects.create(
            project=self.project,
            run=run,
            kind=CreativeAsset.Kind.FINAL_CARD,
            storage_key=f"{self.project.id}/card.png",
            sha256="b" * 64,
            mime_type="image/png",
            byte_size=100,
            width=1440,
            height=1800,
            usage=CreativeAsset.Usage.CREATIVE_ALLOWED,
            rights_basis=CreativeAsset.RightsBasis.GENERATED,
            status=CreativeAsset.Status.READY,
        )
        revision.final_asset = asset
        revision.full_clean()
