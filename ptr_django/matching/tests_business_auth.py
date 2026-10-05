"""외부 통신 없이 광고주 이메일 인증·차단 경계를 검증한다."""

import json
import re
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import Client, TestCase, override_settings

from matching.models import BusinessAccount, BusinessAuthAttempt, ContactPreference

EMAIL = "manager@brand.example.com"
PASSWORD = "w9Jk#mQ2vLp4xZn7"


@override_settings(MATCHING_EMAIL_ENABLED=True, EMAIL_HOST="smtp.example.com")
class BusinessAuthTests(TestCase):
    def setUp(self):
        self.brand = Client(HTTP_HOST="localhost:3200")

    def post(self, path, data):
        if path == "/api/business/auth/signup/":
            from compliance.test_factories import legal_payload

            data = {"legal_acceptances": legal_payload(), "logo_authority_confirmed": True, **data}
            from .tests_required_logos import image_upload

            return self.brand.post(path, {"payload": json.dumps(data), "file": image_upload()})
        return self.brand.post(path, json.dumps(data), content_type="application/json")

    def link_params(self, path_fragment):
        urls = re.findall(r"https?://\S+", mail.outbox[-1].body)
        target = [url for url in urls if path_fragment in url][0]
        params = parse_qs(urlsplit(target).query)
        return params["uid"][0], params["token"][0]

    def signup(self, email=EMAIL, password=PASSWORD):
        return self.post("/api/business/auth/signup/", {"email": email, "password": password})

    def verified_user(self, email=EMAIL):
        self.assertEqual(self.signup(email).status_code, 201)
        uid, token = self.link_params("/api/business/auth/verify-email/")
        response = Client(HTTP_HOST="localhost:3200").get(
            "/api/business/auth/verify-email/", {"uid": uid, "token": token}
        )
        self.assertIn("EMAIL_VERIFIED", response.url)
        return get_user_model().objects.get(businessaccount__login_email=email)

    def test_signup_creates_unverified_business_and_sends_link(self):
        response = self.signup()
        self.assertEqual(response.status_code, 201)
        business = BusinessAccount.objects.get(login_email=EMAIL)
        self.assertEqual(business.status, "UNVERIFIED")
        self.assertTrue(business.user.has_usable_password())
        preference = ContactPreference.objects.get(user=business.user)
        self.assertEqual(preference.email, EMAIL)
        self.assertFalse(preference.email_verified)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("/api/business/auth/verify-email/", mail.outbox[0].body)

    def test_signup_missing_logo_or_declaration_is_atomic(self):
        from compliance.test_factories import legal_payload

        from .models import BusinessLogo, OperationLog
        from .tests_required_logos import image_upload

        data = {
            "legal_acceptances": legal_payload(),
            "email": EMAIL,
            "password": PASSWORD,
            "logo_authority_confirmed": True,
        }
        response = self.brand.post(
            "/api/business/auth/signup/", json.dumps(data), content_type="application/json"
        )
        self.assertEqual(response.status_code, 400, response.content)
        data["logo_authority_confirmed"] = False
        response = self.brand.post(
            "/api/business/auth/signup/", {"payload": json.dumps(data), "file": image_upload()}
        )
        self.assertEqual(response.status_code, 400, response.content)
        self.assertFalse(BusinessAccount.objects.exists())
        self.assertFalse(BusinessLogo.objects.exists())
        self.assertFalse(OperationLog.objects.exists())
        self.assertFalse(get_user_model().objects.exists())
        self.assertEqual(len(mail.outbox), 0)

    def test_signup_invalid_legal_acceptances_does_not_create_logo(self):
        from .models import BusinessLogo
        from .tests_required_logos import image_upload

        response = self.brand.post(
            "/api/business/auth/signup/",
            {
                "payload": json.dumps(
                    {
                        "email": EMAIL,
                        "password": PASSWORD,
                        "logo_authority_confirmed": True,
                        "legal_acceptances": [],
                    }
                ),
                "file": image_upload(),
            },
        )
        self.assertEqual(response.status_code, 400, response.content)
        self.assertFalse(BusinessAccount.objects.exists())
        self.assertFalse(BusinessLogo.objects.exists())

    def test_signup_rejects_duplicate_invalid_and_weak(self):
        self.assertEqual(self.signup().status_code, 201)
        taken = self.signup("Manager@Brand.Example.com")
        self.assertEqual(taken.status_code, 409)
        self.assertEqual(taken.json()["error"], "EMAIL_TAKEN")
        invalid = self.signup("not-an-email")
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(invalid.json()["error"], "VALIDATION_ERROR")
        weak = self.signup("other@brand.example.com", "123")
        self.assertEqual(weak.status_code, 400)
        self.assertEqual(weak.json()["error"], "VALIDATION_ERROR")

    @override_settings(MATCHING_EMAIL_ENABLED=False)
    def test_signup_without_smtp_does_not_create_user(self):
        response = self.signup()
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"], "EMAIL_UNAVAILABLE")
        self.assertEqual(get_user_model().objects.count(), 0)

    def test_verify_bad_link_and_wrong_surface(self):
        self.assertEqual(self.signup().status_code, 201)
        bad = self.brand.get("/api/business/auth/verify-email/", {"uid": "bad", "token": "bad"})
        self.assertIn("INVALID_VERIFY_LINK", bad.url)
        creator = Client(HTTP_HOST="localhost:3100")
        denied = creator.get("/api/business/auth/verify-email/", {"uid": "x", "token": "y"})
        self.assertEqual(denied.status_code, 404)
        self.assertFalse(ContactPreference.objects.get().email_verified)

    def test_verify_resend_and_unknown_email(self):
        self.assertEqual(self.signup().status_code, 201)
        resend = self.post("/api/business/auth/verify-email/resend/", {"email": EMAIL})
        self.assertEqual(resend.status_code, 200)
        self.assertEqual(len(mail.outbox), 2)
        unknown = self.post(
            "/api/business/auth/verify-email/resend/", {"email": "nobody@example.com"}
        )
        self.assertEqual(unknown.status_code, 404)
        self.assertEqual(unknown.json()["error"], "EMAIL_NOT_FOUND")

    def test_login_requires_verified_email(self):
        self.assertEqual(self.signup().status_code, 201)
        pending = self.post("/api/business/auth/login/", {"email": EMAIL, "password": PASSWORD})
        self.assertEqual(pending.status_code, 403)
        self.assertEqual(pending.json()["error"], "EMAIL_NOT_VERIFIED")
        self.verified_user("second@brand.example.com")
        response = self.post(
            "/api/business/auth/login/",
            {"email": "second@brand.example.com", "password": PASSWORD},
        )
        self.assertEqual(response.status_code, 200)
        stamp = parse_qs(urlsplit(response.json()["stamp_url"]).query)
        self.assertEqual(stamp["role"], ["business"])
        self.assertEqual(stamp["action"], ["set"])
        session = self.brand.get("/api/business/auth/me/").json()
        self.assertIsNotNone(session["user"])
        self.assertTrue(session["password_auth"])
        self.assertTrue(session["email_verified"])
        self.assertFalse(session["needs_password_setup"])

    def test_login_rejects_wrong_password_and_unknown_email(self):
        self.verified_user()
        wrong = self.post(
            "/api/business/auth/login/", {"email": EMAIL, "password": "wrong-password-1"}
        )
        self.assertEqual(wrong.status_code, 401)
        self.assertEqual(wrong.json()["error"], "INVALID_CREDENTIALS")
        unknown = self.post(
            "/api/business/auth/login/", {"email": "nobody@example.com", "password": PASSWORD}
        )
        self.assertEqual(unknown.status_code, 401)
        self.assertEqual(unknown.json()["error"], "INVALID_CREDENTIALS")

    def test_login_blocks_disabled_user(self):
        user = self.verified_user()
        user.is_active = False
        user.save()
        response = self.post("/api/business/auth/login/", {"email": EMAIL, "password": PASSWORD})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["error"], "LOGIN_DISABLED")

    def test_login_without_password_sends_setup_link(self):
        user = get_user_model().objects.create_user(username="kakao_legacy")
        BusinessAccount.objects.create(user=user, login_email=EMAIL)
        ContactPreference.objects.create(user=user, email=EMAIL, email_verified=True)
        response = self.post(
            "/api/business/auth/login/", {"email": EMAIL, "password": "anything-1"}
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["error"], "PASSWORD_SETUP_REQUIRED")
        self.assertIn("/reset-password", mail.outbox[-1].body)
        uid, token = self.link_params("/reset-password")
        confirm = self.post(
            "/api/business/auth/password-reset/confirm/",
            {"uid": uid, "token": token, "new_password": PASSWORD},
        )
        self.assertEqual(confirm.status_code, 200)
        user.refresh_from_db()
        self.assertTrue(user.has_usable_password())
        login = self.post("/api/business/auth/login/", {"email": EMAIL, "password": PASSWORD})
        self.assertEqual(login.status_code, 200)

    def test_login_rate_limit_after_failures(self):
        self.verified_user()
        for _ in range(10):
            response = self.post(
                "/api/business/auth/login/",
                {"email": EMAIL, "password": "wrong-password-1"},
            )
            self.assertEqual(response.status_code, 401)
        blocked = self.post("/api/business/auth/login/", {"email": EMAIL, "password": PASSWORD})
        self.assertEqual(blocked.status_code, 429)
        self.assertEqual(blocked.json()["error"], "RATE_LIMITED")

    def test_send_rate_limit(self):
        self.assertEqual(self.signup().status_code, 201)
        for _ in range(4):
            response = self.post("/api/business/auth/verify-email/resend/", {"email": EMAIL})
            self.assertEqual(response.status_code, 200)
        blocked = self.post("/api/business/auth/verify-email/resend/", {"email": EMAIL})
        self.assertEqual(blocked.status_code, 429)
        self.assertEqual(blocked.json()["error"], "RATE_LIMITED")

    def test_password_reset_roundtrip_and_bad_link(self):
        self.verified_user()
        unknown = self.post("/api/business/auth/password-reset/", {"email": "nobody@example.com"})
        self.assertEqual(unknown.status_code, 404)
        request = self.post("/api/business/auth/password-reset/", {"email": EMAIL})
        self.assertEqual(request.status_code, 200)
        bad = self.post(
            "/api/business/auth/password-reset/confirm/",
            {"uid": "bad", "token": "bad", "new_password": PASSWORD},
        )
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(bad.json()["error"], "INVALID_RESET_LINK")
        uid, token = self.link_params("/reset-password")
        weak = self.post(
            "/api/business/auth/password-reset/confirm/",
            {"uid": uid, "token": token, "new_password": "123"},
        )
        self.assertEqual(weak.status_code, 400)
        confirm = self.post(
            "/api/business/auth/password-reset/confirm/",
            {"uid": uid, "token": token, "new_password": "n7Xq#tR4vBm9wKd2"},
        )
        self.assertEqual(confirm.status_code, 200)
        login = self.post(
            "/api/business/auth/login/",
            {"email": EMAIL, "password": "n7Xq#tR4vBm9wKd2"},
        )
        self.assertEqual(login.status_code, 200)

    def test_password_change_requires_current_password(self):
        self.verified_user()
        self.post("/api/business/auth/login/", {"email": EMAIL, "password": PASSWORD})
        wrong = self.post(
            "/api/business/auth/password-change/",
            {"current_password": "wrong-password-1", "new_password": "n7Xq#tR4vBm9wKd2"},
        )
        self.assertEqual(wrong.status_code, 401)
        changed = self.post(
            "/api/business/auth/password-change/",
            {"current_password": PASSWORD, "new_password": "n7Xq#tR4vBm9wKd2"},
        )
        self.assertEqual(changed.status_code, 200)
        # 변경 후에도 같은 세션이 유지된다.
        self.assertIsNotNone(self.brand.get("/api/business/auth/me/").json()["user"])
        logged_out = Client(HTTP_HOST="localhost:3200")
        old = logged_out.post(
            "/api/business/auth/login/",
            json.dumps({"email": EMAIL, "password": PASSWORD}),
            content_type="application/json",
        )
        self.assertEqual(old.status_code, 401)

    def test_password_change_requires_business_account(self):
        creator = Client(HTTP_HOST="localhost:3100")
        denied = creator.post(
            "/api/business/auth/password-change/",
            json.dumps({"current_password": "x", "new_password": PASSWORD}),
            content_type="application/json",
        )
        self.assertEqual(denied.status_code, 404)

    def test_business_logout_returns_unstamp(self):
        self.verified_user()
        self.post("/api/business/auth/login/", {"email": EMAIL, "password": PASSWORD})
        response = self.post("/api/business/auth/logout/", {})
        self.assertEqual(response.status_code, 200)
        params = parse_qs(urlsplit(response.json()["unstamp_url"]).query)
        self.assertEqual(params["role"], ["business"])
        self.assertEqual(params["action"], ["remove"])
        self.assertEqual(params["next"], ["http://localhost:3200/"])

    def test_kakao_start_and_callback_are_blocked_for_business(self):
        start = self.brand.post("/api/business/auth/kakao/start/")
        self.assertEqual(start.status_code, 302)
        self.assertIn("EMAIL_LOGIN_REQUIRED", start.url)
        callback = self.brand.get("/api/business/auth/kakao/callback/", {"state": "x", "code": "x"})
        self.assertEqual(callback.status_code, 302)
        self.assertIn("EMAIL_LOGIN_REQUIRED", callback.url)
        self.assertEqual(get_user_model().objects.count(), 0)
        self.assertEqual(BusinessAuthAttempt.objects.count(), 0)
