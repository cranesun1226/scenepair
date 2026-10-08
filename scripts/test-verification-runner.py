"""The combined runner must fail closed and propagate the frozen comparison SHA."""

import contextlib
import io
import json
import os
import runpy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parent.parent


class VerificationRunnerTests(unittest.TestCase):
    def invoke(
        self, *, fail_check=False, runtime_config=False, docs=False, missing=False
    ):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "scripts").mkdir()
            log = root / "calls.jsonl"
            for name in ("check", "test-production", "test-e2e"):
                path = root / "scripts" / name
                path.write_text(
                    "#!/usr/bin/env python3\n"
                    "import json, os, sys\n"
                    f"with open({str(log)!r}, 'a') as output:\n"
                    "    output.write(json.dumps(sys.argv) + '\\n')\n"
                    f"with open({str(root / 'options.json')!r}, 'w') as output:\n"
                    "    json.dump({key: os.environ.get(key) for key in ('PLAYWRIGHT_BROWSERS_PATH', 'CHECK_TEST_PROCESSES', 'SMOKE_HTTPS_PORT', 'TOSS_SECRET_KEY')}, output)\n"
                    f"sys.exit({7 if fail_check and name == 'check' else 0})\n"
                )
                path.chmod(0o755)
            if missing:
                (root / "scripts/check").unlink()
            main = runpy.run_path(str(ROOT / "scripts/verify-release"))["main"]
            selected = {
                "base": "a" * 40,
                "source": {"dirty": False},
                "check": "docs" if docs else "frontend",
                "smoke": "none" if docs else "release",
                "commands": [["scripts/check", "frontend-fast"]],
                "e2e": not docs,
            }
            evidence = Mock()
            evidence.finish.side_effect = lambda result: result
            args = ["verify-release", "--base", "a" * 40]
            if runtime_config:
                args.append("--runtime-config")
            with (
                patch.dict(
                    main.__globals__,
                    ROOT=root,
                    plan=Mock(return_value=selected),
                    CheckEvidence=Mock(return_value=evidence),
                ),
                patch.dict(
                    os.environ,
                    PORTURUN_TEST_LOCK_HELD="1",
                    PORTURUN_TEST_LOCK_SCOPE="global",
                    PORTURUN_TEST_LOCK_FDS="",
                    PLAYWRIGHT_BROWSERS_PATH="/tmp/synthetic-browsers",
                    CHECK_TEST_PROCESSES="2",
                    SMOKE_HTTPS_PORT="19999",
                    TOSS_SECRET_KEY="synthetic-private-token",
                ),
                patch("sys.argv", args),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                result = main()
            calls = (
                [json.loads(line) for line in log.read_text().splitlines()]
                if log.exists()
                else []
            )
            evidence.observed_env = (
                json.loads((root / "options.json").read_text())
                if (root / "options.json").exists()
                else {}
            )
            return result, calls, evidence

    def test_failed_check_prevents_smoke_and_browser_execution(self):
        result, calls, evidence = self.invoke(fail_check=True)
        self.assertEqual(result, 7)
        self.assertEqual(len(calls), 1)
        evidence.finish.assert_called_once_with(7)

    def test_missing_executable_records_failure_without_running_smoke(self):
        result, calls, evidence = self.invoke(missing=True)
        self.assertEqual(result, 1)
        self.assertEqual(calls, [])
        evidence.finish.assert_called_once_with(1)

    def test_success_runs_once_with_the_frozen_base_then_browser(self):
        result, calls, _ = self.invoke()
        self.assertEqual(result, 0)
        self.assertEqual(
            [Path(call[0]).name for call in calls],
            ["check", "test-production", "test-e2e"],
        )
        self.assertEqual(calls[1][1:], ["--base", "a" * 40])
        self.assertIn("core-flow.spec.ts", calls[2])

    def test_runtime_changes_require_full_checks_and_reach_smoke(self):
        result, calls, _ = self.invoke(runtime_config=True)
        self.assertEqual(result, 0)
        self.assertEqual(calls[0][1:], ["full", "--build-in-smoke"])
        self.assertIn("--runtime-config", calls[1])

    def test_supported_non_secret_options_survive_without_service_credentials(self):
        result, _, evidence = self.invoke()
        self.assertEqual(result, 0)
        self.assertEqual(
            evidence.observed_env,
            {
                "PLAYWRIGHT_BROWSERS_PATH": "/tmp/synthetic-browsers",
                "CHECK_TEST_PROCESSES": "2",
                "SMOKE_HTTPS_PORT": "19999",
                "TOSS_SECRET_KEY": None,
            },
        )

    def test_docs_do_not_run_service_or_browser(self):
        result, calls, _ = self.invoke(docs=True)
        self.assertEqual(result, 0)
        self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()
