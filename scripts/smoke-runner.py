"""Start deployment smoke tests without inheriting service credentials."""

import os
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

from check_environment import check_environment
from check_evidence import CheckEvidence

ROOT = Path(__file__).resolve().parent.parent


def main():
    if os.environ.get("PORTURUN_TEST_LOCK_HELD") != "1":
        os.execv(
            sys.executable,
            [sys.executable, str(ROOT / "scripts/test-lock.py"), "--",
             sys.executable, str(Path(__file__).resolve()), *sys.argv[1:]],
        )
    mode = sys.argv[1] if len(sys.argv) == 2 else "--full"
    if len(sys.argv) > 2 or mode not in ("--full", "--current"):
        print("Usage: scripts/test-production [--full|--current]", file=sys.stderr)
        return 2
    evidence = Path(tempfile.mkdtemp(prefix="porturun-smoke-metrics-", dir="/tmp"))
    env = check_environment(
        ("SMOKE_HTTP_PORT", "SMOKE_HTTPS_PORT", "SMOKE_DEFAULT_HTTPS")
    )
    env.update(
        PORTURUN_SMOKE_TIMED="1", PORTURUN_TIMING_FILE=str(evidence / "timings.jsonl")
    )
    evidence_record = CheckEvidence(ROOT, evidence, f"smoke.{mode[2:]}", env)
    print(f"Smoke metrics: {env['PORTURUN_TIMING_FILE']}", flush=True)
    interrupted = None
    def terminate(signum, _frame):
        nonlocal interrupted
        interrupted = signum
        raise KeyboardInterrupt
    previous_int = signal.getsignal(signal.SIGINT)
    previous = signal.signal(signal.SIGTERM, terminate)
    process = subprocess.Popen(
        [
            sys.executable,
            str(ROOT / "scripts/time-step"),
            f"smoke.{mode[2:]}",
            "bash",
            str(ROOT / "scripts/test-production"),
            mode,
        ],
        cwd=ROOT,
        env=env,
        start_new_session=True,
    )
    try:
        result = process.wait()
    except KeyboardInterrupt:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        process.send_signal(interrupted or signal.SIGINT)
        # The timed shell owns Docker cleanup; keep the lock until it finishes.
        process.wait()
        result = 128 + (interrupted or signal.SIGINT)
    finally:
        signal.signal(signal.SIGTERM, previous)
        signal.signal(signal.SIGINT, previous_int)
    tag = evidence_record.document["source"]["head"]
    evidence_record.images([f"porturun-django:{tag}", f"porturun-advertiser:{tag}", f"porturun-next:{tag}-blue", f"porturun-next:{tag}-green"])
    return evidence_record.finish(result if result >= 0 else 128 - result)


if __name__ == "__main__":
    sys.exit(main())
