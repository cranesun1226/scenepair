"""통합 가입/로그인은 제공자 대신 합성 이메일·SMS 응답으로 검증한다."""

import json
import re
from datetime import timedelta
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from compliance.test_factories import legal_payload
from creators.models import CreatorProfile
from matching.models import BusinessAccount, ContactPreference

from .entry import PENDING, EntryError, fingerprint
from .models import ConsoleTicket, EmailIdentity, EntryAttempt, KakaoIdentity, VerifiedPhone

PASSWORD = "h7Lr!pQ4xZm2Nw8v"
EMAIL = "member@example.com"


@override_settings(
    UNIFIED_AUTH_ENABLED=True,
    MATCHING_EMAIL_ENABLED=True,
    EMAIL_HOST="smtp.example.com",
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    SMS_ENABLED=True,
    SENS_ACCESS_KEY="synthetic",
    SENS_SECRET_KEY="synthetic",
    SENS_SERVICE_ID="synthetic",
    SENS_SENDER_NUMBER="0212345678",
    KAKAO_APP_ID="123",
    KAKAO_REST_API_KEY="synthetic",
    KAKAO_CLIENT_SECRET="synthetic",
    KAKAO_IDENTITY_HMAC_KEY="test-hmac-key-with-at-least-32-characters",
)
class EntryTests(TestCase):
    def setUp(self):
        self.client = Client(HTTP_HOST="localhost:3000")

    def post(self, path, data=None, client=None):
        return (client or self.client).post(
            "/api/entry/" + path + "/", json.dumps(data or {}), content_type="application/json"
        )

    def pending(self):
        session = self.client.get("/api/entry/me/")
        self.assertEqual(session.status_code, 200)
        key = self.client.cookies["porturun_entry_session"].value
        from django.contrib.sessions.backends.db import SessionStore

        return EntryAttempt.objects.get(pk=SessionStore(key)[PENDING])

    def begin(self):
        response = self.post("email/start", {"email": EMAIL})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["step"], "email_code")
        code = re.search(r"(?<!\d)\d{6}(?!\d)", mail.outbox[-1].body).group()
        response = self.post("email/verify", {"code": code})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["step"], "create_password")
        self.assertEqual(self.post("email/password", {"password": PASSWORD}).json()["step"], "role")
        self.assertEqual(self.post("role", {"role": "creator"}).json()["step"], "signup")
        return self.pending()

    def phone(self):
        with patch("accounts.entry.sms.send_code", return_value=True) as send:
            response = self.post("phone/send", {"phone": "01012345678"})
        self.assertEqual(response.status_code, 200, response.content)
        code = send.call_args.args[1]
        response = self.post("phone/verify", {"code": code})
        self.assertEqual(response.status_code, 200, response.content)

    def complete(self, role="creator"):
        self.post("role", {"role": role})
        return self.post("complete", {"role": role, "legal_acceptances": legal_payload()})

    @override_settings(
        SMS_ENABLED=False, SENS_ACCESS_KEY="", SENS_SECRET_KEY="", SENS_SERVICE_ID=""
    )
    def test_signup_both_roles_require_email_and_explicit_terms_without_sms(self):
        for role in ["creator", "business"]:
            with self.subTest(role=role):
                self.client = Client(HTTP_HOST="localhost:3000")
                self.begin()
                self.assertEqual(self.post("complete", {"role": role}).status_code, 400)
                self.assertFalse(get_user_model().objects.exists())
                response = self.complete(role)
                self.assertEqual(response.status_code, 200, response.content)
                user = EmailIdentity.objects.get(email=EMAIL).user
                self.assertTrue(user.check_password(PASSWORD))
                self.assertFalse(VerifiedPhone.objects.filter(user=user).exists())
                contact = ContactPreference.objects.get(user=user)
                self.assertTrue(contact.email_verified)
                self.assertEqual((contact.phone, contact.phone_source), ("", ""))
                if role == "business":
                    account = BusinessAccount.objects.get(user=user)
                    self.assertEqual(account.status, "UNVERIFIED")
                    self.assertFalse(account.name)
                else:
                    self.assertTrue(CreatorProfile.objects.filter(user=user).exists())
                self.assertEqual(self.complete(role).status_code, 400)
                get_user_model().objects.all().delete()

    def test_signup_rejects_unverified_identity_even_with_terms_and_claimed_phone(self):
        self.post("email/start", {"email": EMAIL})
        response = self.post(
            "complete",
            {"role": "creator", "phone": "01012345678", "legal_acceptances": legal_payload()},
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(get_user_model().objects.exists())

    def test_signup_does_not_store_unverified_phone_from_attempt_or_request(self):
        self.begin()
        with patch("accounts.entry.sms.send_code", return_value=True):
            self.post("phone/send", {"phone": "01012345678"})
        response = self.post(
            "complete", {"phone": "01087654321", "legal_acceptances": legal_payload()}
        )
        self.assertEqual(response.status_code, 200, response.content)
        contact = ContactPreference.objects.get()
        self.assertEqual((contact.phone, contact.phone_source), ("", ""))
        self.assertFalse(VerifiedPhone.objects.exists())

    def test_signup_preserves_sms_verified_phone_from_previous_signup_screen(self):
        self.begin()
        self.phone()
        response = self.post(
            "complete", {"phone": "01087654321", "legal_acceptances": legal_payload()}
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.complete().status_code, 200)
        contact = ContactPreference.objects.get()
        self.assertEqual((contact.phone, contact.phone_source), ("+821012345678", "sms"))
        self.assertTrue(VerifiedPhone.objects.filter(phone=contact.phone).exists())

    def test_email_login_existing_roles_and_wrong_password_never_creates_account(self):
        for role in ["creator", "business"]:
            user = get_user_model().objects.create_user(username=role, password=PASSWORD)
            EmailIdentity.objects.create(user=user, email=role + "@example.com")
            (CreatorProfile if role == "creator" else BusinessAccount).objects.create(user=user)
            bad = self.post("email", {"email": role + "@example.com", "password": "incorrect"})
            self.assertEqual(bad.status_code, 401)
            good = self.post("email", {"email": role + "@example.com", "password": PASSWORD})
            self.assertEqual(good.status_code, 200, good.content)
            self.assertEqual(good.json()["destinations"][0]["role"], role)
        self.assertEqual(EntryAttempt.objects.count(), 0)

    def test_existing_advertiser_credentials_preserved(self):
        user = get_user_model().objects.create_user(username="legacy", password=PASSWORD)
        BusinessAccount.objects.create(user=user, login_email=EMAIL)
        ContactPreference.objects.create(user=user, email=EMAIL, email_verified=True)
        response = self.post("email", {"email": EMAIL.upper(), "password": PASSWORD})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["step"], "authenticated")
        self.assertFalse(EntryAttempt.objects.exists())

    def test_email_code_is_browser_bound_single_use_and_expires(self):
        self.post("email/start", {"email": EMAIL})
        code = re.search(r"(?<!\d)\d{6}(?!\d)", mail.outbox[-1].body).group()
        self.assertEqual(
            self.post(
                "email/verify", {"code": code}, Client(HTTP_HOST="localhost:3000")
            ).status_code,
            400,
        )
        self.assertEqual(self.post("email/verify", {"code": code}).status_code, 200)
        self.assertEqual(self.post("email/verify", {"code": code}).status_code, 400)
        EntryAttempt.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.post("phone/send", {"phone": "01012345678"}).status_code, 400)

    def test_five_wrong_codes_lock_attempt_even_with_correct_code(self):
        self.post("email/start", {"email": EMAIL})
        code = re.search(r"(?<!\d)\d{6}(?!\d)", mail.outbox[-1].body).group()
        wrong = "000000" if code != "000000" else "000001"
        for _ in range(5):
            self.assertEqual(self.post("email/verify", {"code": wrong}).status_code, 400)
        self.assertEqual(self.post("email/verify", {"code": code}).status_code, 400)
        self.assertEqual(self.pending().email_tries, 5)

    def test_sms_resend_cooldown_and_code_replacement(self):
        self.begin()
        with patch("accounts.entry.sms.send_code", return_value=True) as send:
            self.assertEqual(self.post("phone/send", {"phone": "01012345678"}).status_code, 200)
            old = send.call_args.args[1]
            self.assertEqual(self.post("phone/send", {"phone": "01012345678"}).status_code, 429)
            self.assertEqual(send.call_count, 1)
            EntryAttempt.objects.update(phone_sent_at=timezone.now() - timedelta(seconds=61))
            self.assertEqual(self.post("phone/send", {"phone": "01087654321"}).status_code, 200)
            new = send.call_args.args[1]
        if old != new:
            self.assertEqual(self.post("phone/verify", {"code": old}).status_code, 400)
        self.assertEqual(self.post("phone/verify", {"code": new}).status_code, 200)
        self.assertEqual(self.pending().phone, "+821087654321")

    def test_sms_failure_and_unconfigured_never_verify_or_call_real_provider(self):
        self.begin()
        with patch("accounts.entry.sms.send_code", return_value=False):
            self.assertEqual(self.post("phone/send", {"phone": "01012345678"}).status_code, 503)
        self.assertFalse(self.pending().phone_code)
        self.assertIsNone(self.pending().phone_verified_at)
        with override_settings(SMS_ENABLED=False), patch("accounts.entry.sms.send_code") as send:
            self.assertEqual(self.post("phone/send", {"phone": "01012345678"}).status_code, 503)
            send.assert_not_called()

    def test_phone_cannot_be_verified_without_sending_and_expires(self):
        self.begin()
        self.assertEqual(self.post("phone/verify", {"code": "123456"}).status_code, 400)
        with patch("accounts.entry.sms.send_code", return_value=True) as send:
            self.post("phone/send", {"phone": "01012345678"})
        EntryAttempt.objects.update(phone_sent_at=timezone.now() - timedelta(minutes=6))
        self.assertEqual(
            self.post("phone/verify", {"code": send.call_args.args[1]}).status_code, 400
        )

    def test_bridge_returns_directly_to_requested_product_page(self):
        self.begin()
        self.complete()
        console = Client(HTTP_HOST="localhost:3100")
        start = console.get(
            "/api/auth/entry/start/", {"next": "/console/discover?thread=synthetic&notice=stale"}
        )
        issued = self.client.get(urlsplit(start.url).path + "?" + urlsplit(start.url).query)
        response = console.get(urlsplit(issued.url).path + "?" + urlsplit(issued.url).query)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            parse_qs(urlsplit(response.url).query)["next"],
            ["http://localhost:3100/console/discover?thread=synthetic"],
        )

    def test_kakao_cancel_retains_product_return_target(self):
        response = self.client.post(
            "/api/entry/kakao/start/", {"next": "/console/channels?channelTab=manage"}
        )
        state = parse_qs(urlsplit(response.url).query)["state"][0]
        cancelled = self.client.get(
            "/api/entry/kakao/callback/", {"state": state, "error": "access_denied"}
        )
        self.assertEqual(urlsplit(cancelled.url).path, "/login")
        self.assertEqual(
            parse_qs(urlsplit(cancelled.url).query)["next"], ["/console/channels?channelTab=manage"]
        )

    def test_bridge_is_browser_bound_role_bound_one_use_and_rotates_session(self):
        self.begin()
        self.complete()
        console = Client(HTTP_HOST="localhost:3100")
        start = console.get("/api/auth/entry/start/")
        issued = self.client.get(urlsplit(start.url).path + "?" + urlsplit(start.url).query)
        finish_path = urlsplit(issued.url).path + "?" + urlsplit(issued.url).query
        stranger = Client(HTTP_HOST="localhost:3100")
        stranger.get("/api/auth/entry/start/")
        self.assertEqual(stranger.get(finish_path).status_code, 400)
        self.assertEqual(console.get(finish_path).status_code, 302)
        self.assertEqual(console.get(finish_path).status_code, 400)
        self.assertTrue(ConsoleTicket.objects.get().consumed)
        self.assertFalse(self.client.get("/api/entry/me/").json()["destinations"])
        self.assertEqual(console.get("/api/auth/me/").status_code, 200)
        self.assertIsNotNone(console.get("/api/auth/me/").json()["user"])

    def test_bridge_rejects_password_change_and_disabled_user(self):
        self.begin()
        self.complete()
        console = Client(HTTP_HOST="localhost:3100")
        start = console.get("/api/auth/entry/start/")
        issued = self.client.get(urlsplit(start.url).path + "?" + urlsplit(start.url).query)
        user = EmailIdentity.objects.get().user
        user.set_password("new-password-that-invalidates-ticket")
        user.save()
        finish = console.get(urlsplit(issued.url).path + "?" + urlsplit(issued.url).query)
        self.assertEqual(finish.status_code, 400)
        self.assertFalse(ConsoleTicket.objects.get().consumed)

    def test_reset_verifies_code_before_password_change_and_is_single_use(self):
        user = get_user_model().objects.create_user(username="reset", password=PASSWORD)
        CreatorProfile.objects.create(user=user)
        EmailIdentity.objects.create(user=user, email=EMAIL)
        self.assertEqual(self.post("password-reset", {"email": EMAIL}).status_code, 200)
        self.assertEqual(
            self.post("password-reset/confirm", {"password": PASSWORD + "new"}).status_code, 400
        )
        code = re.search(r"(?<!\d)\d{6}(?!\d)", mail.outbox[-1].body).group()
        self.assertEqual(self.post("email/verify", {"code": code}).json()["step"], "new_password")
        self.assertEqual(
            self.client.get("/api/entry/me/").json()["pending"]["step"], "new_password"
        )
        self.assertEqual(
            self.post("password-reset/confirm", {"password": PASSWORD + "new"}).status_code, 200
        )
        user.refresh_from_db()
        self.assertTrue(user.check_password(PASSWORD + "new"))
        self.assertEqual(
            self.post("password-reset/confirm", {"password": PASSWORD}).status_code, 400
        )

    def test_unknown_reset_does_not_send_or_register(self):
        self.assertEqual(self.post("password-reset", {"email": EMAIL}).json()["step"], "email_code")
        self.assertFalse(mail.outbox)
        self.assertEqual(self.post("email/verify", {"code": "000000"}).status_code, 400)
        self.assertFalse(get_user_model().objects.exists())

    @override_settings(
        SMS_ENABLED=False, SENS_ACCESS_KEY="", SENS_SECRET_KEY="", SENS_SERVICE_ID=""
    )
    def test_kakao_new_identity_requires_role_and_terms_without_sms_or_email(self):
        for role in ("creator", "business"):
            with self.subTest(role=role):
                self.client = Client(HTTP_HOST="localhost:3000")
                start = self.post("kakao/start")
                state = parse_qs(urlsplit(start.url).query)["state"][0]
                identity = {
                    "subject_hash": "a" * 64,
                    "name": "합성 회원",
                    "email": "",
                    "phone": "",
                    "signup_terms": [],
                }
                with patch("accounts.entry.kakao.exchange_code", return_value=identity):
                    response = self.client.get(
                        "/api/entry/kakao/callback/", {"state": state, "code": "synthetic"}
                    )
                self.assertEqual(response.status_code, 302)
                self.assertFalse(get_user_model().objects.exists())
                self.assertEqual(
                    self.post("complete", {"legal_acceptances": legal_payload()}).status_code, 400
                )
                self.assertEqual(self.post("role", {"role": role}).status_code, 200)
                self.assertEqual(self.post("complete").status_code, 400)
                self.assertEqual(self.complete(role).status_code, 200)
                self.assertFalse(VerifiedPhone.objects.exists())
                contact = ContactPreference.objects.get()
                self.assertFalse(contact.email_verified)
                self.assertEqual((contact.phone, contact.phone_source), ("", ""))
                user = KakaoIdentity.objects.get().user
                profile = CreatorProfile if role == "creator" else BusinessAccount
                self.assertTrue(profile.objects.filter(user=user).exists())
                self.assertFalse(EmailIdentity.objects.exists())
                get_user_model().objects.all().delete()

    def test_existing_kakao_business_and_creator_do_not_need_signup(self):
        for role in ("creator", "business"):
            user = get_user_model().objects.create_user(username="kakao-" + role)
            (CreatorProfile if role == "creator" else BusinessAccount).objects.create(user=user)
            KakaoIdentity.objects.create(user=user, subject_hash=role)
            start = self.post("kakao/start")
            state = parse_qs(urlsplit(start.url).query)["state"][0]
            identity = {
                "subject_hash": role,
                "name": "",
                "email": "",
                "phone": "",
                "signup_terms": [],
            }
            with patch("accounts.entry.kakao.exchange_code", return_value=identity):
                self.client.get("/api/entry/kakao/callback/", {"state": state, "code": "synthetic"})
            self.assertEqual(
                self.client.get("/api/entry/me/").json()["destinations"][0]["role"], role
            )
            self.post("restart")
        self.assertFalse(EntryAttempt.objects.exists())

    def test_csrf_and_surface_boundaries_and_disabled_rollout(self):
        browser = Client(HTTP_HOST="localhost:3000", enforce_csrf_checks=True)
        self.assertEqual(
            self.post("email", {"email": EMAIL, "password": PASSWORD}, browser).status_code, 403
        )
        response = browser.get("/api/entry/me/")
        self.assertIn("porturun_entry_csrf", response.cookies)
        self.assertEqual(
            self.post("email", {}, Client(HTTP_HOST="localhost:3100")).status_code, 404
        )
        with override_settings(UNIFIED_AUTH_ENABLED=False):
            self.assertEqual(self.client.get("/api/entry/me/").status_code, 404)

    def test_legacy_signup_cannot_bypass_unified_auth_when_enabled(self):
        response = Client(HTTP_HOST="localhost:3200").post(
            "/api/business/auth/signup/", "{}", content_type="application/json"
        )
        self.assertEqual(response.status_code, 409)

    def test_sens_signature_payload_and_failure(self):
        from .sms import send_code

        with patch(
            "accounts.sms.requests.post",
            return_value=Mock(
                status_code=202, json=lambda: {"statusCode": "202", "requestId": "synthetic"}
            ),
        ) as post:
            self.assertTrue(send_code("+821012345678", "123456"))
            kwargs = post.call_args.kwargs
            self.assertEqual(kwargs["json"]["messages"], [{"to": "01012345678"}])
            self.assertLessEqual(len(kwargs["json"]["content"].encode("euc-kr")), 90)
            self.assertIn("x-ncp-apigw-signature-v2", kwargs["headers"])
            self.assertFalse(kwargs["allow_redirects"])
        with patch(
            "accounts.sms.requests.post",
            return_value=Mock(status_code=202, json=lambda: {"statusCode": "400"}),
        ):
            self.assertFalse(send_code("+821012345678", "123456"))

    def test_email_first_separates_existing_password_from_new_signup(self):
        user = get_user_model().objects.create_user(username="existing", password=PASSWORD)
        CreatorProfile.objects.create(user=user)
        EmailIdentity.objects.create(user=user, email=EMAIL)
        response = self.post("email/start", {"email": EMAIL})
        self.assertEqual(response.json()["step"], "password")
        self.assertFalse(mail.outbox)
        self.assertEqual(self.client.get("/api/entry/me/").json()["pending"]["step"], "password")
        self.assertEqual(self.post("email/password", {"password": PASSWORD}).status_code, 400)
        self.assertEqual(self.post("role", {"role": "business"}).status_code, 400)
        self.assertEqual(
            self.post("email", {"email": EMAIL, "password": PASSWORD}).status_code, 200
        )
        self.assertFalse(EntryAttempt.objects.exists())

    def test_new_signup_cannot_skip_email_password_or_role(self):
        self.post("email/start", {"email": EMAIL})
        self.assertEqual(self.post("email/password", {"password": PASSWORD}).status_code, 400)
        code = re.search(r"(?<!\d)\d{6}(?!\d)", mail.outbox[-1].body).group()
        self.post("email/verify", {"code": code})
        self.assertEqual(self.post("role", {"role": "creator"}).status_code, 400)
        self.assertEqual(self.post("email/password", {"password": PASSWORD}).status_code, 200)
        with patch("accounts.entry.sms.send_code") as send:
            self.assertEqual(self.post("phone/send", {"phone": "01012345678"}).status_code, 400)
            send.assert_not_called()
        self.assertEqual(self.post("role", {"role": "operator"}).status_code, 400)
        self.assertFalse(get_user_model().objects.exists())

    def test_unauthenticated_sms_does_not_charge_recipient_or_global_budget(self):
        from .models import EntryLimit

        with patch("accounts.entry.sms.send_code") as send:
            self.assertEqual(self.post("phone/send", {"phone": "01012345678"}).status_code, 400)
            send.assert_not_called()
        self.assertFalse(EntryLimit.objects.filter(key=fingerprint("sms:+821012345678")).exists())
        self.assertFalse(
            EntryLimit.objects.filter(
                key=fingerprint("sms:daily:" + timezone.now().strftime("%Y-%m-%d"))
            ).exists()
        )

    def test_expired_signup_data_and_tickets_are_purged(self):
        from compliance.retention import purge_expired

        attempt = self.begin()
        attempt.expires_at = timezone.now() - timedelta(seconds=1)
        attempt.save()
        purge_expired()
        self.assertFalse(EntryAttempt.objects.exists())

    def test_signup_attempt_removed_on_completion_and_cancel(self):
        self.begin()
        self.complete()
        self.assertFalse(EntryAttempt.objects.exists())
        self.post("restart")
        self.post("email/start", {"email": "another@example.com"})
        self.assertTrue(EntryAttempt.objects.exists())
        self.post("restart")
        self.assertFalse(EntryAttempt.objects.exists())

    def test_unlink_invalidates_unredeemed_console_ticket(self):
        from .services import apply_kakao_unlink

        user = get_user_model().objects.create_user(username="unlink", password=PASSWORD)
        CreatorProfile.objects.create(user=user)
        identity = KakaoIdentity.objects.create(user=user, subject_hash="unlink")
        ticket = ConsoleTicket.objects.create(
            user=user,
            token_hash="token",
            state_hash="state",
            auth_hash=user.get_session_auth_hash(),
            role="creator",
            expires_at=timezone.now() + timedelta(minutes=2),
        )
        apply_kakao_unlink(identity.pk)
        self.assertFalse(ConsoleTicket.objects.filter(pk=ticket.pk).exists())

    @override_settings(TRUST_PROXY=True)
    def test_trusted_proxy_clients_have_separate_request_limits(self):
        from django.test import RequestFactory

        from .entry import request_limit

        for ip in ["192.0.2.1", "192.0.2.2"]:
            request = RequestFactory().get("/", REMOTE_ADDR="172.18.0.1", HTTP_X_FORWARDED_FOR=ip)
            request_limit(request, "test", 1)
        with self.assertRaises(EntryError):
            request_limit(request, "test", 1)

    def test_reset_email_change_invalidates_pending_reset(self):
        user = get_user_model().objects.create_user(username="changed-email", password=PASSWORD)
        CreatorProfile.objects.create(user=user)
        identity = EmailIdentity.objects.create(user=user, email=EMAIL)
        self.post("password-reset", {"email": EMAIL})
        code = re.search(r"(?<!\d)\d{6}(?!\d)", mail.outbox[-1].body).group()
        self.post("email/verify", {"code": code})
        identity.email = "changed@example.com"
        identity.save()
        self.assertEqual(
            self.post("password-reset/confirm", {"password": PASSWORD + "new"}).status_code, 400
        )
        user.refresh_from_db()
        self.assertTrue(user.check_password(PASSWORD))

    def test_ticket_created_after_unlink_cannot_restore_kakao_session(self):
        from .entry import digest
        from .services import apply_kakao_unlink

        user = get_user_model().objects.create_user(username="unlink-race")
        CreatorProfile.objects.create(user=user)
        identity = KakaoIdentity.objects.create(user=user, subject_hash="unlink-race")
        browser = Client(HTTP_HOST="localhost:3100")
        start = browser.get("/api/auth/entry/start/")
        state = parse_qs(urlsplit(start.url).query)["state"][0]
        cached_hash = user.get_session_auth_hash()
        apply_kakao_unlink(identity.pk)
        # 재현: unlink가 끝난 뒤, 이전 요청이 캐시한 user로 티켓을 저장한다.
        ConsoleTicket.objects.create(
            user=user,
            token_hash=digest("late-ticket"),
            state_hash=digest(state),
            auth_hash=cached_hash,
            role="creator",
            expires_at=timezone.now() + timedelta(minutes=2),
        )
        response = browser.get("/api/auth/entry/finish/", {"token": "late-ticket"})
        self.assertEqual(response.status_code, 400)
        self.assertIsNone(browser.get("/api/auth/me/").json()["user"])


class ProductRoutesTests(SimpleTestCase):
    def test_role_return_targets_keep_product_boundary(self):
        from .product_routes import product_return_target
        from .signup import completion_url

        self.assertEqual(
            product_return_target("creator", "/console/channels?channelTab=manage&notice=stale"),
            "/console/channels?channelTab=manage",
        )
        self.assertEqual(product_return_target("business", "/console/credits"), "/console/credits")
        for role, foreign in [("creator", "/console/company"), ("business", "/onboarding/channel")]:
            self.assertEqual(product_return_target(role, foreign), "/console")
            for value in [
                "//evil.test",
                "/\\evil.test",
                "https://evil.test",
                "/login",
                "/signup/complete",
                "/api/auth/me/",
            ]:
                self.assertEqual(product_return_target(role, value), "/console")
        self.assertEqual(
            parse_qs(urlsplit(completion_url("/console/discover?thread=synthetic")).query)["next"],
            ["/console/discover?thread=synthetic"],
        )
