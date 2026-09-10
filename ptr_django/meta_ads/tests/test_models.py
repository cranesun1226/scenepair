from datetime import date

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from accounts.models import AdvertiserAccount
from growth.models import Experiment, Product, Visit
from meta_ads.models import (
    ExperimentMetaBinding,
    ExperimentVisitDaily,
    MetaAdAccount,
    MetaCampaign,
    MetaConnection,
)


class MetaAdsModelTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user("meta-owner")
        self.advertiser = AdvertiserAccount.objects.create(owner_user=user)
        self.product = Product.objects.create(
            advertiser=self.advertiser,
            receipt_enabled=False,
            url="https://example.com",
            name="테스트 제품",
            tagline="핵심 가치",
            category="생산성",
            target_roles=["founder"],
            needs=["productivity"],
            status=Product.Status.SELECTED,
        )
        self.experiment = Experiment.objects.create(
            product=self.product,
            name="신규 고객 탐색",
            hypothesis="가설",
        )
        self.connection = MetaConnection.objects.create(
            advertiser=self.advertiser,
            subject_hmac="a" * 64,
        )
        self.ad_account = MetaAdAccount.objects.create(
            connection=self.connection,
            external_id="123456789",
            name="테스트 광고 계정",
            currency="KRW",
            timezone_name="Asia/Seoul",
            account_status="1",
        )
        self.campaign = MetaCampaign.objects.create(
            ad_account=self.ad_account,
            external_id="987654321",
            name="테스트 캠페인",
            last_seen_at=timezone.now(),
        )

    def test_binding_rejects_another_advertisers_experiment(self):
        other_user = get_user_model().objects.create_user("other-meta-owner")
        other_advertiser = AdvertiserAccount.objects.create(owner_user=other_user)
        other_product = Product.objects.create(
            advertiser=other_advertiser,
            receipt_enabled=False,
            url="https://other.example",
        )
        other_experiment = Experiment.objects.create(
            product=other_product,
            name="다른 실험",
            hypothesis="가설",
        )
        binding = ExperimentMetaBinding(experiment=other_experiment, campaign=self.campaign)

        with self.assertRaises(ValidationError):
            binding.full_clean()

    def test_visit_requires_matching_binding_for_meta_source(self):
        binding = ExperimentMetaBinding.objects.create(
            experiment=self.experiment,
            campaign=self.campaign,
        )
        missing = Visit(
            experiment=self.experiment,
            traffic_source=Visit.TrafficSource.META_LINK,
        )
        with self.assertRaises(ValidationError):
            missing.full_clean()

        valid = Visit(
            experiment=self.experiment,
            traffic_source=Visit.TrafficSource.META_LINK,
            meta_binding=binding,
        )
        valid.full_clean()

    def test_daily_funnel_database_constraint_preserves_order(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            ExperimentVisitDaily.objects.create(
                experiment=self.experiment,
                date=date(2026, 9, 9),
                traffic_source=ExperimentVisitDaily.TrafficSource.META_LINK,
                visits=10,
                questionnaires=11,
                matches=5,
                outbound_visits=2,
                computed_at=timezone.now(),
            )
