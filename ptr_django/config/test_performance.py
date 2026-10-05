import json
import os
import subprocess
import sys

from django.test import SimpleTestCase

from config.sentry import scrub_event


class PerformancePrivacyTests(SimpleTestCase):
    def test_trace_has_only_route_numbers_and_status(self):
        event = scrub_event(
            {
                "type": "transaction",
                "transaction": "GET /api/business/offers/11111111-1111-1111-1111-111111111111/",
                "user": {"id": "private"},
                "extra": {"input": "private"},
                "tags": {"http.status_code": 200, "user": "private"},
                "request": {
                    "url": "/api/x/123/?q=private",
                    "method": "GET",
                    "data": "private",
                    "headers": {"Cookie": "private"},
                },
                "spans": [
                    {
                        "op": "db",
                        "description": "SELECT private",
                        "data": {"sql": "private"},
                        "timestamp": 2,
                    },
                    {
                        "op": "resource.img",
                        "description": "https://example.test/private-channel-image",
                        "data": {"channel": "private"},
                    },
                ],
                "measurements": {"api.duration": {"value": 12, "unit": "millisecond"}},
                "breadcrumbs": {"values": [{"category": "query", "message": "SELECT private"}]},
            }
        )
        self.assertNotIn("private", json.dumps(event))
        self.assertNotIn("11111111", json.dumps(event))
        self.assertNotIn("123", json.dumps(event))
        self.assertEqual(event["measurements"]["api.duration"]["value"], 12)
        self.assertEqual(event["spans"][0]["description"], "DB query")

    def test_database_jit_default_override_and_existing_options(self):
        for jit in (None, "True", "False"):
            env = {
                **os.environ,
                "DATABASE_URL": "postgres://example:example@localhost/example?options=-c%20search_path%3Dpublic",
                "SENTRY_DSN": "",
                "DB_POOL": "True",
                "DB_STATEMENT_TIMEOUT_MS": "12000",
            }
            if jit is None:
                env.pop("DB_JIT", None)
            else:
                env["DB_JIT"] = jit
            result = subprocess.run(
                [
                    sys.executable,
                    "-c",
                    "from config.settings import DATABASES; import json; print(json.dumps(DATABASES['default']['OPTIONS']))",
                ],
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )
            options = json.loads(result.stdout)
            self.assertIn("search_path=public", options["options"])
            self.assertIn("statement_timeout=12000", options["options"])
            self.assertIn("jit=on" if jit == "True" else "jit=off", options["options"])
            self.assertEqual(options["pool"]["min_size"], 2)
            self.assertEqual(options["pool"]["max_size"], 10)
