import json
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.db import DatabaseError
from django.test import SimpleTestCase


class OperationsHealthTests(SimpleTestCase):
    def test_both_read_only_probes_run_once_with_independent_results(self):
        output = StringIO()
        with (
            patch(
                "accounts.management.commands.operations_health_check.security_status",
                return_value={"active_staff": 2},
            ) as security,
            patch(
                "accounts.management.commands.operations_health_check.health_status",
                return_value={"review_orders": 0},
            ) as billing,
        ):
            call_command("operations_health_check", stdout=output)
        result = json.loads(output.getvalue())
        self.assertEqual(result["admin_security"], {"active_staff": 2})
        self.assertEqual(result["billing_health"], {"review_orders": 0})
        self.assertEqual(result["probes"]["admin_security"]["status"], "ok")
        security.assert_called_once_with()
        billing.assert_called_once_with()

    def test_failed_security_query_does_not_hide_billing_or_leak_error(self):
        output = StringIO()
        with (
            patch(
                "accounts.management.commands.operations_health_check.security_status",
                side_effect=DatabaseError("private SQL"),
            ),
            patch(
                "accounts.management.commands.operations_health_check.health_status",
                return_value={"review_orders": 0},
            ),
        ):
            call_command("operations_health_check", stdout=output)
        result = json.loads(output.getvalue())
        self.assertEqual(result["admin_security"], {})
        self.assertEqual(result["probes"]["admin_security"]["status"], "error")
        self.assertEqual(result["billing_health"], {"review_orders": 0})
        self.assertNotIn("private SQL", output.getvalue())
