"""메인 인플루언서·별도 광고주의 실제 쿠키/CSRF/세션 인계를 검증한다."""

import json
import re
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import Client, TestCase, override_settings

from compliance.test_factories import legal_payload
from creators.models import CreatorProfile
from matching.models import BusinessAccount

from .models import ConsoleTicket, EmailIdentity, EntryAttempt, KakaoAttempt, KakaoIdentity
from .test_entry import PASSWORD


@override_settings(
    PUBLIC_SITE_URL="http://localhost:3000",
    INFLUENCER_SITE_URL="http://localhost:3000",
    ADVERTISER_SITE_URL="http://localhost:3200",
    UNIFIED_AUTH_ENABLED=True,
    MATCHING_EMAIL_ENABLED=True,
    EMAIL_HOST="smtp.example.test",
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    KAKAO_APP_ID="123",
    KAKAO_REST_API_KEY="synthetic",
    KAKAO_CLIENT_SECRET="synthetic",
    KAKAO_IDENTITY_HMAC_KEY="synthetic-hmac-key-with-at-least-32-characters",
)
class DomainEntryTests(TestCase):
    def browser(self, role, csrf=False):
        return Client(
            HTTP_HOST="localhost:3200" if role == "business" else "localhost:3000",
            enforce_csrf_checks=csrf,
        )

    def post(self, browser, path, data=None, token=None):
        return browser.post(
            "/api/entry/" + path + "/",
            json.dumps(data or {}),
            content_type="application/json",
            **({"HTTP_X_CSRFTOKEN": token} if token else {}),
        )

    def member(self, role, both=False):
        user = get_user_model().objects.create_user(username=role, password=PASSWORD)
        EmailIdentity.objects.create(user=user, email=role + "@example.test")
        (CreatorProfile if role == "creator" else BusinessAccount).objects.create(user=user)
        if both:
            (BusinessAccount if role == "creator" else CreatorProfile).objects.create(user=user)
        return user

    def creator_login(self, browser, user=None, token=None):
        identity = {
            "subject_hash": "a" * 64,
            "name": "합성 회원",
            "email": "",
            "phone": "",
            "signup_terms": [],
        }
        if user:
            KakaoIdentity.objects.create(user=user, subject_hash=identity["subject_hash"])
        start = self.post(browser, "kakao/start", token=token)
        state = parse_qs(urlsplit(start.url).query)["state"][0]
        with patch("accounts.entry.kakao.exchange_code", return_value=identity):
            response = browser.get(
                "/api/entry/kakao/callback/", {"state": state, "code": "synthetic"}
            )
        self.assertEqual(response.status_code, 302)
        return browser.get("/api/entry/me/")

    def follow_bridge(self, browser, role):
        start = browser.get("/api/auth/entry/start/")
        issued = browser.get(start.url)
        self.assertEqual(issued.status_code, 302, issued.content)
        finished = browser.get(issued.url)
        self.assertEqual(finished.status_code, 302, finished.content)
        self.assertTrue(ConsoleTicket.objects.get(role=role).consumed)
        return finished

    def test_signup_role_is_fixed_by_host_and_terms_are_required(self):
        for role in ("creator", "business"):
            with self.subTest(role=role):
                browser = self.browser(role)
                email = role + "@example.test"
                if role == "creator":
                    pending = self.creator_login(browser).json()["pending"]
                else:
                    self.assertEqual(
                        self.post(browser, "email/start", {"email": email}).status_code, 200
                    )
                    code = re.search(r"(?<!\d)\d{6}(?!\d)", mail.outbox[-1].body).group()
                    self.post(browser, "email/verify", {"code": code})
                    pending = self.post(browser, "email/password", {"password": PASSWORD}).json()
                self.assertEqual(pending["step"], "signup")
                self.assertEqual(pending["role"], role)
                other = "business" if role == "creator" else "creator"
                self.assertEqual(self.post(browser, "role", {"role": other}).status_code, 400)
                self.assertEqual(self.post(browser, "complete").status_code, 400)
                completed = self.post(browser, "complete", {"legal_acceptances": legal_payload()})
                self.assertEqual(completed.status_code, 200, completed.content)
                self.assertEqual([d["role"] for d in completed.json()["destinations"]], [role])
                user = (
                    KakaoIdentity.objects.get().user
                    if role == "creator"
                    else EmailIdentity.objects.get(email=email).user
                )
                self.assertTrue(
                    (CreatorProfile if role == "creator" else BusinessAccount)
                    .objects.filter(user=user)
                    .exists()
                )
                self.assertFalse(
                    (BusinessAccount if role == "creator" else CreatorProfile)
                    .objects.filter(user=user)
                    .exists()
                )

    def test_same_host_bridge_csrf_and_logout_do_not_restore_entry_login(self):
        for role in ("creator", "business"):
            with self.subTest(role=role):
                user = self.member(role, both=True)
                browser = self.browser(role, csrf=True)
                entry = browser.get("/api/entry/me/")
                prefix = "porturun_business_entry" if role == "business" else "porturun_entry"
                self.assertIn(prefix + "_csrf", entry.cookies)
                self.assertNotIn("porturun_influencer_csrf", entry.cookies)
                data = {"email": role + "@example.test", "password": PASSWORD}
                self.assertEqual(self.post(browser, "email", data).status_code, 403)
                logged = (
                    self.creator_login(browser, user, entry.json()["csrf_token"])
                    if role == "creator"
                    else self.post(browser, "email", data, entry.json()["csrf_token"])
                )
                self.assertEqual(logged.status_code, 200, logged.content)
                self.assertEqual([d["role"] for d in logged.json()["destinations"]], [role])
                finish = self.follow_bridge(browser, role)
                console_cookie = (
                    "porturun_business_session"
                    if role == "business"
                    else "porturun_influencer_session"
                )
                self.assertIn(console_cookie, finish.cookies)
                self.assertNotIn(prefix + "_session", finish.cookies)
                api = "/api/business/auth/" if role == "business" else "/api/auth/"
                state = browser.get(api + "me/").json()
                self.assertIsNotNone(state["user"])
                self.assertFalse(browser.get("/api/entry/me/").json()["destinations"])
                self.assertEqual(
                    browser.get("/api/entry/bridge/", {"role": role, "state": "a" * 64}).url,
                    "http://localhost:" + ("3200" if role == "business" else "3000") + "/",
                )
                # 인증 대기 화면의 재시작은 이미 인계된 콘솔 세션을 로그아웃하지 않는다.
                entry = browser.get("/api/entry/me/")
                self.assertEqual(
                    self.post(browser, "restart", token=entry.json()["csrf_token"]).status_code, 200
                )
                self.assertIsNotNone(browser.get(api + "me/").json()["user"])
                state = browser.get(api + "me/").json()
                logout = browser.post(
                    api + "logout/",
                    "{}",
                    content_type="application/json",
                    HTTP_X_CSRFTOKEN=state["csrf_token"],
                )
                self.assertEqual(logout.status_code, 200, logout.content)
                self.assertIsNone(browser.get(api + "me/").json()["user"])
                self.assertFalse(browser.get("/api/entry/me/").json()["destinations"])

    def test_entry_cookie_on_localhost_does_not_cross_roles_or_grant_api_access(self):
        user = self.member("creator")
        browser = self.browser("creator")
        self.creator_login(browser, user)
        self.assertIsNone(browser.get("/api/auth/me/").json()["user"])
        advertiser = self.browser("business")
        advertiser.cookies = browser.cookies.copy()
        self.assertFalse(advertiser.get("/api/entry/me/").json()["destinations"])
        self.assertEqual(
            self.post(
                advertiser, "email", {"email": "creator@example.test", "password": PASSWORD}
            ).status_code,
            403,
        )
        self.assertIsNone(advertiser.get("/api/business/auth/me/").json()["user"])
        self.assertEqual(
            browser.get("/api/entry/bridge/", {"role": "business", "state": "a" * 64}).status_code,
            403,
        )
        self.assertEqual(
            self.browser("creator").get("/api/entry/me/", HTTP_HOST="localhost:3100").status_code,
            404,
        )

    def test_disallowed_methods_are_rejected_without_provider_calls(self):
        creator = self.browser("creator")
        for path in (
            "email/start",
            "email",
            "email/password",
            "email/resend",
            "email/verify",
            "password-reset",
            "password-reset/confirm",
        ):
            self.assertEqual(self.post(creator, path).status_code, 403, path)
        advertiser = self.browser("business")
        with patch("accounts.entry.kakao.exchange_code") as exchange:
            self.assertEqual(self.post(advertiser, "kakao/start").status_code, 403)
            self.assertEqual(advertiser.get("/api/entry/kakao/callback/").status_code, 403)
            exchange.assert_not_called()
        self.assertFalse(advertiser.get("/api/entry/me/").json()["kakao_configured"])
        self.assertFalse(EntryAttempt.objects.exists())
        self.assertFalse(KakaoAttempt.objects.exists())

    def test_complete_rejects_tampered_role(self):
        browser = self.browser("business")
        self.post(browser, "email/start", {"email": "tampered@example.test"})
        code = re.search(r"(?<!\d)\d{6}(?!\d)", mail.outbox[-1].body).group()
        self.post(browser, "email/verify", {"code": code})
        self.post(browser, "email/password", {"password": PASSWORD})
        EntryAttempt.objects.update(role="creator")
        result = self.post(browser, "complete", {"legal_acceptances": legal_payload()})
        self.assertEqual(result.status_code, 400)
        self.assertFalse(get_user_model().objects.exists())

    def test_complete_rejects_signup_using_the_other_login_method(self):
        for role in ("creator", "business"):
            with self.subTest(role=role):
                browser = self.browser(role)
                if role == "creator":
                    self.creator_login(browser)
                    EntryAttempt.objects.update(
                        kakao_subject="", email_verified=True, password_hash="synthetic"
                    )
                else:
                    self.post(browser, "email/start", {"email": "other-method@example.test"})
                    EntryAttempt.objects.update(kakao_subject="synthetic")
                result = self.post(browser, "complete", {"legal_acceptances": legal_payload()})
                self.assertEqual(result.status_code, 400)
                self.assertFalse(get_user_model().objects.exists())

    def test_kakao_failures_return_actionable_codes_without_provider_details(self):
        from .kakao import ProviderError

        for provider_code, expected in [
            ("KAKAO_UNAVAILABLE", "KAKAO_UNAVAILABLE"),
            ("KAKAO_TERMS_REQUIRED", "KAKAO_TERMS_REQUIRED"),
            ("private-provider-detail", "KAKAO_UNAVAILABLE"),
        ]:
            with self.subTest(provider_code=provider_code):
                browser = self.browser("creator")
                start = self.post(browser, "kakao/start")
                state = parse_qs(urlsplit(start.url).query)["state"][0]
                with patch(
                    "accounts.entry.kakao.exchange_code", side_effect=ProviderError(provider_code)
                ):
                    response = browser.get(
                        "/api/entry/kakao/callback/", {"state": state, "code": "synthetic"}
                    )
                self.assertEqual(parse_qs(urlsplit(response.url).query)["notice"], [expected])
                self.assertNotIn("private-provider-detail", response.url)
                self.assertNotIn("_auth_user_id", browser.session)

    def test_kakao_cancel_and_wrong_role_have_distinct_next_actions(self):
        browser = self.browser("creator")
        start = self.post(browser, "kakao/start")
        state = parse_qs(urlsplit(start.url).query)["state"][0]
        with patch("accounts.entry.kakao.exchange_code") as exchange:
            response = browser.get(
                "/api/entry/kakao/callback/", {"state": state, "error": "access_denied"}
            )
            exchange.assert_not_called()
        self.assertEqual(parse_qs(urlsplit(response.url).query)["notice"], ["KAKAO_CANCELLED"])
        replay = browser.get(
            "/api/entry/kakao/callback/", {"state": state, "error": "access_denied"}
        )
        self.assertEqual(parse_qs(urlsplit(replay.url).query)["notice"], ["AUTH_RETRY"])
        user = self.member("business")
        self.creator_login(browser, user)
        # creator_login reads /me after the redirect; inspect the callback separately.
        start = self.post(browser, "kakao/start")
        state = parse_qs(urlsplit(start.url).query)["state"][0]
        identity = {"subject_hash": "a" * 64}
        with patch("accounts.entry.kakao.exchange_code", return_value=identity):
            response = browser.get(
                "/api/entry/kakao/callback/", {"state": state, "code": "synthetic"}
            )
        self.assertEqual(parse_qs(urlsplit(response.url).query)["notice"], ["ENTRY_ROLE_MISMATCH"])
        self.assertNotIn("_auth_user_id", browser.session)
