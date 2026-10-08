"""Exercise actual inter-process serialization and cancellation without Docker."""

import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HELPER = Path(__file__).with_name("test-lock.py")
RUNNER = """
import importlib.util, sys
from pathlib import Path
spec = importlib.util.spec_from_file_location('porturun_test_lock', sys.argv[1])
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
sys.exit(module.run(sys.argv[3:], Path(sys.argv[2])))
"""


class TestLockTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.lock = self.root / "test.lock"
        self.children = []
        self.addCleanup(self.stop_children)

    def stop_children(self):
        for child in self.children:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=5)

    def start(self, program, wait=False):
        process = subprocess.Popen(
            [
                sys.executable,
                "-c",
                RUNNER.replace("Path(sys.argv[2])))", "Path(sys.argv[2]), wait=True))")
                if wait
                else RUNNER,
                str(HELPER),
                str(self.lock),
                sys.executable,
                "-c",
                program,
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.children.append(process)
        return process

    def wait_file(self, path):
        deadline = time.monotonic() + 5
        while not path.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertTrue(path.exists(), f"Timed out waiting for {path.name}")

    def test_waiter_runs_only_after_existing_owner_releases_the_lock(self):
        ready = self.root / "ready"
        ran = self.root / "ran"
        owner = self.start(
            f"from pathlib import Path; import time; Path({str(ready)!r}).touch(); time.sleep(20)"
        )
        self.wait_file(ready)
        waiter = self.start(
            f"from pathlib import Path; Path({str(ran)!r}).touch()", wait=True
        )
        time.sleep(0.15)
        self.assertIsNone(waiter.poll())
        self.assertFalse(ran.exists())
        owner.terminate()
        self.assertEqual(owner.wait(timeout=5), 143)
        self.assertEqual(waiter.wait(timeout=5), 0)
        self.assertTrue(ran.exists())

    def test_e2e_term_waits_for_detached_shards_before_releasing_lock(self):
        release = self.root / "release"
        docker = self.root / "docker"
        docker.write_text(f"#!{sys.executable}\n")
        docker.chmod(0o700)
        pnpm = self.root / "pnpm"
        pnpm.write_text(
            f"#!{sys.executable}\n"
            + """
import os, signal, time
from pathlib import Path
root = Path(os.environ["DOCKER_CONFIG"])
project = os.environ["COMPOSE_PROJECT_NAME"]
def clean(signum, frame):
    (root / (project + ".cleaning")).touch()
    deadline = time.monotonic() + 10
    while not (root / "release").exists() and time.monotonic() < deadline:
        time.sleep(0.02)
    (root / (project + ".done")).touch()
    raise SystemExit(143)
signal.signal(signal.SIGTERM, clean)
(root / (project + ".ready")).touch()
time.sleep(20)
"""
        )
        pnpm.chmod(0o700)
        parent = subprocess.Popen(
            [
                sys.executable,
                "-c",
                RUNNER,
                str(HELPER),
                str(self.lock),
                sys.executable,
                str(HELPER.with_name("e2e-runner.py")),
                "--project=desktop",
            ],
            env={
                **os.environ,
                "PATH": str(self.root) + os.pathsep + os.environ["PATH"],
                "DOCKER_CONFIG": str(self.root),
                "E2E_SHARDS": "2",
            },
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.children.append(parent)
        try:
            deadline = time.monotonic() + 10
            while (
                len(list(self.root.glob("*.ready"))) < 2 and time.monotonic() < deadline
            ):
                time.sleep(0.02)
            self.assertEqual(len(list(self.root.glob("*.ready"))), 2)
            parent.send_signal(signal.SIGTERM)
            deadline = time.monotonic() + 5
            while (
                len(list(self.root.glob("*.cleaning"))) < 2
                and time.monotonic() < deadline
            ):
                time.sleep(0.02)
            self.assertEqual(len(list(self.root.glob("*.cleaning"))), 2)
            parent.send_signal(signal.SIGTERM)
            parent.send_signal(signal.SIGINT)
            time.sleep(0.1)
            self.assertIsNone(parent.poll())
            self.assertEqual(self.start("pass").wait(timeout=5), 75)
        finally:
            release.touch()
        self.assertEqual(parent.wait(timeout=10), 143)
        self.assertEqual(len(list(self.root.glob("*.done"))), 2)
        self.assertEqual(self.start("pass").wait(timeout=5), 0)

    def test_check_term_waits_for_active_timed_command(self):
        self.assert_timed_cancellation("check", ["backend"])

    def test_e2e_term_waits_for_initial_image_build(self):
        self.assert_timed_cancellation("e2e-runner.py", ["--project=desktop"])

    def assert_timed_cancellation(self, entrypoint, arguments):
        ready = self.root / "ready"
        cleaning = self.root / "cleaning"
        release = self.root / "release"
        done = self.root / "done"
        docker = self.root / "docker"
        docker.write_text(
            f"#!{sys.executable}\n"
            + """
import os, signal, sys, time
from pathlib import Path
root = Path(os.environ["DOCKER_CONFIG"])
if "build" in sys.argv:
    def clean(signum, frame):
        (root / "cleaning").touch()
        deadline = time.monotonic() + 10
        while not (root / "release").exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        (root / "done").touch()
        raise SystemExit(143)
    signal.signal(signal.SIGTERM, clean)
    (root / "ready").touch()
    time.sleep(20)
"""
        )
        docker.chmod(0o700)
        parent = subprocess.Popen(
            [
                sys.executable,
                "-c",
                RUNNER,
                str(HELPER),
                str(self.lock),
                sys.executable,
                str(HELPER.with_name(entrypoint)),
                *arguments,
            ],
            env={
                **os.environ,
                "PATH": str(self.root) + os.pathsep + os.environ["PATH"],
                "DOCKER_CONFIG": str(self.root),
            },
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.children.append(parent)
        try:
            self.wait_file(ready)
            parent.send_signal(signal.SIGTERM)
            self.wait_file(cleaning)
            parent.send_signal(signal.SIGTERM)
            parent.send_signal(signal.SIGINT)
            time.sleep(0.1)
            self.assertIsNone(parent.poll())
            self.assertEqual(self.start("pass").wait(timeout=5), 75)
        finally:
            release.touch()
        self.assertEqual(parent.wait(timeout=10), 143)
        self.assertTrue(done.exists())
        self.assertEqual(self.start("pass").wait(timeout=5), 0)

    def test_smoke_term_delivers_one_signal_and_waits_for_shell_cleanup(self):
        for name in ("scripts",):
            (self.root / name).mkdir()
        shutil.copyfile(HELPER.with_name("time-step"), self.root / "scripts/time-step")
        ready = self.root / "ready"
        cleaning = self.root / "cleaning"
        release = self.root / "release"
        done = self.root / "done"
        (self.root / "scripts/test-production").write_text("""#!/usr/bin/env bash
set -euo pipefail
cleanup() {
  touch "$DOCKER_CONFIG/cleaning"
  while [[ ! -f "$DOCKER_CONFIG/release" ]]; do sleep 0.02; done
  touch "$DOCKER_CONFIG/done"
}
trap cleanup EXIT
trap 'exit 143' TERM INT
touch "$DOCKER_CONFIG/ready"
while true; do sleep 0.02; done
""")
        program = f"""
import runpy, sys
from pathlib import Path
sys.path.insert(0, {str(HELPER.parent)!r})
main = runpy.run_path({str(HELPER.with_name("smoke-runner.py"))!r})['main']
main.__globals__['ROOT'] = Path({str(self.root)!r})
from unittest.mock import Mock
main.__globals__['CheckEvidence'] = Mock(return_value=Mock(document={{'source': {{'head': 'synthetic'}}}}, finish=lambda result: result))
main.__globals__['plan'] = lambda *args: {{'base': 'a' * 40, 'smoke': 'full', 'reason': 'synthetic', 'source': {{'dirty': False}}}}
sys.argv = ['smoke-runner.py']
sys.exit(main())
"""
        parent = subprocess.Popen(
            [
                sys.executable,
                "-c",
                RUNNER,
                str(HELPER),
                str(self.lock),
                sys.executable,
                "-c",
                program,
            ],
            env={**os.environ, "DOCKER_CONFIG": str(self.root)},
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.children.append(parent)
        try:
            self.wait_file(ready)
            parent.send_signal(signal.SIGTERM)
            self.wait_file(cleaning)
            parent.send_signal(signal.SIGTERM)
            parent.send_signal(signal.SIGINT)
            time.sleep(0.1)
            self.assertIsNone(parent.poll())
            self.assertEqual(self.start("pass").wait(timeout=5), 75)
        finally:
            release.touch()
        self.assertEqual(parent.wait(timeout=10), 143)
        self.assertTrue(done.exists())
        self.assertEqual(self.start("pass").wait(timeout=5), 0)

    def start_scoped(self, global_lock, worktree_lock, scope, program):
        code = RUNNER.replace(
            "module.run(sys.argv[3:], Path(sys.argv[2]))",
            "module.run(sys.argv[5:], Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4])",
        )
        process = subprocess.Popen(
            [
                sys.executable,
                "-c",
                code,
                str(HELPER),
                str(global_lock),
                str(worktree_lock),
                scope,
                sys.executable,
                "-c",
                program,
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.children.append(process)
        return process

    def test_only_independent_checkout_static_checks_can_overlap_heavy_suites(self):
        ready = self.root / "ready"
        release = self.root / "release"
        global_lock = self.root / "global.lock"
        first_lock = self.root / "checkout-a.lock"
        second_lock = self.root / "checkout-b.lock"
        heavy = self.start_scoped(
            global_lock,
            first_lock,
            "global",
            f"from pathlib import Path; import time; Path({str(ready)!r}).touch();\nwhile not Path({str(release)!r}).exists(): time.sleep(0.02)",
        )
        try:
            self.wait_file(ready)
            self.assertEqual(
                self.start_scoped(global_lock, first_lock, "worktree", "pass").wait(
                    timeout=5
                ),
                75,
            )
            self.assertEqual(
                self.start_scoped(global_lock, second_lock, "global", "pass").wait(
                    timeout=5
                ),
                75,
            )
            self.assertEqual(
                self.start_scoped(global_lock, second_lock, "worktree", "pass").wait(
                    timeout=5
                ),
                0,
            )
        finally:
            release.touch()
        self.assertEqual(heavy.wait(timeout=5), 0)
        self.assertEqual(
            self.start_scoped(global_lock, first_lock, "global", "pass").wait(
                timeout=5
            ),
            0,
        )

    def test_static_checkout_lock_also_blocks_heavy_suite_in_that_checkout(self):
        ready = self.root / "ready"
        release = self.root / "release"
        global_lock = self.root / "global.lock"
        checkout_lock = self.root / "checkout.lock"
        static = self.start_scoped(
            global_lock,
            checkout_lock,
            "worktree",
            f"from pathlib import Path; import time; Path({str(ready)!r}).touch();\nwhile not Path({str(release)!r}).exists(): time.sleep(0.02)",
        )
        try:
            self.wait_file(ready)
            self.assertEqual(
                self.start_scoped(global_lock, checkout_lock, "global", "pass").wait(
                    timeout=5
                ),
                75,
            )
        finally:
            release.touch()
        self.assertEqual(static.wait(timeout=5), 0)

    def test_parallel_attempt_is_rejected_before_command_runs(self):
        ready = self.root / "ready"
        done = self.root / "done"
        release = self.root / "release"
        unwanted = self.root / "unwanted"
        first = self.start(
            f"""
from pathlib import Path
import time
Path({str(ready)!r}).touch()
deadline = time.monotonic() + 5
while not Path({str(release)!r}).exists() and time.monotonic() < deadline:
    time.sleep(0.02)
Path({str(done)!r}).touch()
"""
        )
        self.wait_file(ready)
        second = self.start(
            f"from pathlib import Path; Path({str(unwanted)!r}).touch()"
        )
        self.assertEqual(second.wait(timeout=5), 75)
        self.assertFalse(unwanted.exists())
        release.touch()
        self.assertEqual(first.wait(timeout=5), 0)
        self.assertTrue(done.exists())
        third = self.start(f"from pathlib import Path; Path({str(unwanted)!r}).touch()")
        self.assertEqual(third.wait(timeout=5), 0)
        self.assertTrue(unwanted.exists())

    def test_failure_preserves_exit_status_and_releases_lock(self):
        self.assertEqual(self.start("raise SystemExit(7)").wait(timeout=5), 7)
        self.assertEqual(self.start("pass").wait(timeout=5), 0)
        self.assertTrue(self.lock.exists())

    def test_term_keeps_lock_until_child_cleanup_finishes(self):
        ready = self.root / "ready"
        cleaning = self.root / "cleaning"
        done = self.root / "done"
        release = self.root / "release"
        child = self.start(f"""
import signal, time
from pathlib import Path
def clean(signum, frame):
    Path({str(cleaning)!r}).touch()
    deadline = time.monotonic() + 5
    while not Path({str(release)!r}).exists() and time.monotonic() < deadline:
        time.sleep(0.02)
    Path({str(done)!r}).touch()
    raise SystemExit(143)
signal.signal(signal.SIGTERM, clean)
Path({str(ready)!r}).touch()
time.sleep(10)
""")
        self.wait_file(ready)
        child.send_signal(signal.SIGTERM)
        self.wait_file(cleaning)
        self.assertEqual(self.start("pass").wait(timeout=5), 75)
        release.touch()
        self.assertEqual(child.wait(timeout=5), 143)
        self.assertTrue(done.exists())
        self.assertEqual(self.start("pass").wait(timeout=5), 0)

    def test_surviving_child_keeps_lock_after_parent_kill(self):
        ready = self.root / "ready"
        done = self.root / "done"
        release = self.root / "release"
        parent = self.start(
            f"""
from pathlib import Path
import time
Path({str(ready)!r}).touch()
deadline = time.monotonic() + 5
while not Path({str(release)!r}).exists() and time.monotonic() < deadline:
    time.sleep(0.02)
Path({str(done)!r}).touch()
"""
        )
        self.wait_file(ready)
        parent.kill()
        parent.wait(timeout=5)
        self.assertEqual(self.start("pass").wait(timeout=5), 75)
        release.touch()
        self.wait_file(done)
        # The child exits just after writing the final marker.
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            status = self.start("pass").wait(timeout=5)
            if status == 0:
                break
            self.assertEqual(status, 75)
            time.sleep(0.02)
        self.assertEqual(status, 0)


if __name__ == "__main__":
    unittest.main()
