from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone

from accounts.models import (
    AccountProfile,
    AdvertiserAccount,
    ConsentAcceptance,
    ConsentDocument,
)
from meta_ads.models import (
    MetaAdAccount,
    MetaCampaign,
    MetaCampaignDaily,
    MetaConnection,
    MetaSyncCoverage,
    MetaSyncJob,
)
from meta_ads.services.client import DailyData, MetaClientError
from meta_ads.services.crypto import encrypt_secret
from meta_ads.services.sync import lease_due_job, process_job

FERNET_KEY = "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA="


@override_settings(
    META_TOKEN_ENCRYPTION_KEY=FERNET_KEY,
    META_TOKEN_ENCRYPTION_KEY_RING=[],
    META_GRAPH_API_VERSION="v24.0",
)
class MetaSyncTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user("sync-owner")
        AccountProfile.objects.create(user=user, status=AccountProfile.Status.ACTIVE)
        advertiser = AdvertiserAccount.objects.create(owner_user=user)
        for document in ConsentDocument.objects.all():
            ConsentAcceptance.objects.create(
                user=user,
                document=document,
                source=ConsentAcceptance.Source.SIGNUP,
            )
        token, version = encrypt_secret("token")
        self.connection = MetaConnection.objects.create(
            advertiser=advertiser,
            access_token=token,
            encryption_key_version=version,
        )
        self.account = MetaAdAccount.objects.create(
            connection=self.connection,
            external_id="111",
            name="계정",
            currency="KRW",
            timezone_name="Asia/Seoul",
            account_status="1",
        )
        self.campaign = MetaCampaign.objects.create(
            ad_account=self.account,
            external_id="222",
            name="캠페인",
            last_seen_at=timezone.now(),
        )
        self.day = timezone.localdate() - timedelta(days=2)

    def job(self, suffix):
        return MetaSyncJob.objects.create(
            connection=self.connection,
            campaign=self.campaign,
            kind=MetaSyncJob.Kind.DAILY,
            since=self.day,
            until=self.day,
            dedupe_key=f"job-{suffix}",
            connection_generation=self.connection.generation,
            next_run_at=timezone.now(),
        )

    @patch("meta_ads.services.sync.MetaClient.daily_insights")
    def test_resync_replaces_100_with_80_then_valid_zero(self, daily):
        for suffix, spend in (("100", Decimal("100")), ("80", Decimal("80"))):
            self.job(suffix)
            daily.return_value = (
                [DailyData("222", self.day, spend, int(spend), int(spend))],
                None,
            )
            self.assertTrue(process_job(*lease_due_job()))
            row = MetaCampaignDaily.objects.get(campaign=self.campaign, date=self.day)
            self.assertEqual(row.spend, spend)

        self.job("zero")
        daily.return_value = ([], None)
        self.assertTrue(process_job(*lease_due_job()))
        row = MetaCampaignDaily.objects.get(campaign=self.campaign, date=self.day)
        self.assertEqual(row.spend, Decimal("0"))
        self.assertEqual(row.impressions, 0)
        self.assertEqual(row.link_clicks, 0)
        self.assertTrue(MetaSyncCoverage.objects.filter(date=self.day).exists())

    @patch("meta_ads.services.sync.MetaClient.daily_insights")
    def test_failed_page_keeps_previous_daily_and_coverage(self, daily):
        MetaCampaignDaily.objects.create(
            campaign=self.campaign,
            date=self.day,
            spend=Decimal("50"),
            impressions=50,
            link_clicks=5,
            field_availability={"inline_link_clicks": True},
            fetched_at=timezone.now(),
        )
        self.job("failure")
        daily.side_effect = MetaClientError("META_TEMPORARILY_UNAVAILABLE", retryable=True)
        self.assertFalse(process_job(*lease_due_job()))
        self.assertEqual(
            MetaCampaignDaily.objects.get(campaign=self.campaign, date=self.day).spend,
            Decimal("50"),
        )
        self.assertFalse(MetaSyncCoverage.objects.filter(date=self.day).exists())
        self.assertEqual(MetaSyncJob.objects.get(dedupe_key="job-failure").status, MetaSyncJob.Status.RETRY)
