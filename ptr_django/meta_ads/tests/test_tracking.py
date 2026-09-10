import uuid

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import AccountProfile, AdvertiserAccount
from growth.models import Experiment, Product, Visit
from meta_ads.models import ExperimentMetaBinding, MetaAdAccount, MetaCampaign, MetaConnection


@override_settings(ADVERTISER_KAKAO_ENABLED=True)
class MetaTrackingTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user("tracking-owner")
        AccountProfile.objects.create(user=user, status=AccountProfile.Status.ACTIVE)
        advertiser = AdvertiserAccount.objects.create(owner_user=user)
        product = Product.objects.create(
            advertiser=advertiser,
            receipt_enabled=False,
            url="https://example.com",
            name="제품",
            tagline="설명",
            category="생산성",
            target_roles=["founder"],
            needs=["productivity"],
            status=Product.Status.SELECTED,
        )
        self.experiment = Experiment.objects.create(
            product=product,
            name="실험",
            status=Experiment.Status.RUNNING,
            hypothesis="가설",
            starts_at=timezone.now(),
        )
        connection = MetaConnection.objects.create(advertiser=advertiser)
        account = MetaAdAccount.objects.create(
            connection=connection,
            external_id="111",
            name="계정",
            currency="KRW",
            timezone_name="Asia/Seoul",
            account_status="1",
        )
        campaign = MetaCampaign.objects.create(
            ad_account=account,
            external_id="222",
            name="캠페인",
            last_seen_at=timezone.now(),
        )
        self.binding = ExperimentMetaBinding.objects.create(
            experiment=self.experiment,
            campaign=campaign,
        )
        self.client = APIClient()

    def test_tracking_key_and_client_event_id_are_verified_and_idempotent(self):
        event_id = uuid.uuid4()
        payload = {
            "campaign": self.experiment.slug,
            "tracking": self.binding.tracking_key,
            "client_event_id": event_id,
        }
        first = self.client.post("/api/visits/", payload, format="json")
        second = self.client.post("/api/visits/", payload, format="json")
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.data["id"], second.data["id"])
        visit = Visit.objects.get(client_event_id=event_id)
        self.assertEqual(visit.traffic_source, Visit.TrafficSource.META_LINK)
        self.assertEqual(visit.meta_binding, self.binding)

    def test_invalid_tracking_remains_legacy_without_breaking_recommendation(self):
        response = self.client.post(
            "/api/visits/",
            {
                "campaign": self.experiment.slug,
                "tracking": uuid.uuid4(),
                "client_event_id": uuid.uuid4(),
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        visit = Visit.objects.get(pk=response.data["id"])
        self.assertEqual(visit.traffic_source, Visit.TrafficSource.LEGACY_OR_OTHER)
        self.assertIsNone(visit.meta_binding)
