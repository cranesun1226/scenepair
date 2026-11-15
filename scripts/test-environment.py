"""Check actual Compose interpolation and local env updates using synthetic values only."""

import ast
import importlib.util
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from check_environment import check_environment

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location("sync_env", ROOT / "scripts/sync-env.py")
SYNC = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SYNC)


class LocalEnvironmentTests(unittest.TestCase):
    def test_sync_preserves_credentials_flags_and_multiline_values_and_is_idempotent(
        self,
    ):
        with tempfile.TemporaryDirectory() as folder:
            target, example = Path(folder) / ".env", Path(folder) / ".env.example"
            original = 'API_KEY="synthetic-$-credential"\nENABLED=True\nCUSTOM="line one\nFAKE_KEY=part of a value\nline three"\n'
            target.write_text(original)
            example.write_text("API_KEY=\nENABLED=False\nNEW_KEY=\nNEW_FLAG=False\n")
            added, removed, backup = SYNC.synchronize(example, target)
            self.assertEqual(added, ["NEW_FLAG", "NEW_KEY"])
            self.assertEqual(removed, [])
            self.assertEqual(backup.read_text(), original)
            self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)
            self.assertTrue(target.read_text().startswith(original))
            saved = target.read_bytes()
            self.assertEqual(SYNC.synchronize(example, target), ([], [], None))
            self.assertEqual(target.read_bytes(), saved)

    def test_legacy_removal_is_explicit_and_backed_up_without_removing_unknown_settings(
        self,
    ):
        with tempfile.TemporaryDirectory() as folder:
            target, example = Path(folder) / ".env", Path(folder) / ".env.example"
            original = 'GOOGLE_CREDENTIALS_JSON="line one\nAPI_KEY=inside retired value\nline three"\nKEEP_CUSTOM=keep\n'
            target.write_text(original)
            example.write_text("KEEP_CUSTOM=\n")
            self.assertEqual(SYNC.synchronize(example, target), ([], [], None))
            _, removed, backup = SYNC.synchronize(example, target, retire_legacy=True)
            self.assertEqual(removed, ["GOOGLE_CREDENTIALS_JSON"])
            self.assertEqual(backup.read_text(), original)
            self.assertEqual(target.read_text(), "KEEP_CUSTOM=keep\n")

    def test_invalid_input_does_not_overwrite_or_print_credentials(self):
        with tempfile.TemporaryDirectory() as folder:
            target, example = Path(folder) / ".env", Path(folder) / ".env.example"
            example.write_text("API_KEY=\n")
            for original in [
                "API_KEY=synthetic-private\nAPI_KEY=another\n",
                'API_KEY="synthetic-private\n',
            ]:
                target.write_text(original)
                with self.assertRaises(ValueError) as caught:
                    SYNC.synchronize(example, target)
                self.assertNotIn("synthetic-private", str(caught.exception))
                self.assertEqual(target.read_text(), original)

    def test_initial_creation_uses_example_and_private_permissions(self):
        with tempfile.TemporaryDirectory() as folder:
            target, example = Path(folder) / ".env", Path(folder) / ".env.example"
            example.write_text("API_KEY=\nENABLED=False\n")
            added, _, backup = SYNC.synchronize(example, target)
            self.assertEqual(added, ["API_KEY", "ENABLED"])
            self.assertIsNone(backup)
            self.assertEqual(target.read_text(), example.read_text())
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)


@unittest.skipUnless(shutil.which("docker"), "Docker Compose CLI is required")
class ComposeEnvironmentTests(unittest.TestCase):
    def render(self, filename, overrides=None, overlays=()):
        values = {
            "SITE_HOST": "app.example.test",
            "INFLUENCER_HOST": "creator.example.test",
            "ADVERTISER_HOST": "business.example.test",
            "ACME_EMAIL": "qa@example.test",
            "RELEASE_TAG": "a" * 40,
            "DEPLOY_SLOT": "blue",
            "DEPLOY_PROJECT": "synthetic",
            "PRODUCTION_NETWORK": "synthetic-network",
            "BACKEND_HOST": "django-blue",
            "FRONTEND_HOST": "next-blue",
            "GATEWAY_HOST": "gateway-blue",
            "POSTGRES_PASSWORD": "synthetic-db-secret",
            "DJANGO_SECRET_KEY": "synthetic-django-secret",
            "ADMIN_MFA_ENCRYPTION_KEY": "synthetic-mfa-key",
            "SENTRY_AUTH_TOKEN": "synthetic-build-secret",
            "UNRELATED_API_SECRET": "synthetic-unrelated-secret",
            "VIDEO_REVIEW_ENABLED": "True",
            "VIDEO_REVIEW_MODEL": "gpt-6-luna",
            "VIDEO_REVIEW_TRANSCRIPTION_MODEL": "whisper-1",
            "VIDEO_REVIEW_OPENAI_API_KEY": "synthetic-review-key",
            "RESEARCH_OPENAI_API_KEY": "synthetic-collector-key",
            "ADVERTISER_AUTOMATIC_ENABLED": "true",
            "YOUTUBE_API_KEY": "synthetic-youtube-key",
            "ADVERTISER_RESEARCH_TOKEN": "synthetic-intake-token",
            "RESEARCH_ANALYSIS_CONCURRENCY": "12",
            "RESEARCH_BATCH_ENABLED": "true",
            "RESEARCH_BATCH_SIZE": "2400",
            "RESEARCH_YOUTUBE_DAILY_SEARCH_CALLS": "42",
            "RESEARCH_YOUTUBE_DAILY_OTHER_CALLS": "1200",
            "RESEARCH_YOUTUBE_DAILY_COMMENT_CALLS": "220",
            "DB_POOL_MAX_SIZE": "6",
            "E2E_BUILD_CACHE_VOLUME": "synthetic-e2e-cache",
            **(overrides or {}),
        }
        with tempfile.TemporaryDirectory() as folder:
            env_file = Path(folder) / "synthetic.env"
            values["DEPLOY_ENV_FILE"] = str(env_file)
            env_file.write_text(
                "".join(f"{name}={value}\n" for name, value in values.items())
            )
            result = subprocess.run(
                [
                    "docker",
                    "compose",
                    "--env-file",
                    str(env_file),
                    "-f",
                    str(ROOT / filename),
                    *[arg for name in overlays for arg in ("-f", str(ROOT / name))],
                    "--profile",
                    "*",
                    "config",
                    "--format",
                    "json",
                ],
                cwd=ROOT,
                env=check_environment(),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout), values

    def test_local_public_beta_reaches_web_and_api_but_not_tools(self):
        for value in ("true", "false"):
            with self.subTest(value=value):
                config, _ = self.render(
                    "docker-compose.yml", {"PUBLIC_BETA_ENABLED": value}
                )
                services = config["services"]
                for service in ("django", "next"):
                    self.assertEqual(
                        services[service]["environment"]["PUBLIC_BETA_ENABLED"], value
                    )
                for service in ("django-check", "next-check"):
                    self.assertEqual(
                        services[service]["environment"]["PUBLIC_BETA_ENABLED"], "False"
                    )

    def test_collector_controls_and_keys_reach_only_their_intended_services(self):
        for filename in ("docker-compose.yml", "compose.release.yml"):
            with self.subTest(filename=filename):
                config, values = self.render(filename)
                services = config["services"]
                collector = services["advertiser-collector"]["environment"]
                backend = services["django"]["environment"]
                if filename == "compose.release.yml":
                    self.assertEqual(collector["ADVERTISER_AUTOMATIC_ENABLED"], "true")
                for name in (
                    "RESEARCH_ANALYSIS_CONCURRENCY",
                    "RESEARCH_BATCH_ENABLED",
                    "RESEARCH_BATCH_SIZE",
                    "RESEARCH_YOUTUBE_DAILY_SEARCH_CALLS",
                    "RESEARCH_YOUTUBE_DAILY_OTHER_CALLS",
                    "RESEARCH_YOUTUBE_DAILY_COMMENT_CALLS",
                    "RESEARCH_OPENAI_API_KEY",
                    "YOUTUBE_API_KEY",
                ):
                    self.assertEqual(collector[name], values[name], name)
                self.assertEqual(
                    collector["RESEARCH_API_TOKEN"], values["ADVERTISER_RESEARCH_TOKEN"]
                )
                self.assertEqual(
                    backend["VIDEO_REVIEW_OPENAI_API_KEY"],
                    values["VIDEO_REVIEW_OPENAI_API_KEY"],
                )
                for name in ("VIDEO_REVIEW_MODEL", "VIDEO_REVIEW_TRANSCRIPTION_MODEL"):
                    self.assertEqual(backend[name], values[name])
                    self.assertEqual(services["matching-worker"]["environment"][name], values[name])
                    self.assertNotIn(name, services["next"]["environment"])
                self.assertEqual(backend["DB_POOL_MAX_SIZE"], "6")
                for name in (
                    "DJANGO_SECRET_KEY",
                    "VIDEO_REVIEW_OPENAI_API_KEY",
                    "GOOGLE_CLIENT_SECRET",
                    "TOSS_SECRET_KEY",
                ):
                    self.assertNotIn(name, collector)
                for service in ("django", "matching-worker", "youtube-worker", "next"):
                    env = services[service]["environment"]
                    for name in (
                        "RESEARCH_OPENAI_API_KEY",
                        "YOUTUBE_API_KEY",
                        "UNRELATED_API_SECRET",
                    ):
                        self.assertNotIn(name, env, service + "/" + name)
                self.assertNotIn(
                    "VIDEO_REVIEW_OPENAI_API_KEY", services["next"]["environment"]
                )
                self.assertEqual(
                    services["youtube-worker"]["environment"][
                        "VIDEO_REVIEW_OPENAI_API_KEY"
                    ],
                    "",
                )

    def test_matching_worker_decoding_cannot_starve_the_web_tier_or_database(self):
        for filename in ("docker-compose.yml", "compose.release.yml"):
            with self.subTest(filename=filename):
                config, values = self.render(filename)
                worker = config["services"]["matching-worker"]
                self.assertEqual(float(worker["cpus"]), 1.5)
                self.assertEqual(int(worker["mem_limit"]), 1536 * 1024**2)
                self.assertEqual(int(worker["pids_limit"]), 192)
                self.assertEqual(
                    worker["environment"]["VIDEO_REVIEW_STORAGE_LIMIT_BYTES"],
                    str(20 * 1024**3),
                )

    def test_collector_memory_limit_is_host_configurable(self):
        for limit, expected in (("768m", 768), ("1536m", 1536)):
            with self.subTest(limit=limit):
                config, _ = self.render(
                    "compose.release.yml", {"RESEARCH_COLLECTOR_MEMORY_LIMIT": limit}
                )
                collector = config["services"]["advertiser-collector"]
                self.assertEqual(int(collector["mem_limit"]), expected * 1024**2)
                self.assertNotIn("RESEARCH_COLLECTOR_MEMORY_LIMIT", collector["environment"])

    def test_collector_cpu_budget_is_host_configurable_without_changing_api_budgets(self):
        default, _ = self.render("compose.release.yml")
        tuned, _ = self.render(
            "compose.release.yml", {"RESEARCH_COLLECTOR_CPU_LIMIT": "0.20"}
        )
        original = default["services"]["advertiser-collector"]
        collector = tuned["services"]["advertiser-collector"]
        self.assertEqual(float(original["cpus"]), 0.75)
        self.assertEqual(float(collector["cpus"]), 0.20)
        self.assertEqual(collector["environment"], original["environment"])
        self.assertEqual(collector["volumes"], original["volumes"])

    def test_release_explicitly_forwards_every_backend_setting(self):
        config, _ = self.render("compose.release.yml")
        expected = {"DATABASE_URL", "WEB_CONCURRENCY"}
        for node in ast.walk(
            ast.parse((ROOT / "ptr_django/config/settings.py").read_text())
        ):
            if not isinstance(node, ast.Call) or not node.args:
                continue
            func = node.func
            is_env = (
                isinstance(func, ast.Name)
                and func.id == "env"
                or (
                    isinstance(func, ast.Attribute)
                    and isinstance(func.value, ast.Name)
                    and func.value.id == "env"
                )
            )
            if (
                is_env
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
            ):
                expected.add(node.args[0].value)
        self.assertFalse(expected - set(config["services"]["django"]["environment"]))

    def test_local_tool_services_cannot_use_review_or_backend_credentials(self):
        config, _ = self.render("docker-compose.yml")
        services = config["services"]
        self.assertEqual(
            services["django-check"]["environment"]["VIDEO_REVIEW_OPENAI_API_KEY"], ""
        )
        self.assertEqual(
            services["django-check"]["environment"]["VIDEO_REVIEW_ENABLED"], "False"
        )
        self.assertFalse(services["advertiser-check"].get("environment"))
        config, _ = self.render("docker-compose.yml", overlays=("compose.e2e.yml",))
        self.assertEqual(
            config["services"]["django"]["environment"]["VIDEO_REVIEW_OPENAI_API_KEY"],
            "",
        )
        self.assertEqual(
            config["services"]["django"]["environment"]["VIDEO_REVIEW_ENABLED"], "False"
        )


if __name__ == "__main__":
    unittest.main()
