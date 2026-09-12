import json
from datetime import datetime, timezone
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, SimpleTestCase, TestCase, override_settings

from accounts.models import (
    AccountProfile,
    AdvertiserAccount,
    ConsentAcceptance,
    ConsentDocument,
    IdentityDeletionLock,
    OAuthAttempt,
    SocialIdentity,
)
from accounts.services.auth import AuthFlowError, identity_hmac, validate_return_to
from accounts.services.kakao import KakaoIdentity


class ReturnPathTests(SimpleTestCase):
    def test_seed_and_billing_routes_can_resume_after_login(self):
        identifier = "a89a32ca-1bb2-47fe-a924-69f396c8de82"
        paths = [
            "/advertiser/seed", "/advertiser/seed/new",
            "/advertiser/seed/enrollments", "/advertiser/billing",
            f"/advertiser/seed/{identifier}", f"/advertiser/seed/{identifier}/checkout",
            f"/advertiser/seed/orders/{identifier}",
            *[f"/advertiser/seed/orders/{identifier}/{step}" for step in ("pay", "payment-return", "payment-fail")],
        ]
        for path in paths:
            with self.subTest(path=path):
                self.assertEqual(validate_return_to(path), path)

    def test_return_paths_reject_external_or_unrecognized_destinations(self):
        identifier = "a89a32ca-1bb2-47fe-a924-69f396c8de82"
        for path in [
            "https://example.com", "//example.com", "/advertiser/seed/new?next=//example.com",
            f"/advertiser/seed/{identifier}/pay", f"/advertiser/seed/orders/{identifier}/checkout",
            f"/advertiser/seed/{identifier}#fragment", "/advertiser/seed/------------------------------------",
        ]:
            with self.subTest(path=path), self.assertRaises(AuthFlowError):
                validate_return_to(path)


@override_settings(
    KAKAO_APP_ID="12345",
    KAKAO_REST_API_KEY="rest-key",
    KAKAO_CLIENT_SECRET="client-secret",
)
class KakaoAuthFlowTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = Client(enforce_csrf_checks=True)

    def csrf(self):
        response = self.client.get("/api/auth/csrf/")
        self.assertEqual(response.status_code, 200)
        return response.json()["csrf_token"]

    def post(self, path, data, token=None):
        return self.client.post(
            path,
            data=json.dumps(data),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token or self.csrf(),
            HTTP_ORIGIN="http://localhost:3100",
        )

    def start(self, **data):
        response = self.post("/api/auth/kakao/start/", {"intent": "login", **data})
        self.assertEqual(response.status_code, 200, response.content)
        query = parse_qs(urlsplit(response.json()["authorization_url"]).query)
        return query["state"][0]

    def callback(self, state, subject="10001"):
        with patch(
            "accounts.views.KakaoClient.identify", return_value=KakaoIdentity(subject=subject)
        ):
            return self.client.get(
                "/api/auth/kakao/callback/", {"state": state, "code": "one-time-code"}
            )

    def signup_payload(self, display_name="민수"):
        documents = self.client.get("/api/account/consent-documents/").json()["documents"]
        return {
            "display_name": display_name,
            "consents": [
                {"key": item["key"], "version": item["version"], "accepted": True}
                for item in documents
            ],
        }

    def test_oauth_start_ip_rate_limit(self):
        responses = [
            self.client.post(
                "/api/auth/kakao/start/",
                data="{}",
                content_type="application/json",
                REMOTE_ADDR="203.0.113.10",
            )
            for _ in range(21)
        ]
        self.assertTrue(all(response.status_code == 403 for response in responses[:20]))
        self.assertEqual(responses[-1].status_code, 429)
        self.assertIn("Retry-After", responses[-1])

    def test_new_identity_signup_and_existing_login(self):
        state = self.start(return_to="/advertiser/products/new")
        callback = self.callback(state)
        self.assertEqual(callback.status_code, 303)
        self.assertEqual(callback["Location"], "/signup")
        self.assertIn("no-store", callback["Cache-Control"])
        self.assertEqual(get_user_model().objects.count(), 1)
        self.assertEqual(SocialIdentity.objects.count(), 1)

        pending = self.client.get("/api/auth/me/").json()
        self.assertTrue(pending["authenticated"])
        self.assertEqual(pending["status"], AccountProfile.Status.PENDING_SIGNUP)
        response = self.post("/api/account/signup/complete/", self.signup_payload())
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["next_path"], "/advertiser/products/new")
        self.assertEqual(AdvertiserAccount.objects.count(), 1)
        self.assertEqual(ConsentAcceptance.objects.count(), 2)
        self.assertEqual(
            AccountProfile.objects.get().status, AccountProfile.Status.ACTIVE
        )

        active = self.client.get("/api/auth/me/").json()
        self.assertTrue(active["required_consents_current"])
        self.assertEqual(active["user"]["display_name"], "민수")
        self.assertFalse(active["advertiser_account"]["seed_preparation_enabled"])
        account = AdvertiserAccount.objects.get()
        account.seed_preparation_enabled = True
        account.save(update_fields=["seed_preparation_enabled"])
        with self.settings(SEED_PREPARATION_ENABLED=True):
            enabled = self.client.get("/api/auth/me/").json()
        self.assertTrue(enabled["advertiser_account"]["seed_preparation_enabled"])
        self.assertNotIn("provider_subject", str(active))
        self.assertEqual(
            active["account_state"],
            {
                "withdrawal_reason": None,
                "withdrawal_requested_at": None,
                "withdrawal_cleanup_due_at": None,
                "deleted_at": None,
            },
        )

        replay = self.client.get(
            "/api/auth/kakao/callback/", {"state": state, "code": "one-time-code"}
        )
        self.assertEqual(replay.status_code, 303)
        self.assertEqual(get_user_model().objects.count(), 1)

    def test_cancel_does_not_create_user(self):
        state = self.start()
        response = self.client.get(
            "/api/auth/kakao/callback/",
            {"state": state, "error": "access_denied", "error_description": "secret"},
        )
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response["Location"], "/login?reason=cancelled")
        self.assertEqual(get_user_model().objects.count(), 0)
        self.assertEqual(OAuthAttempt.objects.get().consumed_at is not None, True)

    def test_start_rejects_csrf_and_external_return_url(self):
        rejected = self.client.post(
            "/api/auth/kakao/start/",
            data=json.dumps({"intent": "login"}),
            content_type="application/json",
        )
        self.assertEqual(rejected.status_code, 403)
        response = self.post(
            "/api/auth/kakao/start/",
            {"intent": "login", "return_to": "https://attacker.example"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "INVALID_RETURN_TO")

    def test_seed_checkout_destination_survives_signup(self):
        destination = "/advertiser/seed/a89a32ca-1bb2-47fe-a924-69f396c8de82/checkout"
        self.callback(self.start(return_to=destination))
        response = self.post("/api/account/signup/complete/", self.signup_payload("데모 광고주"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["next_path"], destination)

    def test_signup_rejects_stale_or_missing_consents(self):
        self.callback(self.start())
        response = self.post(
            "/api/account/signup/complete/",
            {"display_name": "민수", "consents": []},
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["code"], "CONSENT_VERSION_CHANGED")
        self.assertEqual(AdvertiserAccount.objects.count(), 0)

    def test_signup_is_idempotent_and_does_not_overwrite_name(self):
        self.callback(self.start())
        first = self.post("/api/account/signup/complete/", self.signup_payload("민수"))
        second = self.post("/api/account/signup/complete/", self.signup_payload("다른 이름"))
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(AccountProfile.objects.get().display_name, "민수")
        self.assertEqual(AdvertiserAccount.objects.count(), 1)

    def test_current_documents_do_not_expose_future_version(self):
        current = ConsentDocument.objects.get(
            key=ConsentDocument.Key.SERVICE_TERMS,
            version="2026-09-11.v2",
        )
        future = ConsentDocument.objects.create(
            key=current.key,
            version="future",
            title=current.title,
            body="미래 약관",
            body_sha256="0" * 64,
            effective_at=datetime(2099, 1, 1, tzinfo=timezone.utc),
        )
        response = self.client.get("/api/account/consent-documents/")
        versions = {item["version"] for item in response.json()["documents"]}
        self.assertNotIn(future.version, versions)

    def test_identity_deletion_lock_routes_to_rejoin_wait_screen(self):
        subject = "locked-user"
        IdentityDeletionLock.objects.create(
            identity_hmac=identity_hmac(subject),
            expires_at=datetime(2099, 1, 1, tzinfo=timezone.utc),
            deletion_job="00000000-0000-0000-0000-000000000001",
        )

        response = self.callback(self.start(), subject=subject)

        self.assertEqual(response.status_code, 303)
        self.assertEqual(
            response["Location"],
            "/account/restricted?reason=deletion_in_progress",
        )
        self.assertEqual(get_user_model().objects.count(), 0)
