"""Keep small changes focused while retaining executable and schema inputs."""

import subprocess
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from validation_policy import backend_tests, choose, plan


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
    def test_each_area_stays_independent_and_runtime_suites_are_opt_in(self):
        for path, expected in (
            ("AGENTS.md", "docs"),
            ("ptr_nextjs/src/lib/auth-config.ts", "frontend"),
            ("ptr_django/accounts/views.py", "backend"),
            ("ptr_django/billing/services.py", "backend"),
            ("ptr_django/matching/workspace_api.py", "backend"),
            ("ptr_django/automation/collector/server_worker.py", "automation"),
            ("deploy/ops/host.py", "operations"),
            ("scripts/production", "tools"),
            ("scripts/check", "tools"),
            ("scripts/test-e2e", "frontend"),
            ("compose.release.yml", "mixed"),
            ("unclassified/source.rs", "full"),
        ):
            with self.subTest(path=path):
                self.assertEqual(choose([path])[:2], (expected, "none"))

    def test_schema_change_includes_migration_regressions_without_unrelated_suites(
        self,
    ):
        with repository({"README.md": "baseline"}) as (root, base):
            path = root / "ptr_django/matching/models.py"
            path.parent.mkdir(parents=True)
            path.write_text("VALUE = 1\n")
            selected = plan(root, base)
            self.assertTrue(selected["schema_changed"])
            self.assertEqual(
                selected["commands"],
                [
                    [
                        "scripts/check",
                        "backend",
                        "--include-migrations",
                        "--schema",
                        "--files",
                        "matching/models.py",
                    ]
                ],
            )
            self.assertFalse(selected["e2e"])

    def test_changed_test_module_and_imported_fixture_have_different_scopes(self):
        with repository({"README.md": "baseline"}) as (root, base):
            path = root / "ptr_django/matching/tests_contract.py"
            path.parent.mkdir(parents=True)
            path.write_text(
                "class ContractTests(TransactionTestCase):\n    def test_contract(self): pass\n"
            )
            self.assertEqual(
                plan(root, base)["commands"][0][:3],
                ["scripts/check", "backend", "matching.tests_contract"],
            )
            consumer = root / "ptr_django/accounts/tests_fixture.py"
            consumer.parent.mkdir()
            consumer.write_text("from matching.tests_contract import ContractTests\n")
            self.assertEqual(
                plan(root, base)["commands"][0][:3],
                ["scripts/check", "backend", "accounts.tests_fixture"],
            )

    def test_related_modules_include_transitive_cross_app_and_http_consumers(self):
        files = {
            "ptr_django/matching/search.py": "VALUE = 1\n",
            "ptr_django/matching/home.py": "from .search import VALUE\ndef home(request): return VALUE\n",
            "ptr_django/matching/urls.py": 'from django.urls import path\nfrom .home import home\nurlpatterns = [path("home/", home), path("offers/<uuid:offer_id>/", home, name="offer-detail")]\n',
            "ptr_django/matching/tests_home.py": 'def test_home(client): client.get("/api/matching/home/?q=test")\n',
            "ptr_django/billing/tests_home_fixture.py": "from matching.tests_home import test_home\n",
            "ptr_django/matching/tests_detail.py": 'def test_detail(client, offer): client.get(f"/api/matching/offers/{offer.pk}/")\n',
            "ptr_django/matching/tests_named.py": 'def test_detail(): reverse("offer-detail")\n',
            "ptr_django/creators/tests_search.py": "from matching.search import VALUE\ndef test_search(): assert VALUE\n",
            "ptr_django/matching/tests_rooms.py": 'def test_room(client, offer): client.get(f"/api/matching/offers/{offer.pk}/room/")\n',
        }
        with repository(files) as (root, _):
            self.assertEqual(
                backend_tests(root, ["ptr_django/matching/search.py"]),
                [
                    "billing.tests_home_fixture",
                    "creators.tests_search",
                    "matching.tests_detail",
                    "matching.tests_home",
                    "matching.tests_named",
                ],
            )

    def test_model_method_dependencies_are_retained_and_unknown_input_falls_back(self):
        files = {
            "ptr_django/matching/helper.py": "VALUE = 1\n",
            "ptr_django/matching/models.py": "from .helper import VALUE\n",
            "ptr_django/matching/tests_models.py": "from .models import VALUE\ndef test_model(): assert VALUE\n",
        }
        with repository(files) as (root, _):
            self.assertEqual(
                backend_tests(root, ["ptr_django/matching/helper.py"]),
                ["matching.tests_models"],
            )
            (root / "ptr_django/matching/models.py").write_text("invalid (\n")
            self.assertEqual(backend_tests(root, ["ptr_django/matching/helper.py"]), [])

    def test_mixed_change_targets_files_and_tool_regression(self):
        with repository({"README.md": "baseline"}) as (root, base):
            for name, content in {
                "ptr_django/matching/constants.py": "VALUE = 1\n",
                "ptr_nextjs/src/components/landing.tsx": "export const value = 1;",
                "scripts/check": "#!/usr/bin/env python3\nprint(1)\n",
            }.items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content)
            self.assertEqual(
                plan(root, base)["commands"],
                [
                    [
                        "scripts/check",
                        "backend",
                        "matching",
                        "--files",
                        "matching/constants.py",
                    ],
                    [
                        "scripts/check",
                        "frontend-fast",
                        "--files",
                        "src/components/landing.tsx",
                    ],
                    ["scripts/check", "tools", "test-check-tools.py"],
                ],
            )

    def test_deleted_browser_spec_never_selects_a_missing_test(self):
        name = "ptr_nextjs/e2e/deleted.spec.ts"
        with repository({name: 'test("old", () => {});'}) as (root, base):
            (root / name).unlink()
            selected = plan(root, base)
            self.assertFalse(selected["e2e"])
            self.assertEqual(selected["e2e_specs"], [])

    def test_shared_browser_harness_suggests_one_flow_and_never_runs_all_by_default(
        self,
    ):
        with repository({"README.md": "baseline"}) as (root, base):
            path = root / "ptr_nextjs/playwright.config.ts"
            path.parent.mkdir(parents=True)
            path.write_text("export default {};\n")
            selected = plan(root, base)
            self.assertFalse(selected["e2e"])
            self.assertEqual(selected["e2e_specs"], ["core-flow.spec.ts"])

    def test_contract_source_checks_the_generated_copy_without_full_regression(self):
        with repository({"README.md": "baseline"}) as (root, base):
            path = root / "ptr_django/compliance/content.json"
            path.parent.mkdir(parents=True)
            path.write_text("{}")
            selected = plan(root, base)
            self.assertEqual(
                selected["commands"][0],
                ["python3", "scripts/sync-legal-content", "--check"],
            )
            self.assertEqual(selected["check"], "backend")
            self.assertEqual(selected["smoke"], "none")

    def test_branch_dirty_rename_untracked_and_invalid_base(self):
        with repository(
            {"ptr_django/matching/models.py": "VALUE = 1\n", ".gitignore": ".env\n"}
        ) as (root, base):
            path = root / "ptr_django/matching/models.py"
            path.rename(path.with_name("ordinary.py"))
            (root / ".env").write_text("SECRET=not-a-check-input\n")
            (root / "AGENTS.md").write_text("docs")
            selected = plan(root, base)
            self.assertTrue(selected["schema_changed"])
            self.assertTrue(selected["source"]["dirty"])
            self.assertNotIn(".env", selected["effective_paths"])
            self.assertIn(
                "ptr_django/matching/ordinary.py", selected["effective_paths"]
            )
            with self.assertRaises(ValueError):
                plan(root, "--unsafe-ref")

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
                self.assertNotEqual(plan(root, base)["check"], "docs")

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
                self.assertNotEqual(plan(root, base)["check"], "docs")
        with repository({"README.md": "baseline"}) as (root, base):
            source = root / "ptr_django/accounts/views.py"
            source.parent.mkdir(parents=True)
            source.write_text("# Only a comment, but a new module\n")
            self.assertNotEqual(plan(root, base)["check"], "docs")
        with repository({"ptr_django/accounts/views.py": "VALUE = 1\n"}) as (
            root,
            base,
        ):
            (root / "ptr_django/accounts/views.py").chmod(0o755)
            self.assertNotEqual(plan(root, base)["check"], "docs")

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
                self.assertNotEqual(plan(root, base)["check"], "docs")


if __name__ == "__main__":
    unittest.main()
