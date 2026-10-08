"""Ensure routine releases cannot silently skip compatibility boundaries."""

import subprocess
import tempfile
import unittest
from pathlib import Path

from validation_policy import choose, plan


class ValidationPolicyTests(unittest.TestCase):
    def test_docs_and_collector_do_not_force_a_web_release(self):
        self.assertEqual(
            choose(["AGENTS.md", "docs/development.md"])[:2], ("docs", "none")
        )
        self.assertEqual(
            choose(["ptr_django/automation/collector/server_worker.py"])[:2],
            ("automation", "none"),
        )

    def test_routine_frontend_and_test_harness_use_previous_version_smoke(self):
        self.assertEqual(
            choose(["ptr_nextjs/src/components/landing.tsx"])[:2],
            ("frontend", "release"),
        )
        self.assertEqual(
            choose(
                ["scripts/test-lock.py", "scripts/test-check-tools.py", "AGENTS.md"]
            )[:2],
            ("full", "release"),
        )

    def test_sensitive_boundaries_and_unknown_files_use_extended_checks(self):
        for path in [
            "ptr_django/matching/migrations/0999_schema.py",
            "ptr_django/accounts/views.py",
            "ptr_django/config/admin_mixins.py",
            "ptr_django/config/admin_route.py",
            "ptr_django/config/urls.py",
            "ptr_django/matching/middleware.py",
            "ptr_django/config/surfaces.py",
            "ptr_django/matching/workspace_api.py",
            "ptr_django/matching/views.py",
            "ptr_django/billing/services.py",
            "ptr_django/matching/models.py",
            "ptr_nextjs/src/lib/auth-config.ts",
            "ptr_nextjs/src/app/api/session/route.ts",
            "compose.release.yml",
            "scripts/production",
            "scripts/test-production",
            "unclassified/source.rs",
        ]:
            with self.subTest(path=path):
                self.assertEqual(choose([path, "docs/development.md"])[1], "full")

    def test_general_backend_does_not_run_unrelated_frontend_suites(self):
        self.assertEqual(
            choose(["ptr_django/config/performance.py"])[:2], ("backend", "release")
        )

    def test_unknown_files_cannot_be_downgraded_by_an_automation_change(self):
        self.assertEqual(
            choose(
                [
                    "ptr_django/automation/collector/server_worker.py",
                    "unclassified/source.rs",
                ]
            )[1],
            "full",
        )
        self.assertEqual(
            choose(
                ["ptr_django/automation/research_defaults.py", "unclassified/source.rs"]
            )[1],
            "full",
        )
        self.assertEqual(
            choose(["ptr_django/matching/tests_business_auth.py"])[0], "backend"
        )

    def test_test_files_do_not_inherit_runtime_auth_risk(self):
        self.assertEqual(choose(["ptr_django/accounts/test_entry.py"])[1], "release")

    def test_ordinary_app_changes_select_only_that_app_and_shared_config_keeps_all(
        self,
    ):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            def git(*args):
                return (
                    subprocess.check_output(["git", *args], cwd=root).decode().strip()
                )

            git("init", "-q")
            git("config", "user.name", "Synthetic")
            git("config", "user.email", "synthetic@example.test")
            source = root / "ptr_django/matching/constants.py"
            source.parent.mkdir(parents=True)
            source.write_text("VALUE = 1\n")
            git("add", ".")
            git("commit", "-qm", "baseline")
            base = git("rev-parse", "HEAD")
            source.write_text("VALUE = 2\n")
            self.assertEqual(
                plan(root, base)["commands"],
                [["scripts/check", "backend", "matching", "--regular-only"]],
            )
            source.write_text("with transaction.atomic():\n    VALUE = 2\n")
            self.assertEqual(plan(root, base)["smoke"], "full")
            source.write_text("VALUE = 2\n")
            worker = root / "ptr_django/matching/management/commands/matching_worker.py"
            worker.parent.mkdir(parents=True)
            worker.write_text("VALUE = 1\n")
            self.assertEqual(
                plan(root, base)["commands"], [["scripts/check", "backend"]]
            )
            worker.unlink()
            shared = root / "ptr_django/config/performance.py"
            shared.parent.mkdir()
            shared.write_text("VALUE = 1\n")
            self.assertEqual(
                plan(root, base)["commands"], [["scripts/check", "backend"]]
            )

    def test_test_only_change_runs_the_changed_module_including_transactions(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            def git(*args):
                return (
                    subprocess.check_output(["git", *args], cwd=root).decode().strip()
                )

            git("init", "-q")
            git("config", "user.name", "Synthetic")
            git("config", "user.email", "synthetic@example.test")
            source = root / "ptr_django/matching/tests_contract.py"
            source.parent.mkdir(parents=True)
            source.write_text(
                "class ContractTests(TransactionTestCase):\n    def test_contract(self): pass\n"
            )
            git("add", ".")
            git("commit", "-qm", "baseline")
            base = git("rev-parse", "HEAD")
            source.write_text(source.read_text() + "    def test_extra(self): pass\n")
            self.assertEqual(
                plan(root, base)["commands"],
                [["scripts/check", "backend", "matching.tests_contract"]],
            )
            source.write_text(
                "class ContractTests(IsolatedMigrationTests):\n"
                "    def test_contract(self): pass\n"
            )
            runtime = source.with_name("collaboration_state.py")
            runtime.write_text("VALUE = 1\n")
            self.assertEqual(
                plan(root, base)["commands"],
                [["scripts/check", "backend", "matching"]],
            )
            runtime.unlink()
            cross_app = root / "ptr_django/accounts/tests_fixture.py"
            cross_app.parent.mkdir()
            cross_app.write_text("from matching.tests_contract import ContractTests\n")
            self.assertEqual(
                plan(root, base)["commands"], [["scripts/check", "backend"]]
            )
            cross_app.unlink()
            consumer = source.with_name("tests_consumer.py")
            for imported in (
                "from matching.tests_contract import ContractTests",
                "from .tests_contract import ContractTests",
                "from matching import tests_contract",
                "import matching.tests_contract",
            ):
                with self.subTest(imported=imported):
                    consumer.write_text(
                        imported + "\nclass ConsumerTests(TestCase):\n"
                        "    def test_fixture(self): pass\n"
                    )
                    self.assertEqual(
                        plan(root, base)["commands"],
                        [["scripts/check", "backend"]],
                    )

    def test_new_or_removed_authorization_checks_cannot_hide_in_an_ordinary_module(
        self,
    ):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            def git(*args):
                return (
                    subprocess.check_output(["git", *args], cwd=root).decode().strip()
                )

            git("init", "-q")
            git("config", "user.name", "Synthetic")
            git("config", "user.email", "synthetic@example.test")
            source = root / "ptr_django/config/performance.py"
            source.parent.mkdir(parents=True)
            source.write_text("VALUE = 1\n")
            git("add", ".")
            git("commit", "-qm", "ordinary")
            base = git("rev-parse", "HEAD")
            source.write_text("VALUE = 2\n")
            self.assertEqual(plan(root, base)["check"], "backend")
            source.write_text(
                "def access(request): return request.user.is_authenticated\n"
            )
            self.assertEqual(plan(root, base)["smoke"], "full")
            git("add", ".")
            git("commit", "-qm", "access")
            protected = git("rev-parse", "HEAD")
            source.write_text("def access(request): return True\n")
            self.assertEqual(plan(root, protected)["smoke"], "full")

    def test_whole_branch_dirty_renames_and_untracked_inputs_are_included(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            def git(*args):
                return (
                    subprocess.check_output(["git", *args], cwd=root).decode().strip()
                )

            git("init", "-q")
            git("config", "user.name", "Synthetic")
            git("config", "user.email", "synthetic@example.test")
            (root / "ptr_django/matching").mkdir(parents=True)
            model = root / "ptr_django/matching/models.py"
            model.write_text("original")
            (root / ".gitignore").write_text(".env\n")
            git("add", ".")
            git("commit", "-qm", "baseline")
            base = git("rev-parse", "HEAD")
            model.rename(model.with_name("ordinary.py"))
            (root / ".env").write_text("secret")
            self.assertEqual(plan(root, base)["smoke"], "full")
            git("add", ".")
            git("commit", "-qm", "rename")
            (root / "AGENTS.md").write_text("docs")
            self.assertEqual(plan(root, base)["smoke"], "full")
            self.assertTrue(plan(root, base)["source"]["dirty"])
            with self.assertRaises(ValueError):
                plan(root, "--unsafe-ref")


if __name__ == "__main__":
    unittest.main()
