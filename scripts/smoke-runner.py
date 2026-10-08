"""Start deployment smoke tests without inheriting service credentials."""

import argparse
import os
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

from check_environment import check_environment
from check_evidence import CheckEvidence
from validation_policy import plan

ROOT = Path(__file__).resolve().parent.parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--runtime-config", action="store_true", help="runtime settings also changed"
    )
    parser.add_argument(
        "--base", help="full SHA of the previous deployed or validated version"
    )
    args = parser.parse_args()
    try:
        selected = plan(ROOT, args.base)
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        parser.error(str(error))
    if args.runtime_config:
        selected.update(smoke="full", reason="운영 환경 변경")
    mode = "--" + selected["smoke"]
    if mode == "--none":
        print(
            "서비스 런타임 변경이 없어 운영 스모크가 선택되지 않았습니다. "
            + selected["reason"]
        )
        return 0
    if (
        os.environ.get("PORTURUN_TEST_LOCK_HELD") == "1"
        and os.environ.get("PORTURUN_TEST_LOCK_SCOPE") == "worktree"
    ):
        parser.error("운영 스모크는 worktree 잠금만으로 실행할 수 없습니다.")
    print("운영 검사 선택: " + mode + " / " + selected["reason"], flush=True)
    if os.environ.get("PORTURUN_TEST_LOCK_HELD") != "1":
        os.execv(
            sys.executable,
            [
                sys.executable,
                str(ROOT / "scripts/test-lock.py"),
                "--wait",
                "--",
                sys.executable,
                str(Path(__file__).resolve()),
                *sys.argv[1:],
                *([] if args.base else ["--base", selected["base"]]),
            ],
        )
    evidence = Path(tempfile.mkdtemp(prefix="porturun-smoke-metrics-", dir="/tmp"))
    env = check_environment(
        ("SMOKE_HTTP_PORT", "SMOKE_HTTPS_PORT", "SMOKE_DEFAULT_HTTPS")
    )
    env.update(
        PORTURUN_SMOKE_TIMED="1",
        PORTURUN_TIMING_FILE=str(evidence / "timings.jsonl"),
        SMOKE_PREVIOUS_SHA=selected["base"],
    )
    evidence_record = CheckEvidence(
        ROOT,
        evidence,
        f"smoke.{mode[2:]}",
        env,
        {"plan": selected, "release_eligible": not selected["source"]["dirty"]},
    )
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
    names = [
        f"porturun-django:{tag}",
        f"porturun-advertiser:{tag}",
        f"porturun-next:{tag}-blue",
        f"porturun-next:{tag}-green",
    ]
    previous = selected["base"]
    names += [
        f"porturun-django:{previous}",
        f"porturun-advertiser:{previous}",
        f"porturun-next:{previous}-blue",
    ]
    evidence_record.images(names)
    return evidence_record.finish(result if result >= 0 else 128 - result)


if __name__ == "__main__":
    sys.exit(main())
