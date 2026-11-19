"""외부 통신 없이 카카오 계정·연락처 인증·초기화 경계를 검증한다."""

import json
from datetime import timedelta
from io import StringIO
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

import requests
from django.contrib.admin.sites import AdminSite
from django.contrib.auth import get_user_model
from django.contrib.messages.storage.cookie import CookieStorage
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, RequestFactory, TestCase, override_settings
from django.utils import timezone
from django.utils.safestring import SafeData

from config.admin_mixins import status_badge
from config.admin_test_utils import verified_admin_request
from creators.models import Channel, CreatorProfile, OAuthGrant, PendingConnection
from creators.tests import TEST_KEY
from matching.models import (
    BusinessAccount,
    CompanyDirectoryEntry,
    ContactPreference,
    MatchOffer,
    Notification,
    OperationLog,
    QuickPhrase,
)
from matching.test_factories import advertiser_for

from . import kakao
from .admin import MemberAdmin
from .models import KakaoAttempt, KakaoIdentity, WithdrawalRecord
from .services import withdraw_user

IDENTITY = {
    "subject_hash": "synthetic-subject-hash",
    "name": "검증 사용자",
    "email": "",
    "phone": "",
    "signup_terms": [
        {
            "tag": "test_terms",
            "required": True,
            "agreed": True,
            "agreed_by": "KAUTH",
            "agreed_at": "2026-01-01T00:00:00Z",
        },
        {
            "tag": "test_privacy",
            "required": True,
            "agreed": True,
            "agreed_by": "KAUTH",
            "agreed_at": "2026-01-01T00:00:00Z",
        },
    ],
}
TERMS_RESPONSE = {"id": 456, "service_terms": IDENTITY["signup_terms"]}


class MemberRoleRenderingTests(TestCase):
    def test_multiple_roles_render_as_badges_without_literal_html(self):
        member = get_user_model().objects.create_user(
            username="synthetic-role-render", is_staff=True
        )
        BusinessAccount.objects.create(user=member, name="합성 표시 테스트")
        CreatorProfile.objects.create(user=member)
        output = MemberAdmin(get_user_model(), AdminSite()).role_summary(member)
        self.assertIsInstance(output, SafeData)
        self.assertEqual(output.count('<span class="ops-badge'), 3)
        self.assertNotIn("&lt;span", output)
        for label in ("운영자", "광고주", "인플루언서"):
            self.assertIn(label, output)

    def test_badge_join_preserves_escaping_of_label_content(self):
        member = get_user_model()(is_superuser=True)
        with patch(
            "accounts.admin.status_badge",
            side_effect=lambda label, tone: status_badge("<script>alert(1)</script>", tone),
        ):
            output = MemberAdmin(get_user_model(), AdminSite()).role_summary(member)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", output)
        self.assertNotIn("<script>", output)
        self.assertNotIn("&amp;lt;", output)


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
    def begin(self, client):
        from compliance.test_factories import legal_payload

        response = client.post(
            "/api/auth/kakao/start/", {"legal_acceptances": json.dumps(legal_payload())}
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.url.startswith("https://kauth.kakao.com/oauth/authorize?"))
        params = parse_qs(urlsplit(response.url).query)
        self.assertNotIn("scope", params)
        self.assertEqual(params["redirect_uri"], [kakao.callback_uri("creator")])
        return params["state"][0]

    def finish(self, client, state, identity=None):
        with patch("accounts.views.kakao.exchange_code", return_value=identity or IDENTITY):
            return client.get(
                "/api/auth/kakao/callback/",
                {"state": state, "code": "synthetic-code"},
            )

    def business_login(self, user):
        """광고주 세션을 연다. 카카오는 광고주에 쓸 수 없으므로 직접 로그인한다."""
        BusinessAccount.objects.get_or_create(user=user, defaults={"login_email": ""})
        browser = Client(HTTP_HOST="localhost:3200")
        browser.force_login(user)
        browser.cookies["porturun_business_session"] = browser.cookies[
            "porturun_influencer_session"
        ].value
        return browser

    def assert_login_stamp(self, response, console_target="/"):
        """카카오 로그인 성공은 메인 스탬프를 경유해 콘솔로 복귀한다."""
        self.assertTrue(response.url.startswith("http://localhost:3000/stamp?"))
        params = parse_qs(urlsplit(response.url).query)
        self.assertEqual(params["role"], ["creator"])
        self.assertEqual(params["action"], ["set"])
        self.assertEqual(params["next"], ["http://localhost:3100" + console_target])

    def post(self, client, data):
        return client.post(
            "/api/account/email-notifications/", json.dumps(data), content_type="application/json"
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
            ("agreed", False),
            ("agreed", 1),
            ("required", False),
            ("agreed_by", "APP"),
            ("agreed_at", "invalid"),
            ("agreed_at", "2026-99-01T00:00:00Z"),
            ("agreed_at", "2026-01-01T00:00:00"),
            ("agreed_at", "2099-01-01T00:00:00Z"),
        ]:
            invalid.append([{**original[0], key: value}, original[1]])
        for terms in invalid:
            with self.subTest(terms=terms):
                browser = Client(HTTP_HOST="localhost:3100")
                response = self.finish(
                    browser, self.begin(browser), identity={**IDENTITY, "signup_terms": terms}
                )
                self.assertIn("KAKAO_TERMS_REQUIRED", response.url)
                self.assertEqual(get_user_model().objects.count(), 0)
                self.assertEqual(KakaoIdentity.objects.count(), 0)
                self.assertNotIn("_auth_user_id", browser.session)

    def test_optional_signup_terms_do_not_block_signup_or_existing_login(self):
        browser, user = self.member()
        browser.post("/api/auth/logout/")
        with override_settings(KAKAO_SIGNUP_TERMS_TAGS=[]):
            response = self.finish(
                browser, self.begin(browser), identity={**IDENTITY, "signup_terms": []}
            )
            self.assert_login_stamp(response)
            self.assertEqual(browser.session["_auth_user_id"], str(user.pk))
            other = Client(HTTP_HOST="localhost:3100")
            response = self.finish(
                other, self.begin(other), identity={**IDENTITY, "subject_hash": "new-subject"}
            )
            self.assert_login_stamp(response)
            self.assertEqual(get_user_model().objects.count(), 2)
            self.assertEqual(KakaoIdentity.objects.get(subject_hash="new-subject").signup_terms, [])

    def test_existing_login_saves_explicit_current_legal_acceptance(self):
        from compliance.content import REQUIRED
        from compliance.services import accepted

        user = get_user_model().objects.create_user(username="existing-creator")
        KakaoIdentity.objects.create(user=user, subject_hash=IDENTITY["subject_hash"])
        browser = Client(HTTP_HOST="localhost:3100")
        response = self.finish(browser, self.begin(browser))
        self.assert_login_stamp(response)
        self.assertTrue(all(accepted(user, key) for key in REQUIRED))
        self.assertEqual(get_user_model().objects.count(), 1)

    def test_existing_login_without_legal_input_does_not_infer_consent(self):
        from compliance.models import LegalAcceptance

        user = get_user_model().objects.create_user(username="existing-creator")
        KakaoIdentity.objects.create(user=user, subject_hash=IDENTITY["subject_hash"])
        browser = Client(HTTP_HOST="localhost:3100")
        response = browser.post("/api/auth/kakao/start/")
        state = parse_qs(urlsplit(response.url).query)["state"][0]
        self.assert_login_stamp(self.finish(browser, state), "/signup/complete?next=%2F")
        self.assertFalse(LegalAcceptance.objects.filter(user=user).exists())

    def test_existing_login_rejects_legal_acceptance_from_other_attempt(self):
        from compliance.models import LegalAcceptance

        user = get_user_model().objects.create_user(username="existing-creator")
        KakaoIdentity.objects.create(user=user, subject_hash=IDENTITY["subject_hash"])
        browser = Client(HTTP_HOST="localhost:3100")
        state = self.begin(browser)
        session = browser.session
        session["kakao_legal"] = {**session["kakao_legal"], "state": "other-attempt"}
        session.save()
        self.assertIn("LEGAL_REQUIRED", self.finish(browser, state).url)
        self.assertFalse(LegalAcceptance.objects.filter(user=user).exists())
        self.assertNotIn("_auth_user_id", browser.session)

    def test_provider_terms_are_bound_to_kakao_user_and_fail_closed(self):
        for terms in [{**TERMS_RESPONSE, "id": 999}, {"id": 456, "service_terms": []}]:
            with patch(
                "accounts.kakao.provider_request",
                side_effect=[{"access_token": "synthetic"}, {"id": 456}, terms],
            ):
                with self.assertRaises(kakao.ProviderError):
                    kakao.exchange_code("synthetic", "creator")
        with patch(
            "accounts.kakao.provider_request",
            side_effect=[{"access_token": "synthetic"}, {"id": 456}, kakao.ProviderError()],
        ):
            with self.assertRaises(kakao.ProviderError):
                kakao.exchange_code("synthetic", "creator")

    def test_existing_provider_login_does_not_query_signup_terms(self):
        _, user = self.member()
        KakaoIdentity.objects.filter(user=user).update(subject_hash=kakao.subject_hash(456))
        with (
            override_settings(KAKAO_SIGNUP_TERMS_TAGS=[]),
            patch(
                "accounts.kakao.provider_request",
                side_effect=[{"access_token": "synthetic"}, {"id": 456}],
            ) as provider,
        ):
            result = kakao.exchange_code("synthetic", "creator")
        self.assertEqual(result["signup_terms"], [])
        self.assertEqual(provider.call_count, 2)

    def test_new_provider_signup_without_terms_configuration_skips_terms_api(self):
        with (
            override_settings(KAKAO_SIGNUP_TERMS_TAGS=[]),
            patch(
                "accounts.kakao.provider_request",
                side_effect=[{"access_token": "synthetic"}, {"id": 456}],
            ) as provider,
        ):
            result = kakao.exchange_code("synthetic", "creator")
        self.assertEqual(result["signup_terms"], [])
        self.assertEqual(provider.call_count, 2)

    def test_business_kakao_login_is_blocked(self):
        business = Client(HTTP_HOST="localhost:3200")
        start = business.post("/api/business/auth/kakao/start/")
        self.assertEqual(start.status_code, 302)
        self.assertIn("EMAIL_LOGIN_REQUIRED", start.url)
        callback = business.get("/api/business/auth/kakao/callback/", {"state": "x", "code": "x"})
        self.assertEqual(callback.status_code, 302)
        self.assertIn("EMAIL_LOGIN_REQUIRED", callback.url)
        self.assertEqual(get_user_model().objects.count(), 0)
        self.assertEqual(KakaoAttempt.objects.count(), 0)
        self.assertEqual(BusinessAccount.objects.count(), 0)

    def test_creator_callback_rejects_user_with_business_account(self):
        browser, user = self.member()
        BusinessAccount.objects.create(user=user, login_email="manager@example.com")
        browser.post("/api/auth/logout/")
        response = self.finish(browser, self.begin(browser))
        self.assertIn("ACCOUNT_SEPARATED", response.url)
        self.assertNotIn("_auth_user_id", browser.session)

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
            for client, path, notice in [
                (
                    Client(HTTP_HOST="localhost:3100"),
                    "/api/auth/kakao/callback/",
                    "INVALID_OAUTH_STATE",
                ),
                (
                    Client(HTTP_HOST="localhost:3200"),
                    "/api/business/auth/kakao/callback/",
                    "EMAIL_LOGIN_REQUIRED",
                ),
            ]:
                self.assertIn(notice, client.get(path, {"state": state, "code": "x"}).url)
            exchange.assert_not_called()
        self.finish(browser, state)
        # 로그인 상태의 뒤로가기(재사용)는 교환 없이 홈으로 돌려보낸다.
        with patch("accounts.views.kakao.exchange_code") as exchange:
            replay = browser.get("/api/auth/kakao/callback/", {"state": state, "code": "x"})
            self.assertEqual(replay.url, "http://localhost:3100/")
            exchange.assert_not_called()
        browser.post("/api/auth/logout/")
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

    def test_logged_in_back_button_after_callback_returns_home_clean(self):
        browser, user = self.member()
        state = self.begin(browser)
        self.assert_login_stamp(self.finish(browser, state))
        replay = self.finish(browser, state)
        self.assertEqual(replay.url, "http://localhost:3100/")
        self.assertEqual(browser.session["_auth_user_id"], str(user.pk))
        self.assertEqual(get_user_model().objects.count(), 1)

    def test_blocked_business_callback_preserves_business_login_email(self):
        browser = Client(HTTP_HOST="localhost:3100")
        self.finish(
            browser,
            self.begin(browser),
            identity={**IDENTITY, "email": "synthetic@example.com"},
        )
        user = get_user_model().objects.get()
        business = BusinessAccount.objects.create(user=user, login_email="manager@example.com")
        business_browser = Client(HTTP_HOST="localhost:3200")
        response = business_browser.get(
            "/api/business/auth/kakao/callback/", {"state": "x", "code": "x"}
        )
        self.assertIn("EMAIL_LOGIN_REQUIRED", response.url)
        business.refresh_from_db()
        self.assertEqual(business.login_email, "manager@example.com")
        self.assertEqual(get_user_model().objects.count(), 1)

    def test_logout_everywhere_clears_all_surfaces(self):
        creator, user = self.member()
        business = self.business_login(user)
        self.assertIsNotNone(business.get("/api/business/auth/me/").json()["user"])
        response = creator.post(
            "/api/account/logout-everywhere/",
            json.dumps({}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 410)
        self.assertIsNotNone(creator.get("/api/auth/me/").json()["user"])
        self.assertIsNotNone(business.get("/api/business/auth/me/").json()["user"])
        self.assertEqual(
            Client(HTTP_HOST="localhost:3100").post("/api/account/logout-everywhere/").status_code,
            401,
        )
        self.assertEqual(
            Client(HTTP_HOST="localhost:3000").post("/api/account/logout-everywhere/").status_code,
            404,
        )

    def test_single_surface_logout_keeps_other_surface_session(self):
        creator, user = self.member()
        business = self.business_login(user)

        creator_logout = creator.post("/api/auth/logout/")
        self.assertEqual(creator_logout.status_code, 200)
        self.assertIsNone(creator.get("/api/auth/me/").json()["user"])
        self.assertEqual(
            business.get("/api/business/auth/me/").json()["user"]["name"],
            user.first_name,
        )

        business_logout = business.post("/api/business/auth/logout/")
        self.assertEqual(business_logout.status_code, 200)
        self.assertIsNone(business.get("/api/business/auth/me/").json()["user"])

    def test_login_returns_to_requested_path(self):
        browser = Client(HTTP_HOST="localhost:3100")
        response = browser.post(
            "/api/auth/kakao/start/",
            {
                "next": "/connect?tab=channel",
                "legal_acceptances": json.dumps(
                    __import__(
                        "compliance.test_factories", fromlist=["legal_payload"]
                    ).legal_payload()
                ),
            },
        )
        state = parse_qs(urlsplit(response.url).query)["state"][0]
        callback = self.finish(browser, state)
        self.assert_login_stamp(callback, "/connect?tab=channel")

    def test_login_ignores_unsafe_or_stale_next(self):
        for next_value, expected in [
            ("https://evil.example.com/", "/"),
            ("//evil.example.com/", "/"),
            ("javascript:alert(1)", "/"),
            ("/?notice=KAKAO_CANCELLED", "/"),
            (
                "/connect?notice=KAKAO_CANCELLED&tab=channel",
                "/connect?tab=channel",
            ),
        ]:
            with self.subTest(next_value=next_value):
                browser = Client(HTTP_HOST="localhost:3100")
                response = browser.post(
                    "/api/auth/kakao/start/",
                    {
                        "next": next_value,
                        "legal_acceptances": json.dumps(
                            __import__(
                                "compliance.test_factories", fromlist=["legal_payload"]
                            ).legal_payload()
                        ),
                    },
                )
                state = parse_qs(urlsplit(response.url).query)["state"][0]
                self.assert_login_stamp(self.finish(browser, state), expected)
        browser = Client(HTTP_HOST="localhost:3100")
        response = browser.post(
            "/api/auth/kakao/start/",
            {
                "next": "/connect",
                "legal_acceptances": json.dumps(
                    __import__(
                        "compliance.test_factories", fromlist=["legal_payload"]
                    ).legal_payload()
                ),
            },
        )
        state = parse_qs(urlsplit(response.url).query)["state"][0]
        cancelled = browser.get(
            "/api/auth/kakao/callback/", {"state": state, "error": "access_denied"}
        )
        self.assertEqual(cancelled.url, "http://localhost:3100/?notice=KAKAO_CANCELLED")

    def test_orphaned_surface_session_is_cleared_before_kakao_login(self):
        browser = Client(HTTP_HOST="localhost:3100")
        orphan = get_user_model().objects.create_user(username="orphaned-session")
        browser.force_login(orphan)
        self.assertIsNone(browser.get("/api/auth/me/").json()["user"])

        state = self.begin(browser)
        attempt = KakaoAttempt.objects.get(consumed=False)
        self.assertIsNone(attempt.user_id)

        response = self.finish(
            browser,
            state,
            identity={**IDENTITY, "subject_hash": "orphan-recovery-subject"},
        )
        self.assert_login_stamp(response)
        self.assertNotEqual(browser.session["_auth_user_id"], str(orphan.pk))
        self.assertTrue(
            CreatorProfile.objects.filter(user_id=browser.session["_auth_user_id"]).exists()
        )

    def test_csrf_surface_and_configuration_required_without_prelogin_consent(self):
        client = Client(enforce_csrf_checks=True, HTTP_HOST="localhost:3100")
        expired = client.post("/api/auth/kakao/start/", {"consent": "yes"})
        self.assertEqual(expired.status_code, 302)
        self.assertIn("INVALID_OAUTH_STATE", expired.url)
        stale = client.post("/api/auth/kakao/start/", {"consent": "yes"}, HTTP_X_CSRFTOKEN="stale")
        self.assertEqual(stale.status_code, 403)
        self.assertEqual(stale.json(), {"error": "CSRF_EXPIRED"})
        csrf = client.get("/api/auth/me/").json()["csrf_token"]
        response = client.post("/api/auth/kakao/start/", {"csrfmiddlewaretoken": csrf})
        self.assertTrue(response.url.startswith("https://kauth.kakao.com/oauth/authorize?"))
        self.assertEqual(
            parse_qs(urlsplit(response.url).query)["service_terms"], ["test_terms,test_privacy"]
        )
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
        contact = browser.get("/api/auth/me/").json()["contact"]
        self.assertTrue(contact["email_verified"])
        self.assertFalse(contact["email_enabled"])
        self.assertNotIn("subject_hash", json.dumps(contact))
        self.assertEqual(ContactPreference.objects.get().phone_source, "kakao")

    @override_settings(MATCHING_EMAIL_ENABLED=True, EMAIL_HOST="smtp.test.invalid")
    def test_email_notifications_need_verified_kakao_email(self):
        browser, user = self.member()
        Channel.objects.create(
            user=user,
            youtube_id="synthetic-email-channel",
            metadata={"title": "알림 채널"},
            next_sync_at=timezone.now() + timedelta(days=100),
        )
        self.assertEqual(self.post(browser, {"enabled": True}).status_code, 400)
        ContactPreference.objects.filter(user=user).update(
            email="synthetic@example.com", email_verified=True
        )
        self.assertEqual(self.post(browser, {"enabled": True}).status_code, 200)
        self.assertTrue(ContactPreference.objects.get(user=user).email_enabled)
        self.assertEqual(self.post(browser, {"enabled": False}).status_code, 200)
        self.assertFalse(ContactPreference.objects.get(user=user).email_enabled)
        ContactPreference.objects.filter(user=user).update(email_verified=False)
        self.assertEqual(self.post(browser, {"enabled": True}).status_code, 400)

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
        identity.refresh_from_db()
        self.assertIsNotNone(identity.unlinked_at)
        response = self.finish(browser, self.begin(browser), identity=provider_identity)
        self.assert_login_stamp(response)
        identity.refresh_from_db()
        self.assertTrue(identity.linked)
        self.assertIsNone(identity.unlinked_at)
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


@override_settings(
    KAKAO_APP_ID="123",
    KAKAO_REST_API_KEY="synthetic-rest",
    KAKAO_CLIENT_SECRET="synthetic-secret",
    KAKAO_ADMIN_KEY="synthetic-admin",
    KAKAO_IDENTITY_HMAC_KEY="test-hmac-key-with-at-least-32-characters",
    KAKAO_SIGNUP_TERMS_TAGS=["test_terms", "test_privacy"],
    YOUTUBE_TOKEN_ENCRYPTION_KEY=TEST_KEY,
)
class WithdrawalTests(TestCase):
    def begin(self, client):
        from compliance.test_factories import legal_payload

        response = client.post(
            "/api/auth/kakao/start/", {"legal_acceptances": json.dumps(legal_payload())}
        )
        params = parse_qs(urlsplit(response.url).query)
        return params["state"][0]

    def finish(self, client, state, identity=None):
        with patch("accounts.views.kakao.exchange_code", return_value=identity or IDENTITY):
            return client.get(
                "/api/auth/kakao/callback/",
                {"state": state, "code": "synthetic-code"},
            )

    def business_login(self, user):
        BusinessAccount.objects.get_or_create(user=user, defaults={"login_email": ""})
        browser = Client(HTTP_HOST="localhost:3200")
        browser.force_login(user)
        browser.cookies["porturun_business_session"] = browser.cookies[
            "porturun_influencer_session"
        ].value
        return browser

    def assert_login_stamp(self, response, console_target="/"):
        """카카오 로그인 성공은 메인 스탬프를 경유해 콘솔로 복귀한다."""
        self.assertTrue(response.url.startswith("http://localhost:3000/stamp?"))
        params = parse_qs(urlsplit(response.url).query)
        self.assertEqual(params["role"], ["creator"])
        self.assertEqual(params["action"], ["set"])
        self.assertEqual(params["next"], ["http://localhost:3100" + console_target])

    def member(self):
        browser = Client(HTTP_HOST="localhost:3100")
        self.finish(browser, self.begin(browser))
        return browser, get_user_model().objects.get()

    def leave(self, client, data=None):
        return client.post(
            "/api/account/withdraw/",
            json.dumps({"confirm": True} if data is None else data),
            content_type="application/json",
        )

    def grant(self, user):
        return OAuthGrant.objects.create(
            user=user,
            subject="synthetic",
            scopes=[],
            access_encrypted="synthetic-encrypted",
            expires_at=timezone.now(),
        )

    def channel(self, user, youtube_id):
        return Channel.objects.create(
            user=user,
            grant=self.grant(user),
            youtube_id=youtube_id,
            next_sync_at=timezone.now(),
        )

    def advertiser(self, business):
        if not business.website:
            business.website = "https://withdrawal.example.test"
            business.status = "REVIEW_APPROVED"
            business.save()
        return advertiser_for(business)

    def test_withdraw_requires_login_and_confirm(self):
        browser, _ = self.member()
        self.assertEqual(self.leave(browser, {}).status_code, 400)
        self.assertEqual(self.leave(browser, {"confirm": False}).status_code, 400)
        browser.post("/api/auth/logout/")
        self.assertEqual(self.leave(browser).status_code, 401)
        self.assertEqual(
            Client(HTTP_HOST="localhost:3000").post("/api/account/withdraw/").status_code,
            404,
        )

    def test_withdraw_erases_pii_but_keeps_transaction_skeleton(self):
        browser, user = self.member()
        ContactPreference.objects.filter(user=user).update(
            email="synthetic@example.com",
            email_verified=True,
            email_enabled=True,
            phone="+821012345678",
            phone_source="kakao",
        )
        business = BusinessAccount.objects.create(
            user=user,
            name="검증 광고주",
            website="https://example.com",
            representative="검증 담당자",
            login_email="synthetic@example.com",
            contact_phone="01012345678",
            contact_email="manager@example.com",
            waitlist_requested_at=timezone.now(),
            status="REVIEW_APPROVED",
        )
        advertiser = self.advertiser(business)
        plain = self.channel(user, "plain-channel")
        traded = self.channel(user, "traded-channel")
        offer = MatchOffer.objects.create(
            advertiser=advertiser, channel=traded, expires_at=timezone.now() + timedelta(days=7)
        )
        Notification.objects.create(user=user, surface="creator", text="검증 알림")
        QuickPhrase.objects.create(user=user, surface="creator", text="검증 문구")

        self.assertEqual(self.leave(browser).status_code, 200)
        self.assertIsNone(browser.get("/api/auth/me/").json()["user"])

        user.refresh_from_db()
        self.assertFalse(user.is_active)
        self.assertEqual(user.first_name, "")
        identity = KakaoIdentity.objects.get(user=user)
        self.assertFalse(identity.linked)
        self.assertIsNotNone(identity.withdrawn_at)
        self.assertTrue(identity.subject_hash.startswith("withdrawn:"))
        record = WithdrawalRecord.objects.get(user=user)
        self.assertEqual(record.subject_hash, IDENTITY["subject_hash"])

        contact = ContactPreference.objects.get(user=user)
        self.assertEqual((contact.email, contact.phone, contact.phone_source), ("", "", ""))
        self.assertFalse(contact.email_verified or contact.email_enabled)
        business.refresh_from_db()
        self.assertEqual(business.name, "탈퇴한 광고주")
        self.assertEqual(business.representative, "")
        self.assertEqual(business.login_email, "")
        self.assertEqual(business.contact_phone, "")
        self.assertEqual(business.contact_email, "")
        self.assertIsNone(business.waitlist_requested_at)
        self.assertEqual(business.status, "UNVERIFIED")
        self.assertTrue(CompanyDirectoryEntry.objects.filter(pk=advertiser.pk).exists())
        self.assertTrue(MatchOffer.objects.filter(pk=offer.pk).exists())
        self.assertFalse(Channel.objects.filter(pk=plain.pk).exists())
        traded.refresh_from_db()
        self.assertEqual(traded.status, "WITHDRAWN")
        self.assertIsNone(traded.youtube_id)
        self.assertEqual(traded.metadata, {})
        self.assertIsNone(traded.grant_id)
        self.assertEqual(Notification.objects.count(), 0)
        self.assertEqual(QuickPhrase.objects.count(), 0)
        self.assertTrue(OperationLog.objects.filter(action="회원 탈퇴").exists())

    def test_withdraw_blocked_by_unsettled_offer_only(self):
        browser, user = self.member()
        business = BusinessAccount.objects.create(user=user, name="검증 광고주")
        traded = self.channel(user, "traded-channel")
        offer = MatchOffer.objects.create(
            advertiser=self.advertiser(business),
            channel=traded,
            status="CONFIRMED",
            expires_at=timezone.now() + timedelta(days=7),
        )
        response = self.leave(browser)
        self.assertEqual(response.status_code, 400)
        self.assertIn("협업", response.json()["detail"])
        user.refresh_from_db()
        self.assertTrue(user.is_active)
        offer.progress = "SETTLED"
        offer.save()
        self.assertEqual(self.leave(browser).status_code, 200)

    def test_rejoin_after_withdraw_starts_fresh(self):
        browser, user = self.member()
        old_pk = user.pk
        self.assertEqual(self.leave(browser).status_code, 200)
        other = Client(HTTP_HOST="localhost:3100")
        response = self.finish(other, self.begin(other))
        self.assert_login_stamp(response)
        self.assertEqual(get_user_model().objects.count(), 2)
        user.refresh_from_db()
        self.assertFalse(user.is_active)
        fresh = get_user_model().objects.exclude(pk=old_pk).get()
        self.assertEqual(other.session["_auth_user_id"], str(fresh.pk))
        identity = KakaoIdentity.objects.get(user=fresh)
        self.assertTrue(identity.linked)
        self.assertIsNone(identity.withdrawn_at)
        self.assertEqual(identity.subject_hash, IDENTITY["subject_hash"])

    def test_withdraw_twice_fails(self):
        _, user = self.member()
        withdraw_user(user.pk)
        with self.assertRaises(ValidationError):
            withdraw_user(user.pk)

    def test_housekeeping_purges_old_withdrawal_and_operation_logs(self):
        from matching.services import housekeeping

        _, user = self.member()
        withdraw_user(user.pk)
        WithdrawalRecord.objects.update(created_at=timezone.now() - timedelta(days=366))
        OperationLog.objects.update(created_at=timezone.now() - timedelta(days=366))
        housekeeping()
        self.assertEqual(WithdrawalRecord.objects.count(), 0)
        self.assertTrue(OperationLog.objects.exists())
        OperationLog.objects.update(created_at=timezone.now() - timedelta(days=365 * 3 + 1))
        housekeeping()
        self.assertEqual(OperationLog.objects.count(), 0)

    def test_webhook_after_withdraw_does_not_touch_history(self):
        browser, user = self.member()
        identity = KakaoIdentity.objects.get(user=user)
        identity.subject_hash = kakao.subject_hash(456)
        identity.save()
        self.assertEqual(self.leave(browser).status_code, 200)
        response = Client(HTTP_HOST="localhost:3000").post(
            "/api/webhooks/kakao/unlink/",
            {"app_id": "123", "user_id": "456"},
            HTTP_AUTHORIZATION="KakaoAK synthetic-admin",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(WithdrawalRecord.objects.count(), 1)
        user.refresh_from_db()
        self.assertFalse(user.is_active)

    def test_withdraw_from_business_surface(self):
        browser, user = self.member()
        business = self.business_login(user)
        self.assertEqual(self.leave(business).status_code, 200)
        user.refresh_from_db()
        self.assertFalse(user.is_active)

    def test_logout_and_withdraw_return_unstamp(self):
        browser, user = self.member()
        everywhere = browser.post(
            "/api/account/logout-everywhere/",
            json.dumps({}),
            content_type="application/json",
        )
        self.assertEqual(everywhere.status_code, 410)
        other = Client(HTTP_HOST="localhost:3100")
        self.finish(
            other, self.begin(other), identity={**IDENTITY, "subject_hash": "unstamp-subject"}
        )
        gone = self.leave(other)
        self.assertEqual(gone.status_code, 200)
        params = parse_qs(urlsplit(gone.json()["unstamp_url"]).query)
        self.assertEqual(params["role"], ["creator"])
        self.assertEqual(params["action"], ["remove"])

    def test_operator_action_withdraws_member(self):
        _, user = self.member()
        staff = get_user_model().objects.create_user(
            username="operator", is_staff=True, is_superuser=True
        )
        handler = MemberAdmin(get_user_model(), AdminSite())
        request = RequestFactory().post(
            "/vhxnfjsqnwkehlwk!/", {"confirm_action": "withdraw_member"}
        )
        request.user = staff
        request._messages = CookieStorage(request)
        handler.withdraw_member(
            verified_admin_request(request), get_user_model().objects.filter(pk=user.pk)
        )
        user.refresh_from_db()
        self.assertFalse(user.is_active)
        self.assertEqual(WithdrawalRecord.objects.get(user=user).reason, "운영자 처리")
        handler.withdraw_member(
            verified_admin_request(request), get_user_model().objects.filter(pk=user.pk)
        )

    def test_operator_force_withdraw_bypasses_unsettled_offer(self):
        _, user = self.member()
        business = BusinessAccount.objects.create(user=user, name="검증 광고주")
        traded = self.channel(user, "traded-channel")
        MatchOffer.objects.create(
            advertiser=self.advertiser(business),
            channel=traded,
            status="CONFIRMED",
            expires_at=timezone.now() + timedelta(days=7),
        )
        staff = get_user_model().objects.create_user(
            username="operator", is_staff=True, is_superuser=True
        )
        handler = MemberAdmin(get_user_model(), AdminSite())
        request = RequestFactory().post(
            "/vhxnfjsqnwkehlwk!/", {"confirm_action": "withdraw_member"}
        )
        request.user = staff
        request._messages = CookieStorage(request)
        handler.withdraw_member(
            verified_admin_request(request), get_user_model().objects.filter(pk=user.pk)
        )
        user.refresh_from_db()
        self.assertTrue(user.is_active)
        force_request = RequestFactory().post(
            "/vhxnfjsqnwkehlwk!/", {"confirm_action": "force_withdraw_member"}
        )
        force_request.user = staff
        force_request._messages = CookieStorage(force_request)
        handler.force_withdraw_member(
            verified_admin_request(force_request), get_user_model().objects.filter(pk=user.pk)
        )
        user.refresh_from_db()
        self.assertFalse(user.is_active)
        self.assertEqual(WithdrawalRecord.objects.get(user=user).reason, "운영자 강제 처리")


class SurfaceRoleMemoTests(TestCase):
    def test_role_is_read_once_per_user_and_only_confirmed_roles_are_kept(self):
        from .views import has_surface_role

        user = get_user_model().objects.create_user(username="surface-role-memo")
        self.assertFalse(has_surface_role(user, "creator"))
        CreatorProfile.objects.create(user=user, consented_at=timezone.now())
        with self.assertNumQueries(1):
            self.assertTrue(has_surface_role(user, "creator"))
        with self.assertNumQueries(0):
            self.assertTrue(has_surface_role(user, "creator"))
        fresh = get_user_model().objects.get(pk=user.pk)
        with self.assertNumQueries(1):
            self.assertFalse(has_surface_role(fresh, "business"))
        self.assertFalse(has_surface_role(fresh, "unknown"))
