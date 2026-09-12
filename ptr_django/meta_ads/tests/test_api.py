import uuid
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import (
    AccountProfile,
    AdvertiserAccount,
    ConsentAcceptance,
    ConsentDocument,
)
from growth.models import Experiment, Product
from meta_ads.models import MetaAdAccount, MetaCampaign, MetaConnection
from meta_ads.services.client import AdAccountData, MetaClient
from meta_ads.services.crypto import encrypt_secret, subject_digest

FERNET_KEY = "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA="


@override_settings(
    META_ADS_CONFIGURED=True,
    META_APP_ID="123",
    META_APP_SECRET="secret",
    META_READ_LOGIN_CONFIG_ID="config",
    META_TOKEN_ENCRYPTION_KEY=FERNET_KEY,
    META_TOKEN_ENCRYPTION_KEY_RING=[],
    META_SUBJECT_HMAC_KEY="subject-secret",
)
class MetaAdsApiTests(TestCase):
    def setUp(self):
        self.client = APIClient(enforce_csrf_checks=True)
        self.user = get_user_model().objects.create_user("meta-api-owner")
        AccountProfile.objects.create(
            user=self.user,
            status=AccountProfile.Status.ACTIVE,
            display_name="광고주",
            signup_completed_at=timezone.now(),
        )
        self.advertiser = AdvertiserAccount.objects.create(owner_user=self.user)
        for document in ConsentDocument.objects.all():
            ConsentAcceptance.objects.create(
                user=self.user,
                document=document,
                source=ConsentAcceptance.Source.SIGNUP,
            )
        self.token = self.login()

    def login(self):
        self.client.force_login(self.user)
        session = self.client.session
        session["auth_version"] = self.user.account_profile.auth_version
        session["authenticated_at"] = timezone.now().isoformat()
        session["last_seen_at"] = timezone.now().isoformat()
        session.save()
        return self.client.get("/api/auth/csrf/").data["csrf_token"]

    def headers(self, key=None):
        return {
            "HTTP_X_CSRFTOKEN": self.token,
            "HTTP_ORIGIN": "http://localhost:3100",
            **({"HTTP_IDEMPOTENCY_KEY": str(key)} if key else {}),
        }

    def connection(self):
        encrypted, version = encrypt_secret("provider-token")
        return MetaConnection.objects.create(
            advertiser=self.advertiser,
            access_token=encrypted,
            encryption_key_version=version,
            subject_hmac="a" * 64,
            granted_scopes=["ads_read"],
        )

    def test_authorization_url_uses_read_login_config(self):
        query = parse_qs(urlsplit(MetaClient().authorization_url("state")).query)

        self.assertEqual(query["config_id"], ["config"])

    @override_settings(META_PUBLISH_LOGIN_CONFIG_ID="publish-config")
    def test_authorization_url_uses_publish_login_config(self):
        query = parse_qs(
            urlsplit(MetaClient().authorization_url("state", "upgrade_publish")).query
        )

        self.assertEqual(query["config_id"], ["publish-config"])

    @override_settings(META_ADS_CONFIGURED=False)
    def test_connect_rejects_incomplete_meta_configuration(self):
        response = self.client.post(
            "/api/advertiser/integrations/meta/connect/",
            {"intent": "connect"},
            format="json",
            **self.headers(),
        )

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.data["error"]["code"], "META_NOT_CONFIGURED")

    @override_settings(META_PUBLISH_CONFIGURED=True)
    def test_public_config_reports_meta_configuration(self):
        response = self.client.get("/api/config/")

        self.assertEqual(response.status_code, 200)
        self.assertIs(response.data["meta_ads_configured"], True)
        self.assertIs(response.data["meta_publish_configured"], True)
        self.assertIs(response.data["seed_preparation_enabled"], False)
        self.assertEqual(
            set(response.data),
            {
                "meta_ads_configured",
                "ai_creative_enabled",
                "ai_creative_available",
                "meta_publish_configured",
                "seed_preparation_enabled",
            },
        )

    def test_integration_status_requires_advertiser_session(self):
        self.client.logout()
        response = self.client.get("/api/advertiser/integrations/meta/")
        self.assertEqual(response.status_code, 401)
        self.login()
        response = self.client.get("/api/advertiser/integrations/meta/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], "not_connected")
        self.assertIs(response.data["configured"], True)

    @patch("meta_ads.services.oauth.MetaClient.validate_token")
    @patch("meta_ads.services.oauth.MetaClient.exchange_code", return_value="token")
    def test_callback_rejects_identity_used_by_another_advertiser(
        self, exchange_code, validate_token
    ):
        other_user = get_user_model().objects.create_user("other-meta-owner")
        other_advertiser = AdvertiserAccount.objects.create(owner_user=other_user)
        MetaConnection.objects.create(
            advertiser=other_advertiser,
            subject_hmac=subject_digest("same-meta-user"),
        )
        validate_token.return_value = {
            "subject": "same-meta-user",
            "scopes": ["ads_read"],
            "expires_at": None,
            "data_access_expires_at": None,
        }
        response = self.client.post(
            "/api/advertiser/integrations/meta/connect/",
            {"intent": "connect"},
            format="json",
            **self.headers(),
        )
        state = parse_qs(urlsplit(response.data["authorization_url"]).query)["state"][0]

        callback = self.client.get(
            "/api/integrations/meta/callback/",
            {"state": state, "code": "one-time-code"},
        )

        self.assertEqual(callback.status_code, 303)
        self.assertIn("code=META_IDENTITY_MISMATCH", callback["Location"])
        self.assertFalse(MetaConnection.objects.filter(advertiser=self.advertiser).exists())
        exchange_code.assert_called_once_with("one-time-code")

    @patch("meta_ads.services.connections.MetaClient.get_ad_account")
    def test_account_selection_is_scoped_and_idempotent(self, get_account):
        self.connection()
        get_account.return_value = AdAccountData(
            external_id="123456789",
            name="포투런 광고 계정",
            currency="KRW",
            timezone_name="Asia/Seoul",
            account_status="1",
        )
        key = uuid.uuid4()
        first = self.client.post(
            "/api/advertiser/integrations/meta/ad-account/",
            {"external_id": "123456789"},
            format="json",
            **self.headers(key),
        )
        second = self.client.post(
            "/api/advertiser/integrations/meta/ad-account/",
            {"external_id": "123456789"},
            format="json",
            **self.headers(key),
        )
        self.assertEqual(first.status_code, 201, first.data)
        self.assertEqual(second.status_code, 200, second.data)
        self.assertEqual(first.data["id"], second.data["id"])

    @patch("meta_ads.services.connections.MetaClient.get_ad_account")
    def test_unsupported_account_is_rejected(self, get_account):
        self.connection()
        get_account.return_value = AdAccountData(
            external_id="123456789",
            name="달러 광고 계정",
            currency="USD",
            timezone_name="America/Los_Angeles",
            account_status="1",
        )
        response = self.client.post(
            "/api/advertiser/integrations/meta/ad-account/",
            {"external_id": "123456789"},
            format="json",
            **self.headers(uuid.uuid4()),
        )
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.data["error"]["code"], "UNSUPPORTED_AD_ACCOUNT")

    def test_binding_does_not_change_experiment_status(self):
        connection = self.connection()
        account = MetaAdAccount.objects.create(
            connection=connection,
            external_id="123456789",
            name="계정",
            currency="KRW",
            timezone_name="Asia/Seoul",
            account_status="1",
        )
        campaign = MetaCampaign.objects.create(
            ad_account=account,
            external_id="987654321",
            name="신규 고객 탐색",
            last_seen_at=timezone.now(),
        )
        product = Product.objects.create(
            advertiser=self.advertiser,
            receipt_enabled=False,
            url="https://example.com",
            name="제품",
            tagline="설명",
            category="생산성",
            target_roles=["founder"],
            needs=["productivity"],
            status=Product.Status.SELECTED,
        )
        experiment = Experiment.objects.create(
            product=product,
            name="실험",
            status=Experiment.Status.DRAFT,
            hypothesis="가설",
        )
        response = self.client.post(
            f"/api/advertiser/experiments/{experiment.id}/meta-binding/",
            {"campaign_id": str(campaign.id), "confirm_exclusive": True},
            format="json",
            **self.headers(uuid.uuid4()),
        )
        self.assertEqual(response.status_code, 201, response.data)
        experiment.refresh_from_db()
        self.assertEqual(experiment.status, Experiment.Status.DRAFT)
        self.assertIn("tracking=", response.data["tracking_url"])
