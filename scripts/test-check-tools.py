"""Check failure propagation, cleanup and credential isolation without Docker."""

import contextlib
import importlib.util
import io
import json
import os
import re
import runpy
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent


class TimingTests(unittest.TestCase):
    def test_cancellation_reaches_the_command_and_preserves_signal_exit_status(self):
        process = subprocess.Popen(
            [
                sys.executable,
                str(ROOT / "scripts/time-step"),
                "synthetic.cancel",
                sys.executable,
                "-c",
                "import time; print('ready', flush=True); time.sleep(30)",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env={
                key: value
                for key, value in os.environ.items()
                if key != "PORTURUN_TIMING_FILE"
            },
        )
        try:
            self.assertEqual(process.stdout.readline(), "ready\n")
            process.send_signal(signal.SIGTERM)
            _, error = process.communicate(timeout=3)
            self.assertEqual(process.returncode, 143, error)
            self.assertIn("exit=143", error)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()

    def test_failure_status_is_preserved_without_recording_arguments_or_secrets(self):
        with tempfile.TemporaryDirectory() as directory:
            metrics = Path(directory) / "timings.jsonl"
            result = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "scripts/time-step"),
                    "synthetic.failure",
                    sys.executable,
                    "-c",
                    "raise SystemExit(42)",
                    "private-argument",
                ],
                env={
                    **os.environ,
                    "PORTURUN_TIMING_FILE": str(metrics),
                    "API_TOKEN": "private-token",
                },
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 42)
            record = json.loads(metrics.read_text())
            self.assertEqual(record["exit"], 42)
            self.assertGreaterEqual(record["seconds"], 0)
            self.assertEqual(metrics.stat().st_mode & 0o777, 0o600)
            evidence = result.stdout + result.stderr + metrics.read_text()
            self.assertNotIn("private-argument", evidence)
            self.assertNotIn("private-token", evidence)



class EvidenceTests(unittest.TestCase):
    def test_source_changes_fail_closed_and_environment_secrets_are_not_saved(self):
        spec = importlib.util.spec_from_file_location("check_evidence", ROOT / "scripts/check_evidence.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repo = root / "repo"
            repo.mkdir()
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.name", "Synthetic"], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.email", "synthetic@example.test"], check=True)
            (repo / "source.py").write_text("original\n")
            (repo / ".gitignore").write_text(".env\n")
            (repo / ".env").write_text("API_TOKEN=private-token\n")
            subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-qm", "synthetic"], check=True)
            evidence = module.CheckEvidence(repo, root, "synthetic", {"API_TOKEN": "private-token"})
            self.assertEqual(evidence.finish(0), 0)
            document = json.loads(evidence.path.read_text())
            self.assertFalse(document["source"]["dirty"])
            self.assertEqual(evidence.path.stat().st_mode & 0o777, 0o600)
            self.assertNotIn("private-token", evidence.path.read_text())
            (repo / ".env").write_text("API_TOKEN=other-private-token\n")
            self.assertEqual(evidence.finish(0), 0)
            (repo / "source.py").write_text("modified\n")
            self.assertEqual(evidence.finish(0), 1)
            self.assertTrue(json.loads(evidence.path.read_text())["source_changed"])
            self.assertEqual(evidence.finish(42), 42)

class CheckIsolationTests(unittest.TestCase):
    def run_backend(self, context, processes=None, regular_only=False):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            docker = root / "docker"
            docker.write_text(
                f"#!{sys.executable}\n"
                + """
import json, os, pathlib, sys
with (pathlib.Path(os.environ["DOCKER_CONFIG"]) / "trace.jsonl").open("a") as output:
    output.write(json.dumps({"args": sys.argv[1:], "credential": "TOSS_SECRET_KEY" in os.environ}) + "\\n")
if os.environ["DOCKER_CONTEXT"] == "fail" and "regular" in sys.argv:
    raise SystemExit(42)
"""
            )
            docker.chmod(0o700)
            result = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "scripts/check"),
                    "backend",
                    "accounts.test_entry",
                    *(["--regular-only"] if regular_only else []),
                ],
                env={
                    **os.environ,
                    "PATH": str(root) + os.pathsep + os.environ["PATH"],
                    "DOCKER_CONFIG": str(root),
                    "DOCKER_CONTEXT": context,
                    # These commands use fake Docker only; no shared resources.
                    "PORTURUN_TEST_LOCK_HELD": "1",
                    "TOSS_SECRET_KEY": "private-token",
                    **({"CHECK_TEST_PROCESSES": processes} if processes else {}),
                },
                capture_output=True,
                text=True,
                check=False,
            )
            calls = [
                json.loads(line)
                for line in (root / "trace.jsonl").read_text().splitlines()
            ]
            # Remove only the metrics directory created by this synthetic check.
            match = re.search(
                r"Check metrics: (/tmp/porturun-check-[^\n]+)/timings.jsonl",
                result.stdout,
            )
            if match:
                metrics_dir = Path(match[1])
                for path in metrics_dir.iterdir():
                    path.unlink()
                metrics_dir.rmdir()
            return result, calls

    def test_serial_mode_runs_the_whole_suite_once(self):
        result, calls = self.run_backend("pass", "1")
        self.assertEqual(result.returncode, 0, result.stderr)
        tests = [call["args"] for call in calls if "--group" in call["args"]]
        self.assertEqual(len(tests), 1)
        self.assertEqual(tests[0][tests[0].index("--group") + 1], "all")
        self.assertIn("accounts.test_entry", tests[0])
        self.assertIn("--settings=config.test_settings", tests[0])
        self.assertIn("down", calls[-1]["args"])

    def test_ordinary_selection_does_not_replay_transaction_group(self):
        result, calls = self.run_backend("pass", "2", regular_only=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        tests = [call["args"] for call in calls if "--group" in call["args"]]
        self.assertEqual(len(tests), 1)
        self.assertEqual(tests[0][tests[0].index("--group") + 1], "regular")
        self.assertEqual(tests[0][tests[0].index("--parallel") + 1], "2")
        self.assertIn("down", calls[-1]["args"])

    def test_targeted_groups_use_one_image_build_and_do_not_inherit_credentials(self):
        result, calls = self.run_backend("pass")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(sum("build" in call["args"] for call in calls), 1)
        self.assertTrue(all(not call["credential"] for call in calls))
        regular = next(call["args"] for call in calls if "regular" in call["args"])
        transaction = next(
            call["args"] for call in calls if "transaction" in call["args"]
        )
        self.assertIn("accounts.test_entry", regular)
        self.assertIn("accounts.test_entry", transaction)
        self.assertIn("--keepdb", regular)
        self.assertIn("--keepdb", transaction)
        self.assertEqual(regular[regular.index("--parallel") + 1], "4")
        self.assertEqual(transaction[transaction.index("--parallel") + 1], "1")
        self.assertIn("down", calls[-1]["args"])

    def test_failure_stops_next_group_and_still_cleans_up(self):
        result, calls = self.run_backend("fail")
        self.assertEqual(result.returncode, 42, result.stderr)
        self.assertFalse(any("transaction" in call["args"] for call in calls))
        self.assertIn("down", calls[-1]["args"])


class E2EShardTests(unittest.TestCase):
    def test_preparation_failure_cleans_both_environments_before_any_browser_starts(
        self,
    ):
        main = runpy.run_path(str(ROOT / "scripts/e2e-runner.py"))["main"]
        calls = []

        def run(command, **kwargs):
            calls.append(command)
            return subprocess.CompletedProcess(command, 0)

        output = io.StringIO()
        with (
            patch.dict(os.environ, {"E2E_SHARDS": "2", "PORTURUN_TEST_LOCK_HELD": "1"}),
            patch("sys.argv", ["e2e-runner.py"]),
            patch("subprocess.run", side_effect=run),
            patch("subprocess.Popen") as start,
            patch.dict(
                main.__globals__,
                {
                    "CheckEvidence": unittest.mock.Mock(return_value=unittest.mock.Mock(finish=lambda result: result)),
                    "available_ports": lambda count: list(
                        map(str, range(12000, 12000 + count))
                    )
                },
            ),
            contextlib.redirect_stdout(output),
        ):
            first = unittest.mock.Mock(args=["e2e.prepare-1"])
            first.wait.return_value = 0
            second = unittest.mock.Mock(args=["e2e.prepare-2"])
            second.wait.return_value = 42
            volume = unittest.mock.Mock()
            volume.wait.return_value = 0
            build = unittest.mock.Mock()
            build.wait.return_value = 0
            start.side_effect = [volume, build, first, second]
            self.assertEqual(main(), 42)
        self.assertEqual(start.call_count, 4)
        self.assertTrue(all("e2e.prepare-" in " ".join(call.args[0]) for call in start.call_args_list[-2:]))
        self.assertEqual(sum("down" in call for call in calls), 2)
        match = re.search(
            r"E2E evidence: (/tmp/porturun-e2e-metrics-[^\n]+)", output.getvalue()
        )
        if match:
            shutil.rmtree(match[1])

    def test_shards_build_once_and_use_distinct_projects_ports_and_credentials(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = (
                f"#!{sys.executable}\n"
                + """
import json, os, pathlib, sys
record = {"tool": pathlib.Path(sys.argv[0]).name, "args": sys.argv[1:],
          "project": os.environ.get("COMPOSE_PROJECT_NAME"),
          "ports": [os.environ.get(key) for key in ("QA_SITE_PORT", "QA_CREATOR_PORT", "QA_BUSINESS_PORT", "QA_API_PORT")],
          "unified_auth": os.environ.get("QA_UNIFIED_AUTH"),
          "home_auth": os.environ.get("QA_HOME_AUTH_URL"),
          "advertiser_auth": os.environ.get("QA_ADVERTISER_HOME_AUTH_URL"),
          "credential": "TOSS_SECRET_KEY" in os.environ}
with (pathlib.Path(os.environ["DOCKER_CONFIG"]) / "trace.jsonl").open("a") as output:
    output.write(json.dumps(record) + "\\n")
"""
            )
            for tool in ("docker", "pnpm"):
                path = root / tool
                path.write_text(script)
                path.chmod(0o700)
            result = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "scripts/e2e-runner.py"),
                    "core-flow.spec.ts",
                    "--project=desktop",
                ],
                env={
                    **os.environ,
                    "PATH": str(root) + os.pathsep + os.environ["PATH"],
                    "DOCKER_CONFIG": str(root),
                    "E2E_SHARDS": "2",
                    "PORTURUN_TEST_LOCK_HELD": "1",
                    "QA_UNIFIED_AUTH": "True",
                    "TOSS_SECRET_KEY": "private-token",
                },
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
            calls = [
                json.loads(line)
                for line in (root / "trace.jsonl").read_text().splitlines()
            ]
            self.assertEqual(sum("build" in call["args"] for call in calls), 1)
            self.assertTrue(all(not call["credential"] for call in calls))
            tests = [call for call in calls if call["tool"] == "pnpm"]
            self.assertEqual(len(tests), 2)
            self.assertTrue(all(call["unified_auth"] == "True" for call in calls))
            for call in tests:
                self.assertEqual(call["home_auth"], "http://localhost:" + call["ports"][0])
                self.assertEqual(call["advertiser_auth"], "http://localhost:" + call["ports"][2])
            self.assertEqual(len({call["project"] for call in tests}), 2)
            self.assertEqual(len({port for call in tests for port in call["ports"]}), 8)
            self.assertTrue(any("--shard=1/2" in call["args"] for call in tests))
            self.assertTrue(any("--shard=2/2" in call["args"] for call in tests))
            cleanup_projects = {
                call["args"][call["args"].index("-p") + 1]
                for call in calls
                if "down" in call["args"]
            }
            self.assertEqual(len(cleanup_projects), 2)
            match = re.search(
                r"E2E evidence: (/tmp/porturun-e2e-metrics-[^\n]+)", result.stdout
            )
            if match:
                shutil.rmtree(match[1])


if __name__ == "__main__":
    unittest.main()
