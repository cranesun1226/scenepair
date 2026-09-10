"""운영 보안 설정과 프록시 경계를 검증한다."""

import os
import subprocess
import sys

from django.test import SimpleTestCase, override_settings
from rest_framework.request import Request
from rest_framework.test import APIRequestFactory
from rest_framework.throttling import SimpleRateThrottle


class ProductionSettingsTests(SimpleTestCase):
    def settings_process(self, **overrides):
        environment = {
            **os.environ,
            "DEBUG": "False",
            "DJANGO_SECRET_KEY": "a-production-test-key-" + "x" * 64,
            "PUBLIC_SITE_URL": "https://app.example.com",
            "ALLOWED_HOSTS": "app.example.com,localhost,127.0.0.1",
            "TRUST_PROXY": "True",
            **overrides,
        }
        return subprocess.run(
            [sys.executable, "-c", "from config import settings; "
             "assert settings.SECURE_SSL_REDIRECT; "
             "assert settings.SESSION_COOKIE_SECURE; "
             "assert settings.CSRF_COOKIE_SECURE; "
             "assert settings.REST_FRAMEWORK['NUM_PROXIES'] == 1; "
             "assert settings.CACHES['default']['BACKEND'].endswith('DatabaseCache')"],
            env=environment, capture_output=True, text=True,
        )

    def test_production_settings(self):
        result = self.settings_process()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_insecure_production_settings_are_rejected(self):
        for override in [
            {"PUBLIC_SITE_URL": "http://app.example.com"},
            {"ALLOWED_HOSTS": "*"},
            {"DJANGO_SECRET_KEY": "short"},
        ]:
            with self.subTest(override=override):
                self.assertNotEqual(self.settings_process(**override).returncode, 0)

    @override_settings(
        SECURE_SSL_REDIRECT=True,
        SECURE_PROXY_SSL_HEADER=("HTTP_X_FORWARDED_PROTO", "https"),
    )
    def test_https_proxy_does_not_redirect_loop(self):
        response = self.client.get("/admin/login/", HTTP_X_FORWARDED_PROTO="https")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get("/admin/login/").status_code, 301)

    @override_settings(REST_FRAMEWORK={"NUM_PROXIES": 1})
    def test_throttle_uses_proxy_client_ip(self):
        request = Request(APIRequestFactory().get(
            "/", REMOTE_ADDR="172.20.0.3", HTTP_X_FORWARDED_FOR="203.0.113.8"
        ))
        self.assertEqual(SimpleRateThrottle.get_ident(None, request), "203.0.113.8")
