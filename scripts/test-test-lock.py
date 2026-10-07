"""Exercise actual inter-process serialization and cancellation without Docker."""

from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest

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

    def start(self, program):
        process = subprocess.Popen(
            [sys.executable, "-c", RUNNER, str(HELPER), str(self.lock), sys.executable, "-c", program],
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
        second = self.start(f"from pathlib import Path; Path({str(unwanted)!r}).touch()")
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
