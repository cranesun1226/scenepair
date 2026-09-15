"""외부 통신 없이 카카오 계정·연락처 인증·초기화 경계를 검증한다."""

import json
from datetime import timedelta
from io import StringIO
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

import requests
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from creators.models import Channel, CreatorProfile, OAuthGrant, PendingConnection
from creators.tests import TEST_KEY
from matching.models import BusinessAccount, ContactPreference

from . import kakao
from .models import ContactEmailChallenge, KakaoAttempt, KakaoIdentity

IDENTITY = {
    "subject_hash": "synthetic-subject-hash",
    "name": "검증 사용자",
    "email": "",
    "phone": "",
    "signup_terms": [
        {"tag": "test_terms", "required": True, "agreed": True, "agreed_by": "KAUTH", "agreed_at": "2026-01-01T00:00:00Z"},
        {"tag": "test_privacy", "required": True, "agreed": True, "agreed_by": "KAUTH", "agreed_at": "2026-01-01T00:00:00Z"},
    ],
}
TERMS_RESPONSE = {"id": 456, "service_terms": IDENTITY["signup_terms"]}


@override_settings(
    KAKAO_APP_ID="123",
    KAKAO_REST_API_KEY="synthetic-rest",
    KAKAO_CLIENT_SECRET="synthetic-secret",
    KAKAO_ADMIN_KEY="synthetic-admin",
    KAKAO_IDENTITY_HMAC_KEY="test-hmac-key-with-at-least-32-characters",
    KAKAO_SIGNUP_TERMS_TAGS=["test_terms", "test_privacy"],
    YOUTUBE_TOKEN_ENCRYPTION_KEY=TEST_KEY,
)
class AccountTests(TestCase):
    def begin(self, client, business=False):
        path = "/api/business" if business else "/api"
        response = client.post(path + "/auth/kakao/start/")
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.url.startswith("https://kauth.kakao.com/oauth/authorize?"))
        params = parse_qs(urlsplit(response.url).query)
        self.assertNotIn("scope", params)
        self.assertEqual(
            params["redirect_uri"], [kakao.callback_uri("business" if business else "creator")]
        )
        return params["state"][0]

    def finish(self, client, state, business=False, identity=None):
        with patch("accounts.views.kakao.exchange_code", return_value=identity or IDENTITY):
            return client.get(
                ("/api/business" if business else "/api") + "/auth/kakao/callback/",
                {"state": state, "code": "synthetic-code"},
            )

    def post(self, client, path, data):
        return client.post(
            "/api/account/contact/" + path, json.dumps(data), content_type="application/json"
        )

    def member(self):
        browser = Client(HTTP_HOST="localhost:3100")
        self.finish(browser, self.begin(browser))
        return browser, get_user_model().objects.get()

    def test_signup_does_not_need_google_or_contact_or_youtube(self):
        with override_settings(
            GOOGLE_CLIENT_ID="", GOOGLE_CLIENT_SECRET="", YOUTUBE_TOKEN_ENCRYPTION_KEY=""
        ):
            browser, user = self.member()
        self.assertTrue(user.username.startswith("kakao_"))
        self.assertFalse(user.has_usable_password())
        self.assertTrue(CreatorProfile.objects.filter(user=user).exists())
        self.assertIsNone(CreatorProfile.objects.get(user=user).consented_at)
        self.assertEqual(Channel.objects.count(), 0)
        self.assertEqual(OAuthGrant.objects.count(), 0)
        self.assertEqual(PendingConnection.objects.count(), 0)
        self.assertEqual(browser.session["_auth_user_id"], str(user.pk))
        self.assertFalse(ContactPreference.objects.get(user=user).email_enabled)

    def test_signup_records_only_verified_kakao_service_terms(self):
        browser, user = self.member()
        terms = KakaoIdentity.objects.get(user=user).signup_terms
        self.assertEqual({term["tag"] for term in terms}, {"test_terms", "test_privacy"})
        self.assertTrue(all(term["agreed_by"] == "KAUTH" for term in terms))
        self.assertNotIn("access_token", json.dumps(terms))
        self.assertNotIn("signup_terms", browser.get("/api/auth/me/").json())

    def test_signup_rejects_missing_unverified_or_malformed_terms(self):
        original = IDENTITY["signup_terms"]
        invalid = [None, [], original[:1], original + [original[0]]]
        for key, value in [
            ("agreed", False), ("agreed", 1), ("required", False),
            ("agreed_by", "APP"), ("agreed_at", "invalid"),
            ("agreed_at", "2026-99-01T00:00:00Z"), ("agreed_at", "2026-01-01T00:00:00"),
            ("agreed_at", "2099-01-01T00:00:00Z"),
        ]:
            invalid.append([{**original[0], key: value}, original[1]])
        for terms in invalid:
            with self.subTest(terms=terms):
                browser = Client(HTTP_HOST="localhost:3100")
                response = self.finish(browser, self.begin(browser), identity={**IDENTITY, "signup_terms": terms})
                self.assertIn("KAKAO_TERMS_REQUIRED", response.url)
                self.assertEqual(get_user_model().objects.count(), 0)
                self.assertEqual(KakaoIdentity.objects.count(), 0)
                self.assertNotIn("_auth_user_id", browser.session)

    def test_optional_signup_terms_do_not_block_signup_or_existing_login(self):
        browser, user = self.member()
        browser.post("/api/auth/logout/")
        with override_settings(KAKAO_SIGNUP_TERMS_TAGS=[]):
            response = self.finish(browser, self.begin(browser), identity={**IDENTITY, "signup_terms": []})
            self.assertEqual(response.url, "http://localhost:3100/")
            self.assertEqual(browser.session["_auth_user_id"], str(user.pk))
            other = Client(HTTP_HOST="localhost:3100")
            response = self.finish(other, self.begin(other), identity={**IDENTITY, "subject_hash": "new-subject"})
            self.assertEqual(response.url, "http://localhost:3100/")
            self.assertEqual(get_user_model().objects.count(), 2)
            self.assertEqual(KakaoIdentity.objects.get(subject_hash="new-subject").signup_terms, [])

    def test_provider_terms_are_bound_to_kakao_user_and_fail_closed(self):
        for terms in [{**TERMS_RESPONSE, "id": 999}, {"id": 456, "service_terms": []}]:
            with patch("accounts.kakao.provider_request", side_effect=[{"access_token": "synthetic"}, {"id": 456}, terms]):
                with self.assertRaises(kakao.ProviderError):
                    kakao.exchange_code("synthetic", "creator")
        with patch("accounts.kakao.provider_request", side_effect=[{"access_token": "synthetic"}, {"id": 456}, kakao.ProviderError()]):
            with self.assertRaises(kakao.ProviderError):
                kakao.exchange_code("synthetic", "creator")

    def test_existing_provider_login_does_not_query_signup_terms(self):
        _, user = self.member()
        KakaoIdentity.objects.filter(user=user).update(subject_hash=kakao.subject_hash(456))
        with override_settings(KAKAO_SIGNUP_TERMS_TAGS=[]), patch("accounts.kakao.provider_request", side_effect=[{"access_token": "synthetic"}, {"id": 456}]) as provider:
            result = kakao.exchange_code("synthetic", "creator")
        self.assertEqual(result["signup_terms"], [])
        self.assertEqual(provider.call_count, 2)

    def test_new_provider_signup_without_terms_configuration_skips_terms_api(self):
        with override_settings(KAKAO_SIGNUP_TERMS_TAGS=[]), patch("accounts.kakao.provider_request", side_effect=[{"access_token": "synthetic"}, {"id": 456}]) as provider:
            result = kakao.exchange_code("synthetic", "creator")
        self.assertEqual(result["signup_terms"], [])
        self.assertEqual(provider.call_count, 2)

    def test_same_kakao_uses_one_account_on_both_surfaces(self):
        creator, user = self.member()
        business = Client(HTTP_HOST="localhost:3200")
        response = self.finish(business, self.begin(business, True), True)
        self.assertIn("porturun_business_session", response.cookies)
        self.assertNotIn("porturun_influencer_session", response.cookies)
        self.assertEqual(get_user_model().objects.count(), 1)
        self.assertEqual(BusinessAccount.objects.get().user, user)
        self.assertEqual(business.session.get("_auth_user_id"), None)
        self.assertIsNotNone(business.get("/api/business/auth/me/").json()["user"])
        self.finish(creator, self.begin(creator))
        self.assertEqual(KakaoIdentity.objects.count(), 1)

    def test_same_email_never_merges_different_kakao_identities(self):
        browser = Client(HTTP_HOST="localhost:3100")
        identity = {**IDENTITY, "email": "synthetic@example.com"}
        self.finish(browser, self.begin(browser), identity=identity)
        browser.post("/api/auth/logout/")
        self.finish(
            browser, self.begin(browser), identity={**identity, "subject_hash": "second-subject"}
        )
        self.assertEqual(get_user_model().objects.count(), 2)

    def test_state_other_browser_wrong_surface_expiry_and_replay(self):
        browser = Client(HTTP_HOST="localhost:3100")
        state = self.begin(browser)
        with patch("accounts.views.kakao.exchange_code") as exchange:
            for client, path in [
                (Client(HTTP_HOST="localhost:3100"), "/api/auth/kakao/callback/"),
                (Client(HTTP_HOST="localhost:3200"), "/api/business/auth/kakao/callback/"),
            ]:
                self.assertIn(
                    "INVALID_OAUTH_STATE", client.get(path, {"state": state, "code": "x"}).url
                )
            exchange.assert_not_called()
        self.finish(browser, state)
        self.assertIn("INVALID_OAUTH_STATE", self.finish(browser, state).url)
        state = self.begin(browser)
        KakaoAttempt.objects.filter(consumed=False).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )
        self.assertIn("INVALID_OAUTH_STATE", self.finish(browser, state).url)

    def test_cancel_and_missing_code_do_not_create_user(self):
        browser = Client(HTTP_HOST="localhost:3100")
        state = self.begin(browser)
        self.assertIn(
            "KAKAO_CANCELLED",
            browser.get(
                "/api/auth/kakao/callback/", {"state": state, "error": "access_denied"}
            ).url,
        )
        state = self.begin(browser)
        self.assertIn(
            "INVALID_OAUTH_RESPONSE", browser.get("/api/auth/kakao/callback/", {"state": state}).url
        )
        self.assertEqual(get_user_model().objects.count(), 0)

    def test_disabled_or_unlinked_member_cannot_return(self):
        browser, user = self.member()
        browser.post("/api/auth/logout/")
        user.is_active = False
        user.save()
        self.assertIn("LOGIN_DISABLED", self.finish(browser, self.begin(browser)).url)
        self.assertNotIn("_auth_user_id", browser.session)

    def test_logged_in_account_cannot_switch_identity_through_callback(self):
        browser, user = self.member()
        self.assertIn(
            "KAKAO_ACCOUNT_MISMATCH",
            self.finish(
                browser, self.begin(browser), identity={**IDENTITY, "subject_hash": "other"}
            ).url,
        )
        self.assertEqual(get_user_model().objects.count(), 1)
        self.assertEqual(browser.session["_auth_user_id"], str(user.pk))

    def test_csrf_surface_and_configuration_required_without_prelogin_consent(self):
        client = Client(enforce_csrf_checks=True, HTTP_HOST="localhost:3100")
        self.assertEqual(client.post("/api/auth/kakao/start/", {"consent": "yes"}).status_code, 403)
        csrf = client.get("/api/auth/me/").json()["csrf_token"]
        response = client.post("/api/auth/kakao/start/", {"csrfmiddlewaretoken": csrf})
        self.assertTrue(response.url.startswith("https://kauth.kakao.com/oauth/authorize?"))
        self.assertEqual(parse_qs(urlsplit(response.url).query)["service_terms"], ["test_terms,test_privacy"])
        with override_settings(KAKAO_REST_API_KEY=""):
            self.assertFalse(client.get("/api/auth/me/").json()["kakao_configured"])
            response = client.post(
                "/api/auth/kakao/start/", {"consent": "yes", "csrfmiddlewaretoken": csrf}
            )
            self.assertIn("KAKAO_NOT_CONFIGURED", response.url)
        self.assertEqual(
            Client(HTTP_HOST="localhost:3000").post("/api/auth/kakao/start/").status_code, 404
        )

    def test_verified_provider_contacts_are_optional_and_notifications_start_off(self):
        browser = Client(HTTP_HOST="localhost:3100")
        identity = {**IDENTITY, "email": "synthetic@example.com", "phone": "+821012345678"}
        self.finish(browser, self.begin(browser), identity=identity)
        contact = browser.get("/api/account/contact/").json()
        self.assertTrue(contact["email_verified"])
        self.assertFalse(contact["email_enabled"])
        self.assertEqual(contact["phone_source"], "kakao")
        self.assertNotIn("subject_hash", contact)

    def test_contact_change_needs_consent_and_invalidates_email_verification(self):
        browser, user = self.member()
        self.assertEqual(
            self.post(browser, "save/", {"email": "synthetic@example.com"}).status_code, 400
        )
        self.assertEqual(
            self.post(
                browser,
                "save/",
                {"email": "synthetic@example.com", "phone": "010-1234-5678", "consent": True},
            ).status_code,
            200,
        )
        preference = ContactPreference.objects.get(user=user)
        self.assertEqual(preference.phone, "+821012345678")
        self.assertEqual(preference.phone_source, "manual")
        self.assertFalse(preference.email_verified)
        self.assertEqual(
            self.post(
                browser,
                "save/",
                {"email": preference.email, "phone": preference.phone, "email_enabled": True},
            ).status_code,
            400,
        )
        preference.email_verified = True
        preference.save()
        self.assertEqual(
            self.post(
                browser,
                "save/",
                {"email": preference.email, "phone": preference.phone, "email_enabled": True},
            ).status_code,
            200,
        )
        self.assertEqual(
            self.post(
                browser,
                "save/",
                {"email": "other@example.com", "phone": preference.phone, "consent": True},
            ).status_code,
            200,
        )
        preference.refresh_from_db()
        self.assertFalse(preference.email_verified)
        self.assertFalse(preference.email_enabled)
        self.assertEqual(
            self.post(browser, "save/", {"email": "bad", "consent": True}).status_code, 400
        )
        self.assertEqual(
            self.post(browser, "save/", {"phone": "010<script>", "consent": True}).status_code, 400
        )

    @override_settings(MATCHING_EMAIL_ENABLED=True, EMAIL_HOST="synthetic-smtp")
    @patch("accounts.views.send_mail", return_value=1)
    def test_contact_email_owner_expiry_replay_and_fragment(self, send):
        browser, user = self.member()
        self.post(browser, "save/", {"email": "synthetic@example.com", "consent": True})
        with patch("accounts.views.secrets.token_urlsafe", return_value="synthetic-proof"):
            self.assertEqual(self.post(browser, "email/", {}).status_code, 200)
        self.assertIn("#synthetic-proof", send.call_args.args[1])
        self.assertNotIn("synthetic-proof", ContactEmailChallenge.objects.get().token_hash)
        self.assertEqual(self.post(browser, "email/", {}).status_code, 400)
        other = Client(HTTP_HOST="localhost:3100")
        other_user = get_user_model().objects.create_user(username="synthetic-other")
        ContactPreference.objects.create(user=other_user, email="synthetic@example.com")
        other.force_login(other_user)
        self.assertEqual(
            self.post(other, "email/confirm/", {"token": "synthetic-proof"}).status_code, 400
        )
        self.assertEqual(self.post(browser, "email/confirm/", {"token": "wrong"}).status_code, 400)
        self.assertEqual(
            self.post(browser, "email/confirm/", {"token": "synthetic-proof"}).status_code, 200
        )
        self.assertTrue(ContactPreference.objects.get(user=user).email_verified)
        self.assertEqual(
            self.post(browser, "email/confirm/", {"token": "synthetic-proof"}).status_code, 400
        )
        with patch("accounts.views.secrets.token_urlsafe", return_value="expired-proof"):
            self.post(browser, "email/", {})
        ContactEmailChallenge.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(
            self.post(browser, "email/confirm/", {"token": "expired-proof"}).status_code, 400
        )

    @override_settings(MATCHING_EMAIL_ENABLED=True, EMAIL_HOST="synthetic-smtp")
    @patch("accounts.views.send_mail", side_effect=RuntimeError("synthetic-private"))
    def test_mail_failure_does_not_leave_challenge_or_expose_error(self, send):
        browser, _ = self.member()
        self.post(browser, "save/", {"email": "synthetic@example.com", "consent": True})
        response = self.post(browser, "email/", {})
        self.assertEqual(response.status_code, 400)
        self.assertNotIn("synthetic-private", response.content.decode())
        self.assertFalse(ContactEmailChallenge.objects.exists())

    def test_unlink_requires_admin_app_and_valid_subject_and_is_idempotent(self):
        browser, user = self.member()
        identity = KakaoIdentity.objects.get(user=user)
        identity.subject_hash = kakao.subject_hash(456)
        identity.save()
        grant = OAuthGrant.objects.create(
            user=user,
            subject="synthetic",
            scopes=[],
            access_encrypted="synthetic-encrypted",
            expires_at=timezone.now(),
        )
        Channel.objects.create(
            user=user, grant=grant, youtube_id="synthetic", next_sync_at=timezone.now()
        )
        ContactPreference.objects.filter(user=user).update(
            email="synthetic@example.com", phone="+821012345678", email_enabled=True
        )
        webhook = Client(enforce_csrf_checks=True, HTTP_HOST="localhost:3000")
        self.assertEqual(
            webhook.post(
                "/api/webhooks/kakao/unlink/", {"app_id": "123", "user_id": "456"}
            ).status_code,
            401,
        )
        for params in [
            {"app_id": "999", "user_id": "456"},
            {"app_id": "123", "user_id": "invalid"},
        ]:
            self.assertEqual(
                webhook.post(
                    "/api/webhooks/kakao/unlink/",
                    params,
                    HTTP_AUTHORIZATION="KakaoAK synthetic-admin",
                ).status_code,
                400,
            )
        for _ in range(2):
            self.assertEqual(
                webhook.post(
                    "/api/webhooks/kakao/unlink/",
                    {"app_id": "123", "user_id": "456"},
                    HTTP_AUTHORIZATION="KakaoAK synthetic-admin",
                ).status_code,
                200,
            )
        user.refresh_from_db()
        identity.refresh_from_db()
        grant.refresh_from_db()
        self.assertTrue(user.is_active)
        self.assertFalse(identity.linked)
        self.assertFalse(grant.active)
        self.assertTrue(grant.revoke_pending)
        self.assertFalse(Channel.objects.exists())
        self.assertEqual(ContactPreference.objects.get(user=user).email, "")
        self.assertIsNone(browser.get("/api/auth/me/").json()["user"])

    def test_provider_validates_id_and_verified_contacts(self):
        with patch(
            "accounts.kakao.provider_request",
            side_effect=[
                {"access_token": "synthetic"},
                {
                    "id": 456,
                    "kakao_account": {
                        "profile": {"nickname": "검증"},
                        "email": "synthetic@example.com",
                        "is_email_valid": True,
                        "is_email_verified": True,
                        "phone_number": "+82 10-1234-5678",
                    },
                },
                TERMS_RESPONSE,
            ],
        ):
            result = kakao.exchange_code("synthetic", "creator")
        self.assertEqual(result["email"], "synthetic@example.com")
        self.assertEqual(result["phone"], "+821012345678")
        self.assertEqual(result["subject_hash"], kakao.subject_hash(456))
        with patch(
            "accounts.kakao.provider_request",
            side_effect=[
                {"access_token": "synthetic"},
                {
                    "id": 456,
                    "kakao_account": {"email": "synthetic@example.com", "is_email_verified": False},
                },
                TERMS_RESPONSE,
            ],
        ):
            self.assertEqual(kakao.exchange_code("x", "creator")["email"], "")
        for subject in [None, True, "456", -1]:
            with patch(
                "accounts.kakao.provider_request",
                side_effect=[{"access_token": "synthetic"}, {"id": subject}],
            ):
                with self.assertRaises(kakao.ProviderError):
                    kakao.exchange_code("x", "creator")

    def test_unlink_get_requires_new_login_and_does_not_restore_suspended_user(self):
        browser, user = self.member()
        identity = KakaoIdentity.objects.get(user=user)
        identity.subject_hash = kakao.subject_hash(456)
        identity.save()
        old_state = self.begin(browser)
        response = Client(HTTP_HOST="localhost:3000").get(
            "/api/auth/kakao/unlink/",
            {"app_id": "123", "user_id": "456"},
            HTTP_AUTHORIZATION="KakaoAK synthetic-admin",
        )
        self.assertEqual(response.status_code, 200)
        provider_identity = {**IDENTITY, "subject_hash": kakao.subject_hash(456)}
        self.assertIn(
            "INVALID_OAUTH_STATE", self.finish(browser, old_state, identity=provider_identity).url
        )
        response = self.finish(browser, self.begin(browser), identity=provider_identity)
        self.assertEqual(response.url, "http://localhost:3100/")
        identity.refresh_from_db()
        self.assertTrue(identity.linked)
        self.assertEqual(get_user_model().objects.count(), 1)
        browser.post("/api/auth/logout/")
        user.is_active = False
        user.save()
        self.assertIn(
            "LOGIN_DISABLED",
            self.finish(browser, self.begin(browser), identity=provider_identity).url,
        )

    def test_unexpected_webhook_error_does_not_render_admin_header(self):
        with patch(
            "accounts.views.kakao.subject_hash", side_effect=RuntimeError("synthetic-private")
        ):
            response = Client(HTTP_HOST="localhost:3000").post(
                "/api/webhooks/kakao/unlink/",
                {"app_id": "123", "user_id": "456"},
                HTTP_AUTHORIZATION="KakaoAK synthetic-admin",
            )
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("synthetic-private", response.content.decode())
        self.assertNotIn("synthetic-admin", response.content.decode())

    def test_provider_failure_never_uses_private_message(self):
        with patch(
            "accounts.kakao.requests.request",
            side_effect=requests.RequestException("synthetic-private"),
        ):
            with self.assertRaises(kakao.ProviderError) as failure:
                kakao.provider_request("GET", "https://kapi.kakao.com/v2/user/me")
        self.assertNotIn("synthetic-private", str(failure.exception))
        with patch(
            "accounts.kakao.requests.request",
            return_value=Mock(status_code=400, json=lambda: {"error": "synthetic-private"}),
        ):
            with self.assertRaises(kakao.ProviderError):
                kakao.provider_request("POST", "https://kauth.kakao.com/oauth/token")

    def test_reset_requires_backup_and_preserves_kakao_staff_and_business(self):
        _, kakao_user = self.member()
        legacy = get_user_model().objects.create_user(username="google_synthetic", is_active=False)
        staff = get_user_model().objects.create_user(
            username="google_staff", is_active=False, is_staff=True
        )
        output = StringIO()
        call_command("reset_legacy_accounts", stdout=output)
        self.assertEqual(json.loads(output.getvalue())["legacy_users"], 1)
        with self.assertRaises(CommandError):
            call_command("reset_legacy_accounts", apply=True, stdout=StringIO())
        business = BusinessAccount.objects.create(user=legacy, consented_at=timezone.now())
        with self.assertRaises(CommandError):
            call_command(
                "reset_legacy_accounts", apply=True, backup_confirmed=True, stdout=StringIO()
            )
        business.delete()
        call_command("reset_legacy_accounts", apply=True, backup_confirmed=True, stdout=StringIO())
        self.assertFalse(get_user_model().objects.filter(pk=legacy.pk).exists())
        self.assertEqual(
            get_user_model().objects.filter(pk__in=[kakao_user.pk, staff.pk]).count(), 2
        )
