"""최소 API와 운영 보안 설정을 검증한다."""

import os
import subprocess
import sys

from django.conf import settings
from django.test import Client, SimpleTestCase, override_settings


class HealthTests(SimpleTestCase):
    def test_health(self):
        response = self.client.get("/api/health/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})


class SessionPolicyTests(SimpleTestCase):
    def test_login_session_lasts_two_weeks(self):
        self.assertEqual(settings.SESSION_COOKIE_AGE, 60 * 60 * 24 * 14)
        self.assertFalse(settings.SESSION_EXPIRE_AT_BROWSER_CLOSE)


class ProductionSettingsTests(SimpleTestCase):
    def settings_process(self, **overrides):
        environment = {
            **os.environ,
            "DEBUG": "False",
            "DJANGO_SECRET_KEY": "a-production-test-key-" + "x" * 64,
            "ADMIN_MFA_ENCRYPTION_KEY": "eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHg=",
            "PUBLIC_SITE_URL": "https://app.example.com",
            "INFLUENCER_SITE_URL": "https://influencer.app.example.com",
            "ADVERTISER_SITE_URL": "https://advertiser.app.example.com",
            "ALLOWED_HOSTS": "app.example.com,localhost,127.0.0.1",
            "TRUST_PROXY": "True",
            **overrides,
        }
        return subprocess.run(
            [
                sys.executable,
                "-c",
                "from config import settings; "
                "assert settings.SECURE_SSL_REDIRECT; "
                "assert settings.SESSION_COOKIE_SECURE; "
                "assert settings.CSRF_COOKIE_SECURE; "
                "assert settings.SECURE_PROXY_SSL_HEADER == "
                "('HTTP_X_FORWARDED_PROTO', 'https')",
            ],
            env=environment,
            capture_output=True,
            text=True,
        )

    def test_production_settings(self):
        result = self.settings_process()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_influencer_main_is_allowed_but_advertiser_collision_is_rejected(self):
        self.assertEqual(
            self.settings_process(INFLUENCER_SITE_URL="https://app.example.com").returncode, 0
        )
        for url in ("https://app.example.com", "https://influencer.app.example.com"):
            self.assertNotEqual(self.settings_process(ADVERTISER_SITE_URL=url).returncode, 0)

    def test_insecure_production_settings_are_rejected(self):
        for override in [
            {"PUBLIC_SITE_URL": "http://app.example.com"},
            {"ALLOWED_HOSTS": "*"},
            {"DJANGO_SECRET_KEY": "short"},
            {"ADMIN_MFA_ENCRYPTION_KEY": ""},
        ]:
            with self.subTest(override=override):
                self.assertNotEqual(self.settings_process(**override).returncode, 0)

    def test_payment_recovery_requires_keys_when_new_payments_are_paused(self):
        paused = {
            "TOSS_MODE": "test",
            "PAYMENTS_WRITE_ENABLED": "False",
            "PAYMENT_TOKEN_ENCRYPTION_KEY": "eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHg=",
            "TOSS_SECRET_KEY": "test_sk_synthetic",
        }
        result = self.settings_process(**paused)
        self.assertEqual(result.returncode, 0, result.stderr)
        for key in ("PAYMENT_TOKEN_ENCRYPTION_KEY", "TOSS_SECRET_KEY"):
            with self.subTest(key=key):
                self.assertNotEqual(self.settings_process(**{**paused, key: ""}).returncode, 0)

    @override_settings(
        SECURE_SSL_REDIRECT=True,
        SECURE_PROXY_SSL_HEADER=("HTTP_X_FORWARDED_PROTO", "https"),
    )
    def test_https_proxy_does_not_redirect_loop(self):
        response = self.client.get("/vhxnfjsqnwkehlwk!/login/", HTTP_X_FORWARDED_PROTO="https")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get("/vhxnfjsqnwkehlwk!/login/").status_code, 301)


class DebugStaticServingTests(SimpleTestCase):
    """DEBUG에서도 runserver가 아닌 서버(uvicorn)에서 /static/을 서빙해야 한다."""

    def test_whitenoise_enabled_in_debug(self):
        environment = {**os.environ, "DEBUG": "True"}
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                "from config import settings; "
                "assert 'whitenoise.middleware.WhiteNoiseMiddleware' "
                "in settings.MIDDLEWARE; "
                "assert settings.WHITENOISE_USE_FINDERS; "
                "assert settings.WHITENOISE_AUTOREFRESH",
            ],
            env=environment,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    @override_settings(WHITENOISE_USE_FINDERS=True, WHITENOISE_AUTOREFRESH=True)
    def test_admin_static_served_through_middleware(self):
        response = Client().get("/static/admin/css/base.css")
        self.assertEqual(response.status_code, 200)
