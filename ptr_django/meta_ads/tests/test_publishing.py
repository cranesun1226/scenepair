import tempfile
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from accounts.models import AccountProfile, AdvertiserAccount
from creative_agent.models import (
    CreativeApproval,
    CreativeAsset,
    CreativeDraft,
    CreativeProject,
    CreativeRegistration,
    CreativeRevision,
)
from creative_agent.services.assets import store_asset
from creative_agent.services.common import content_hash
from growth.models import Product
from meta_ads.models import MetaAdAccount, MetaConnection, MetaPageAsset
from meta_ads.services.publish_client import MetaPublishError
from meta_ads.services.publishing import process_next_registration


class FakePublishClient:
    def __init__(self, token):
        self.token = token

    def upload_image(self, account_id, image_bytes):
        return "image-hash"

    def create_campaign(self, account_id, *, name):
        return "101"

    def create_adset(self, account_id, *, campaign_id, config):
        return "102"

    def create_creative(self, account_id, **kwargs):
        return "103"

    def create_ad(self, account_id, **kwargs):
        return "104"

    def verify_paused(self, object_id):
        return {"id": object_id, "status": "PAUSED"}


class UnknownPublishClient(FakePublishClient):
    def upload_image(self, account_id, image_bytes):
        raise MetaPublishError("META_PUBLISH_UNKNOWN", uncertain=True)


class MetaPublishingTests(TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.storage_override = self.settings(CREATIVE_STORAGE_ROOT=self.directory.name)
        self.storage_override.enable()
        self.user = get_user_model().objects.create_user("publish-owner")
        AccountProfile.objects.create(
            user=self.user,
            status=AccountProfile.Status.ACTIVE,
            display_name="광고주",
            signup_completed_at=timezone.now(),
        )
        self.advertiser = AdvertiserAccount.objects.create(owner_user=self.user)
        self.product = Product.objects.create(
            advertiser=self.advertiser,
            receipt_enabled=False,
            url="https://example.com/product",
        )
        self.connection = MetaConnection.objects.create(
            advertiser=self.advertiser,
            granted_scopes=["ads_read", "ads_management"],
        )
        self.account = MetaAdAccount.objects.create(
            connection=self.connection,
            external_id="12345",
            name="광고 계정",
            currency="KRW",
            timezone_name="Asia/Seoul",
            account_status="1",
        )
        self.page = MetaPageAsset.objects.create(
            connection=self.connection,
            external_id="54321",
            name="브랜드 Page",
            tasks=["ADVERTISE"],
            last_validated_at=timezone.now(),
        )

    def tearDown(self):
        self.storage_override.disable()
        self.directory.cleanup()

    def registration(self):
        project = CreativeProject.objects.create(
            advertiser=self.advertiser,
            product=self.product,
            source_url=self.product.url,
            title="제품",
            input_mode="url",
            destination_config={"mode": "direct_product", "url": self.product.url},
            created_by=self.user,
        )
        asset = store_asset(
            project,
            b"same-approved-image",
            kind=CreativeAsset.Kind.FINAL_CARD,
            usage=CreativeAsset.Usage.CREATIVE_ALLOWED,
            rights_basis=CreativeAsset.RightsBasis.GENERATED,
            width=1440,
            height=1800,
        )
        draft = CreativeDraft.objects.create(project=project, slot=1, concept_type="benefit")
        payload = {
            "copy": {
                "primary_text": "제품을 확인하세요.",
                "headline": "제품 소개",
                "description": "자세한 기능을 확인하세요.",
                "cta": "LEARN_MORE",
            },
            "image_copy": {
                "headline": "제품 소개",
                "supporting": "자세히 확인하세요",
                "badge": None,
                "cta_label": "자세히 보기",
            },
            "strategy": {},
        }
        revision = CreativeRevision.objects.create(
            draft=draft,
            number=1,
            input_version=1,
            payload=payload,
            final_asset=asset,
            content_hash=content_hash(payload),
            validation={"qa": "passed"},
            status="ready",
            author_kind="ai",
        )
        draft.current_revision = revision
        draft.save(update_fields=["current_revision"])
        approval_snapshot = {
            "payload": payload,
            "asset_sha256": asset.sha256,
            "destination": project.destination_config,
        }
        approval = CreativeApproval.objects.create(
            project=project,
            revision=revision,
            snapshot=approval_snapshot,
            snapshot_hash=content_hash(approval_snapshot),
            approved_by=self.user,
        )
        config = {
            "ad_account_id": str(self.account.id),
            "page_id": self.page.external_id,
            "campaign_name": "캠페인",
            "adset_name": "광고 세트",
            "ad_name": "광고",
            "daily_budget_krw": 10000,
            "start_time": (timezone.now() + timedelta(hours=1)).isoformat(),
            "end_time": (timezone.now() + timedelta(days=7)).isoformat(),
            "country": "KR",
            "age_min": 18,
            "age_max": 65,
            "confirm_special_category_none": True,
            "objective": "OUTCOME_TRAFFIC",
            "placement": "facebook_feed",
        }
        snapshot = {
            "schema_version": 1,
            "approval_hash": approval.snapshot_hash,
            "publish_config": config,
            "destination": project.destination_config,
        }
        return CreativeRegistration.objects.create(
            project=project,
            approval=approval,
            destination_mode="direct_product",
            destination_url=self.product.url,
            channel="meta_api",
            snapshot=snapshot,
            snapshot_hash=content_hash(snapshot),
            status="queued",
            connection_generation=self.connection.generation,
            dedupe_key=f"publish:{approval.id}",
            next_run_at=timezone.now(),
        )

    @patch("meta_ads.services.publishing.connection_token", return_value="token")
    def test_publish_creates_only_paused_objects_and_direct_campaign(self, _token):
        registration = self.registration()
        self.assertTrue(process_next_registration(client_factory=FakePublishClient))
        registration.refresh_from_db()
        self.assertEqual(registration.status, CreativeRegistration.Status.REGISTERED)
        self.assertEqual(
            registration.external_objects,
            {
                "image_hash": "image-hash",
                "campaign_id": "101",
                "adset_id": "102",
                "creative_id": "103",
                "ad_id": "104",
            },
        )
        self.assertEqual(registration.campaign.landing_mode, "direct_product")
        self.assertFalse(hasattr(registration.campaign, "experiment_binding"))

    @patch("meta_ads.services.publishing.connection_token", return_value="token")
    def test_uncertain_publish_is_not_automatically_retried(self, _token):
        registration = self.registration()
        self.assertTrue(process_next_registration(client_factory=UnknownPublishClient))
        registration.refresh_from_db()
        self.assertEqual(registration.status, CreativeRegistration.Status.UNKNOWN)
        self.assertIsNone(registration.next_run_at)
