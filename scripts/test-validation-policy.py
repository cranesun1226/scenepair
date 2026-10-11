"""Ensure routine releases cannot silently skip compatibility boundaries."""

import subprocess
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from validation_policy import choose, plan


@contextmanager
def repository(files):
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        for name, content in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        for args in (
            ("init", "-q"),
            ("config", "user.name", "Synthetic"),
            ("config", "user.email", "synthetic@example.test"),
            ("add", "."),
            ("commit", "-qm", "baseline"),
        ):
            subprocess.check_call(["git", *args], cwd=root)
        base = (
            subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root)
            .decode()
            .strip()
        )
        yield root, base


class ValidationPolicyTests(unittest.TestCase):
    def test_docs_and_collector_do_not_force_a_web_release(self):
        self.assertEqual(choose(["AGENTS.md", "README.md"])[:2], ("docs", "none"))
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
            ("tools", "none"),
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
                self.assertEqual(choose([path, "README.md"])[1], "full")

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
            choose(["ptr_django/automation/collection.py", "unclassified/source.rs"])[
                1
            ],
            "full",
        )
        self.assertEqual(
            choose(["ptr_django/matching/tests_business_auth.py"])[0], "backend"
        )

    def test_test_files_do_not_inherit_runtime_auth_risk(self):
        self.assertEqual(choose(["ptr_django/accounts/test_entry.py"])[1], "none")

    def test_comments_in_protected_python_typescript_and_css_do_not_launch_runtime(
        self,
    ):
        try:
            subprocess.check_output(
                [
                    "node",
                    str(
                        Path(__file__).resolve().parent.parent
                        / "ptr_nextjs/scripts/source-impact.mjs"
                    ),
                ],
                input=b"[]",
                stderr=subprocess.DEVNULL,
            )
        except (OSError, subprocess.SubprocessError):
            self.skipTest(
                "Web parser dependencies are unavailable; fallback is tested separately"
            )
        files = {
            "ptr_django/accounts/views.py": "# access policy\ndef access(request):\n    return request.user.is_authenticated\n",
            "ptr_nextjs/src/lib/auth-config.ts": "// Session policy\nexport const access = (value: boolean) => value;\n",
            "ptr_nextjs/src/app/global.css": "/* Layout */\n.box { color: red; }\n",
        }
        with repository(files) as (root, base):
            for name, content in files.items():
                (root / name).write_text(content.split("\n", 1)[1])
            selected = plan(root, base)
            self.assertEqual((selected["check"], selected["smoke"]), ("docs", "none"))
            self.assertFalse(selected["e2e"])
            self.assertEqual(selected["unchanged_source_paths"], sorted(files))

    def test_python_comments_do_not_require_frontend_parsers(self):
        name = "ptr_django/accounts/views.py"
        with repository({name: "# Before\nVALUE = 1\n"}) as (root, base):
            (root / name).write_text("# After\nVALUE = 1\n")
            self.assertEqual(plan(root, base)["smoke"], "none")

    def test_literals_operators_declaration_kinds_and_automatic_semicolons_are_code(
        self,
    ):
        cases = [
            ("export const n = 1;", "export let n = 1;"),
            ("export const n = !value;", "export const n = ~value;"),
            ('export const n = "// old";', 'export const n = "// new";'),
            ("export const n = /a+/;", "export const n = /b+/;"),
            (
                "export function n() { return value; }",
                "export function n() { return\nvalue; }",
            ),
            ("export const n = <p>Old</p>;", "export const n = <p>New</p>;"),
        ]
        name = "ptr_nextjs/src/lib/auth-config.tsx"
        for before, after in cases:
            with (
                self.subTest(before=before),
                repository({name: before}) as (root, base),
            ):
                (root / name).write_text(after)
                self.assertEqual(plan(root, base)["smoke"], "full")

    def test_directives_new_deleted_executable_and_invalid_sources_keep_checks(self):
        cases = [
            (
                "ptr_django/accounts/views.py",
                "# noqa\nVALUE = 1\n",
                "# noqa: F401\nVALUE = 1\n",
            ),
            (
                "ptr_nextjs/src/lib/auth-config.ts",
                "// @ts-expect-error\nexport const v = 1;",
                "export const v = 1;",
            ),
            (
                "ptr_nextjs/src/lib/auth-config.ts",
                "// eslint-disable-next-line\nexport const v = 1;\nexport const w = 2;",
                "export const v = 1;\n// eslint-disable-next-line\nexport const w = 2;",
            ),
            (
                "ptr_django/accounts/views.py",
                "VALUE = 1  # noqa\nOTHER = 2\n",
                "VALUE = 1\nOTHER = 2  # noqa\n",
            ),
            (
                "ptr_nextjs/src/lib/auth-config.ts",
                "export const v = /*#__PURE__*/ factory();",
                "export const v = factory();",
            ),
            (
                "ptr_nextjs/src/lib/auth-config.ts",
                "export const v = 1;",
                "export const v = ;",
            ),
            ("ptr_django/accounts/views.py", "VALUE = 1\n", None),
        ]
        for name, before, after in cases:
            with (
                self.subTest(name=name, after=after),
                repository({name: before}) as (root, base),
            ):
                if after is None:
                    (root / name).unlink()
                else:
                    (root / name).write_text(after)
                self.assertEqual(plan(root, base)["smoke"], "full")
        with repository({"README.md": "baseline"}) as (root, base):
            source = root / "ptr_django/accounts/views.py"
            source.parent.mkdir(parents=True)
            source.write_text("# Only a comment, but a new module\n")
            self.assertEqual(plan(root, base)["smoke"], "full")
        with repository({"ptr_django/accounts/views.py": "VALUE = 1\n"}) as (
            root,
            base,
        ):
            (root / "ptr_django/accounts/views.py").chmod(0o755)
            self.assertEqual(plan(root, base)["smoke"], "full")

    def test_parser_unavailability_cannot_claim_comment_only(self):
        name = "ptr_nextjs/src/lib/auth-config.ts"
        with repository({name: "// before\nexport const n = 1;"}) as (root, base):
            (root / name).write_text("// after\nexport const n = 1;")
            actual = subprocess.check_output

            def without_node(command, **options):
                if command[0] == "node":
                    raise FileNotFoundError
                return actual(command, **options)

            with patch(
                "validation_policy.subprocess.check_output", side_effect=without_node
            ):
                self.assertEqual(plan(root, base)["smoke"], "full")

    def test_unit_and_browser_inputs_do_not_require_production_smoke(self):
        self.assertEqual(
            choose(["ptr_nextjs/tests/search.test.mjs"])[:2], ("frontend", "none")
        )
        self.assertEqual(choose(["scripts/test-e2e"])[:2], ("frontend", "none"))
        self.assertEqual(
            choose(["deploy/ops/tests/test_ops.py"])[:2], ("operations", "none")
        )
        with repository({"README.md": "baseline"}) as (root, base):
            source = root / "ptr_nextjs/e2e/chat-stage-b.spec.ts"
            source.parent.mkdir(parents=True)
            source.write_text('test("new case", () => {});')
            selected = plan(root, base)
            self.assertEqual(selected["smoke"], "none")
            self.assertEqual(selected["e2e_specs"], ["chat-stage-b.spec.ts"])
            source.with_name("fixture.ts").write_text("export const value = 1;")
            self.assertEqual(plan(root, base)["e2e_specs"], [])
        self.assertEqual(
            choose(["ptr_nextjs/src/components/landing.tsx", "scripts/test-e2e"])[:2],
            ("frontend", "release"),
        )
        with repository({"README.md": "baseline"}) as (root, base):
            source = root / "ptr_nextjs/e2e/README.md"
            source.parent.mkdir(parents=True)
            source.write_text("Browser instructions")
            self.assertFalse(plan(root, base)["e2e"])

    def test_mixed_changes_select_each_affected_suite_without_unrelated_tools(self):
        with repository({"README.md": "baseline"}) as (root, base):
            for name in (
                "ptr_django/matching/constants.py",
                "ptr_nextjs/src/components/landing.tsx",
            ):
                source = root / name
                source.parent.mkdir(parents=True)
                source.write_text(
                    "VALUE = 1\n" if name.endswith(".py") else "export const v = 1;"
                )
            selected = plan(root, base)
            self.assertEqual(
                selected["commands"],
                [
                    ["scripts/check", "backend", "matching", "--regular-only"],
                    ["scripts/check", "frontend-fast"],
                ],
            )
            self.assertEqual(selected["smoke"], "release")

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
