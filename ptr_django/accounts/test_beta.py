import json
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import DatabaseError
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from accounts.beta import CONSENT_VERSION
from accounts.models import BetaSubscription
from matching import tests_home
from matching.models import BusinessAccount, CompanyDirectoryEntry


@override_settings(PUBLIC_BETA_ENABLED=True)
class PublicBetaTests(TestCase):
    company = tests_home.HomeTests.company

    def setUp(self):
        tests_home.HomeTests.setUp(self)
        cache.clear()
        self.addCleanup(cache.clear)
        self.guest = Client(HTTP_HOST="localhost:3100")
        self.entry, _ = self.company("공개 브랜드", [("PUBLIC00001", "공개 채널", self.today)])
        self.hidden, _ = self.company(
            "비공개 브랜드", [("HIDDEN00001", "비공개 채널", self.today)], False
        )
        CompanyDirectoryEntry.objects.filter(pk=self.entry.pk).update(
            contact="PRIVATE-CONTACT", internal_note="PRIVATE-NOTE"
        )

    def test_guest_can_browse_search_filter_rankings_details_and_logos(self):
        for path in [
            "/api/matching/home/?section=feed",
            "/api/matching/home/?section=analysis",
            "/api/matching/home/topics/",
            "/api/matching/home/rankings/?sort=videos",
            "/api/matching/videos/?q=공개",
            "/api/matching/advertisers/?keyword=공개&ordering=videos",
            f"/api/matching/advertisers/{self.entry.pk}/",
            "/api/matching/summary/",
        ]:
            with self.subTest(path=path):
                response = self.guest.get(path)
                self.assertEqual(response.status_code, 200, response.content)
                self.assertNotIn("비공개 브랜드", response.content.decode())
                self.assertNotIn("PRIVATE-", response.content.decode())
        feed = self.guest.get("/api/matching/home/?section=feed").json()
        self.assertEqual(feed["feed"]["items"][0]["video_id"], "PUBLIC00001")
        self.assertEqual(self.guest.get("/api/matching/advertisers/").json()["total"], 1)
        logo = self.guest.get(f"/api/matching/advertisers/{self.entry.pk}/logo/")
        self.assertEqual(logo.status_code, 200)
        self.assertEqual(
            self.guest.get(
                f"/api/matching/advertisers/{self.entry.pk}/logo/", HTTP_IF_NONE_MATCH=logo["ETag"]
            ).status_code,
            304,
        )

    def test_existing_session_sees_same_public_data_without_private_queries(self):
        business = BusinessAccount.objects.create(user=self.user, name="겸업 계정")
        CompanyDirectoryEntry.objects.filter(pk=self.entry.pk).update(linked_business=business)
        for client in (self.client, self.guest):
            with patch(
                "matching.inquiries.directory_contacts", side_effect=AssertionError("private query")
            ):
                response = client.get(f"/api/matching/advertisers/{self.entry.pk}/").json()
            self.assertEqual(response["advertiser"]["name"], self.entry.name)
            self.assertIsNone(response["advertiser"]["my_pitch"])
            self.assertIsNone(response["advertiser"]["contact_thread"])

    def test_incomplete_old_session_does_not_trigger_signup_gate(self):
        from compliance.models import LegalAcceptance

        LegalAcceptance.objects.filter(user=self.user).delete()
        self.assertEqual(self.client.get("/api/matching/home/?section=feed").status_code, 200)
        self.assertEqual(self.client.get("/api/beta/interest/").status_code, 200)

    def test_hidden_missing_and_invalid_filters_return_expected_errors(self):
        for suffix in ("", "logo/"):
            self.assertEqual(
                self.guest.get(f"/api/matching/advertisers/{self.hidden.pk}/{suffix}").status_code,
                404,
            )
        self.assertEqual(self.guest.get("/api/matching/videos/?ordering=bad").status_code, 400)
        self.assertEqual(self.guest.get("/api/matching/advertisers/?ordering=bad").status_code, 400)
        self.assertEqual(
            self.guest.get("/api/matching/videos/?q=no-such-video").json()["videos"], []
        )

    def test_private_api_and_mutations_are_blocked_for_guest_and_member(self):
        paths = [
            "auth/me/",
            "entry/me/",
            "channels/",
            "matching/workspace/",
            "matching/chat-archive/",
            "matching/chat-sessions/resolve/",
            "matching/inquiries/start/",
            "matching/offers/",
            "business/discover/",
            "business/credits/wallet/",
            "auth/kakao/start/",
            "auth/youtube/start/",
            "entry/kakao/start/",
            "entry/email/start/",
            f"matching/advertisers/{self.entry.pk}/pitch/",
        ]
        for client in (self.guest, self.client):
            for path in paths:
                for method in ("get", "post"):
                    with self.subTest(path=path, method=method, member=client is self.client):
                        response = getattr(client, method)("/api/" + path)
                        self.assertEqual(response.status_code, 403)
                        self.assertEqual(response.json()["error"], "BETA_FEATURE_UNAVAILABLE")
        self.assertEqual(self.guest.post("/api/matching/advertisers/").status_code, 403)

    def test_provider_callback_discards_code_and_state(self):
        response = self.guest.get("/api/auth/youtube/callback/?code=SECRET&state=SECRET")
        self.assertEqual(response.status_code, 302)
        self.assertNotIn("SECRET", response["Location"])
        self.assertIn("/console", response["Location"])

    def test_wrong_host_does_not_expose_catalog(self):
        response = self.guest.get("/api/matching/advertisers/", HTTP_HOST="localhost:3200")
        self.assertEqual(response.status_code, 404)

    @override_settings(
        SCENEPAIR_SITE_URL="https://scenepair.example.com",
        ALLOWED_HOSTS=["scenepair.example.com", "localhost"],
    )
    def test_scenepair_host_only_accepts_public_beta_routes(self):
        scene = Client(HTTP_HOST="scenepair.example.com")
        self.assertEqual(scene.get("/api/matching/home/?section=feed").status_code, 200)
        self.assertEqual(scene.get("/api/beta/interest/").status_code, 200)
        for method, path in (
            (scene.post, "/api/matching/advertisers/"),
            (scene.get, "/api/business/discover/"),
            (scene.get, "/api/auth/youtube/callback/"),
            (scene.post, "/api/payments/toss/webhook/"),
        ):
            with self.subTest(path=path):
                self.assertEqual(method(path).status_code, 404)
        with override_settings(PUBLIC_BETA_ENABLED=False):
            self.assertEqual(scene.get("/api/matching/home/").status_code, 404)
            self.assertEqual(scene.get("/api/health/").status_code, 200)

    @override_settings(PUBLIC_BETA_ENABLED=False)
    def test_flag_off_preserves_existing_auth_contract(self):
        self.assertEqual(self.guest.get("/api/matching/home/").status_code, 401)
        self.assertEqual(self.guest.get("/api/matching/advertisers/").status_code, 401)
        self.assertEqual(self.guest.get("/api/beta/interest/").status_code, 404)
        self.assertEqual(self.client.get("/api/matching/home/?section=feed").status_code, 200)


@override_settings(PUBLIC_BETA_ENABLED=True)
class BetaInterestTests(TestCase):
    def setUp(self):
        self.client = Client(enforce_csrf_checks=True, HTTP_HOST="localhost:3100")
        self.token = self.client.get("/api/beta/interest/").json()

    def submit(self, **patch_data):
        data = {
            "email": "beta@example.com",
            **patch_data,
        }
        return self.client.post(
            "/api/beta/interest/",
            json.dumps(data),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=self.token["csrf_token"],
        )

    def test_normalized_duplicates_are_idempotent_and_do_not_create_accounts(self):
        before = get_user_model().objects.count()
        first = self.submit(email=" Beta@Example.COM ")
        row = BetaSubscription.objects.get()
        second = self.submit()
        self.assertEqual((first.status_code, second.status_code), (200, 200))
        self.assertEqual(first.json(), second.json())
        self.assertEqual(BetaSubscription.objects.count(), 1)
        row.refresh_from_db()
        self.assertEqual(row.email, "beta@example.com")
        self.assertEqual(row.consent_version, CONSENT_VERSION)
        self.assertEqual(get_user_model().objects.count(), before)
        self.assertGreater(row.expires_at, timezone.now() + timedelta(days=364))

    def test_invalid_email_and_csrf(self):
        for value in ("invalid", "", None, [], "x" * 255):
            self.assertEqual(self.submit(email=value).status_code, 400)
        self.assertEqual(self.client.post("/api/beta/interest/", {}).status_code, 403)
        self.assertEqual(BetaSubscription.objects.count(), 0)

    def test_throttled_requests_return_retry_without_saving(self):
        for _ in range(10):
            self.assertEqual(self.submit().status_code, 200)
        response = self.submit(email="second@example.com")
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response["Retry-After"], "3600")
        self.assertEqual(BetaSubscription.objects.count(), 1)

    def test_storage_failure_is_retryable_and_does_not_claim_success(self):
        with patch(
            "accounts.models.BetaSubscription.objects.get_or_create",
            side_effect=DatabaseError("private failure"),
        ):
            response = self.submit()
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("private failure", response.content.decode())
        self.assertEqual(BetaSubscription.objects.count(), 0)
        self.assertEqual(self.submit().status_code, 200)

    def test_expired_registration_can_be_renewed_and_retention_removes_it(self):
        self.submit()
        BetaSubscription.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.submit().status_code, 200)
        row = BetaSubscription.objects.get()
        self.assertGreater(row.expires_at, timezone.now())
        from compliance.retention import purge_expired

        purge_expired(now=row.expires_at + timedelta(seconds=1))
        self.assertFalse(BetaSubscription.objects.exists())
