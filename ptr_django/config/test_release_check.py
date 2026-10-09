"""A failed gate must stop before later checks or advertising-history writes."""

from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase


class ReleaseCheckTests(SimpleTestCase):
    def invoke(self, phase, fail=None, contract=None):
        seen = []

        def command(name, **options):
            seen.append((name, options))
            if name == fail:
                raise CommandError("synthetic gate failure")
            expected = {
                "official_source_check": "official-review-schema-v3"
                if phase == "migrated"
                else "official-review-v5",
            }.get(name)
            if expected:
                options["stdout"].write(contract if contract is not None else expected)

        with patch("accounts.management.commands.release_check.call_command", side_effect=command):
            if fail or contract is not None:
                with self.assertRaises(CommandError):
                    call_command("release_check", phase)
            else:
                call_command("release_check", phase)
        return seen

    def test_preflight_never_reaches_later_gates_after_a_failure(self):
        order = [
            "check",
            "unified_auth_check",
            "automatic_collection_check",
            "official_source_check",
        ]
        for index, name in enumerate(order):
            with self.subTest(gate=name):
                seen = self.invoke("preflight", fail=name)
                self.assertEqual([name for name, _ in seen], order[: index + 1])
        seen = self.invoke("preflight")
        self.assertTrue(seen[0][1]["deploy"])
        self.assertEqual(seen[0][1]["fail_level"], "WARNING")

    def test_unknown_contracts_are_rejected_before_advertising_history_is_written(self):
        for phase in ("preflight", "migrated"):
            for output in ("official-review-v1", "", "official-review-schema-v3\nextra"):
                with self.subTest(phase=phase, output=output):
                    seen = self.invoke(phase, contract=output)
                    self.assertNotIn("business_readiness_check", [name for name, _ in seen])

    def test_migrated_auth_and_schema_failures_cannot_record_advertising(self):
        for name in ("unified_auth_check", "official_source_check", "automatic_collection_check"):
            seen = self.invoke("migrated", fail=name)
            self.assertNotIn("business_readiness_check", [name for name, _ in seen])
        seen = self.invoke("migrated")
        self.assertTrue(
            next(options for name, options in seen if name == "automatic_collection_check")[
                "schema_compatible"
            ]
        )
        self.assertEqual(seen[-1][0], "business_readiness_check")
        self.assertTrue(seen[-1][1]["gate_if_live"])
        self.assertTrue(seen[-1][1]["record_advertising"])

    def test_live_readiness_failure_is_not_suppressed(self):
        self.invoke("migrated", fail="business_readiness_check")
