import uuid
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TransactionTestCase, override_settings
from django.utils import timezone

from accounts.models import AccountProfile, AdvertiserAccount
from creative_agent.models import CreativeJob, CreativeProject, CreativeRun
from creative_agent.services.pipeline import finalize
from growth.models import Product
from seed_preparation.models import SeedPreparation


@override_settings(SEED_PREPARATION_ENABLED=True)
class SeedFinalizeTransactionTests(TransactionTestCase):
    def test_finalize_updates_seed_state_in_one_transaction(self):
        user = get_user_model().objects.create_user("seed-finalize-owner")
        AccountProfile.objects.create(
            user=user,
            status=AccountProfile.Status.ACTIVE,
            display_name="Seed 완료 테스트",
            signup_completed_at=timezone.now(),
        )
        advertiser = AdvertiserAccount.objects.create(
            owner_user=user,
            seed_preparation_enabled=True,
        )
        product = Product.objects.create(
            advertiser=advertiser,
            receipt_enabled=False,
            url="https://example.com/finalize",
        )
        project = CreativeProject.objects.create(
            advertiser=advertiser,
            product=product,
            source_url=product.url,
            input_mode=CreativeProject.InputMode.URL,
            created_by=user,
        )
        preparation = SeedPreparation.objects.create(
            advertiser=advertiser,
            product=product,
            project=project,
            status=SeedPreparation.Status.GENERATING,
        )
        run = CreativeRun.objects.create(
            project=project,
            sequence=1,
            kind=CreativeRun.Kind.GENERATE_FROM_REVIEW,
            input_version=project.input_version,
            input_snapshot={},
            input_hash="a" * 64,
            status=CreativeRun.Status.RUNNING,
            stage=CreativeRun.Stage.FINALIZE,
            prompt_version="test",
            model_config={},
            budget_limit_usd=Decimal("1.5"),
            deadline_at=timezone.now() + timedelta(minutes=5),
        )
        token = uuid.uuid4()
        job = CreativeJob.objects.create(
            run=run,
            kind=CreativeJob.Kind.FINALIZE,
            status=CreativeJob.Status.RUNNING,
            dedupe_key=f"run:{run.id}:finalize",
            lease_token=token,
            lease_expires_at=timezone.now() + timedelta(minutes=5),
        )

        finalize(job, token)

        run.refresh_from_db()
        job.refresh_from_db()
        preparation.refresh_from_db()
        self.assertEqual(run.status, CreativeRun.Status.FAILED)
        self.assertEqual(job.status, CreativeJob.Status.SUCCEEDED)
        self.assertEqual(preparation.status, SeedPreparation.Status.CREATIVE_EDITING)
        self.assertTrue(preparation.events.filter(event_type="generation_finished").exists())
