"""Sentry 초기화와 전송 전 정제를 검증한다."""

import os
import subprocess
import sys

from django.test import SimpleTestCase

from config.sentry import (
    build_options,
    parse_traces_sample_rate,
    resolve_environment,
    scrub_event,
)


class ScrubEventTests(SimpleTestCase):
    def test_payment_keys_bodies_and_http_span_urls_are_redacted(self):
        event = scrub_event(
            {
                "request": {"data": {"payment_key": "private-key"}},
                "spans": [
                    {
                        "data": {
                            "http.url": "https://api.tosspayments.com/v1/payments/private-key/cancel?token=private-token"
                        }
                    }
                ],
                "exception": {
                    "values": [
                        {"value": "GET https://api.tosspayments.com/v1/payments/private-key"}
                    ]
                },
            }
        )
        self.assertNotIn("private-key", str(event))
        self.assertNotIn("private-token", str(event))
        self.assertNotIn("data", event["request"])

    def test_request_query_and_headers_are_redacted(self):
        event = scrub_event(
            {
                "request": {
                    "url": "https://app.example.com/connect/?code=secret-code&next=/",
                    "query_string": "code=secret-code",
                    "headers": {
                        "Cookie": "session=abc",
                        "Authorization": "Bearer xyz",
                        "X-CSRFToken": "csrf-value",
                        "Accept": "application/json",
                    },
                    "cookies": {"session": "abc"},
                }
            }
        )
        request = event["request"]
        self.assertEqual(request["url"], "https://app.example.com/connect/?[REDACTED]")
        self.assertEqual(request["query_string"], "[REDACTED]")
        self.assertEqual(request["headers"]["Cookie"], "[REDACTED]")
        self.assertEqual(request["headers"]["Authorization"], "[REDACTED]")
        self.assertEqual(request["headers"]["X-CSRFToken"], "[REDACTED]")
        self.assertEqual(request["headers"]["Accept"], "application/json")
        self.assertEqual(request["cookies"], "[REDACTED]")

    def test_exception_values_keep_shape_but_hide_secrets(self):
        event = scrub_event(
            {
                "exception": {
                    "values": [
                        {"value": "OAuth failed: /connect/?code=secret-code&state=abc"},
                        {"value": "plain failure without secrets"},
                    ]
                }
            }
        )
        values = event["exception"]["values"]
        self.assertEqual(
            values[0]["value"],
            "OAuth failed: /connect/?code=[REDACTED]&state=[REDACTED]",
        )
        self.assertEqual(values[1]["value"], "plain failure without secrets")

    def test_breadcrumbs_and_user_ip_are_redacted(self):
        event = scrub_event(
            {
                "breadcrumbs": {
                    "values": [
                        {"message": "GET /connect/?code=secret-code"},
                        {"data": {"url": "https://app.example.com/x/?token=t"}},
                    ]
                },
                "user": {"id": "7", "ip_address": "203.0.113.9"},
            }
        )
        crumbs = event["breadcrumbs"]["values"]
        self.assertEqual(crumbs[0]["message"], "GET /connect/?code=[REDACTED]")
        self.assertEqual(crumbs[1]["data"]["url"], "https://app.example.com/x/?[REDACTED]")
        self.assertEqual(event["user"], {"id": "7"})

    def test_non_dict_event_passes_through(self):
        self.assertIsNone(scrub_event(None))
        self.assertEqual(scrub_event({}), {})

    def test_fragment_tokens_redacted_but_anchors_kept(self):
        event = scrub_event(
            {
                "request": {
                    "url": "https://app.example.com/cb/#access_token=secret",
                },
                "exception": {
                    "values": [{"value": "failed: /cb/#code=secret-code"}],
                },
            }
        )
        self.assertEqual(event["request"]["url"], "https://app.example.com/cb/#[REDACTED]")
        self.assertEqual(
            event["exception"]["values"][0]["value"],
            "failed: /cb/#code=[REDACTED]",
        )
        anchored = scrub_event({"request": {"url": "https://app.example.com/x/#section"}})
        self.assertEqual(anchored["request"]["url"], "https://app.example.com/x/#section")

    def test_transaction_and_spans_are_redacted(self):
        event = scrub_event(
            {
                "transaction": "/connect/?code=secret-code",
                "spans": [
                    {"description": "GET https://app.example.com/api/x/?token=t"},
                    {"data": {"url": "https://app.example.com/y/?state=s"}},
                    {"description": "db query"},
                    "bogus",
                ],
            }
        )
        self.assertEqual(event["transaction"], "/connect/?[REDACTED]")
        self.assertEqual(
            event["spans"][0]["description"],
            "GET https://app.example.com/api/x/?[REDACTED]",
        )
        self.assertEqual(event["spans"][1]["data"]["url"], "https://app.example.com/y/?[REDACTED]")
        self.assertEqual(event["spans"][2]["description"], "db query")
        self.assertEqual(event["spans"][3], "bogus")


class ResolveOptionsTests(SimpleTestCase):
    def test_environment_prefers_explicit_value(self):
        self.assertEqual(resolve_environment("staging", False), "staging")
        self.assertEqual(resolve_environment("", False), "production")
        self.assertEqual(resolve_environment("  ", True), "development")

    def test_sample_rate_falls_back_on_bad_input(self):
        self.assertEqual(parse_traces_sample_rate("0.5", False), 0.5)
        self.assertEqual(parse_traces_sample_rate("", False), 0.2)
        self.assertEqual(parse_traces_sample_rate("bogus", False), 0.2)
        self.assertEqual(parse_traces_sample_rate("9", False), 0.2)
        self.assertEqual(parse_traces_sample_rate("", True), 1.0)


class BuildOptionsTests(SimpleTestCase):
    def test_empty_dsn_disables_sentry(self):
        self.assertIsNone(
            build_options(
                dsn="",
                environment="development",
                release="",
                traces_sample_rate=1.0,
            )
        )

    def test_options_carry_release_and_scrubbers(self):
        options = build_options(
            dsn="https://publickey@o0.ingest.sentry.io/0",
            environment="production",
            release="abc123",
            traces_sample_rate=0.2,
        )
        self.assertEqual(options["environment"], "production")
        self.assertEqual(options["release"], "abc123")
        self.assertEqual(options["traces_sample_rate"], 0.2)
        self.assertFalse(options["send_default_pii"])
        self.assertIs(options["before_send"], scrub_event)
        self.assertIs(options["before_send_transaction"], scrub_event)


class InitSentryTests(SimpleTestCase):
    def sentry_process(self, script, **overrides):
        environment = {
            **os.environ,
            "DJANGO_SETTINGS_MODULE": "config.settings",
            **overrides,
        }
        environment.pop("SENTRY_DSN", None)
        environment.pop("SENTRY_ENVIRONMENT", None)
        environment.pop("SENTRY_RELEASE", None)
        environment.pop("SENTRY_TRACES_SAMPLE_RATE", None)
        environment.update(overrides)
        return subprocess.run(
            [sys.executable, "-c", script],
            env=environment,
            capture_output=True,
            text=True,
        )

    def test_settings_import_without_dsn_leaves_client_inactive(self):
        result = self.sentry_process(
            "from config import settings; "
            "import sentry_sdk; "
            "assert not sentry_sdk.get_client().is_active()",
            # .env 파일에 실제 DSN이 있어도 빈 값으로 확정한다.
            SENTRY_DSN="",
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_settings_import_with_dsn_activates_client(self):
        result = self.sentry_process(
            "from config import settings; "
            "import sentry_sdk; "
            "client = sentry_sdk.get_client(); "
            "assert client.is_active(); "
            "assert client.options['environment'] == 'staging'; "
            "assert client.options['release'] == 'deadbeef'; "
            "assert client.options['traces_sample_rate'] == 0.5",
            SENTRY_DSN="https://publickey@o0.ingest.sentry.io/0",
            SENTRY_ENVIRONMENT="staging",
            SENTRY_RELEASE="deadbeef",
            SENTRY_TRACES_SAMPLE_RATE="0.5",
        )
        self.assertEqual(result.returncode, 0, result.stderr)


class AdminPrivacyTests(SimpleTestCase):
    def test_optional_sdk_fields_tolerate_missing_or_malformed_shapes(self):
        from config.admin_route import ADMIN_PATH

        for event in (
            {"request": None, "exception": {"values": None}},
            {"request": {"url": None}, "exception": {"values": [None, {"stacktrace": None}]}},
            {
                "transaction": ADMIN_PATH,
                "exception": {"values": [{"stacktrace": {"frames": [None]}}]},
            },
        ):
            self.assertIsInstance(scrub_event(event), dict)

    def test_admin_event_keeps_only_error_location_and_never_private_fields(self):
        from config.admin_route import ADMIN_PATH

        secret = "private-canary"
        event = {
            "event_id": "event",
            "release": "release",
            "level": "error",
            "request": {
                "url": f"https://host/{ADMIN_PATH}auth/user/123/change/?q={secret}",
                "method": "POST",
                "data": {"review_note": secret},
                "headers": {"Authorization": secret},
            },
            "extra": {"otp": secret},
            "user": {"email": secret},
            "tags": {"member": secret},
            "exception": {
                "values": [
                    {
                        "type": "ValueError",
                        "value": secret,
                        "stacktrace": {
                            "frames": [
                                {
                                    "filename": "admin.py",
                                    "function": "save_model",
                                    "lineno": 12,
                                    "vars": {"note": secret},
                                    "context_line": secret,
                                },
                            ]
                        },
                    }
                ]
            },
            "breadcrumbs": {"values": [{"message": secret}]},
            "spans": [{"description": secret}],
        }
        result = scrub_event(event)
        self.assertNotIn(secret, str(result))
        self.assertNotIn("123", str(result))
        self.assertEqual(result["exception"]["values"][0]["stacktrace"]["frames"][0]["lineno"], 12)
        self.assertEqual(result["transaction"], "admin")

    def test_sdk_disables_bodies_and_locals_and_scrubber_removes_explicit_data(self):
        options = build_options(
            dsn="https://key@example.invalid/1",
            environment="test",
            release="",
            traces_sample_rate=0,
        )
        self.assertFalse(options["include_local_variables"])
        self.assertEqual(options["max_request_body_size"], "never")
        event = scrub_event(
            {
                "request": {"data": {"email": "private"}},
                "exception": {
                    "values": [{"stacktrace": {"frames": [{"vars": {"contact": "private"}}]}}]
                },
            }
        )
        self.assertNotIn("private", str(event))
