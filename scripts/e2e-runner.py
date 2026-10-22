"""Shard browser tests across independent DB/Redis/cache/port environments."""

import hashlib
import json
import os
import secrets
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from check_environment import check_environment
from check_evidence import CheckEvidence

ROOT = Path(__file__).resolve().parent.parent
PORTS = ("QA_SITE_PORT", "QA_CREATOR_PORT", "QA_BUSINESS_PORT", "QA_API_PORT")


def available_ports(count):
    sockets = []
    try:
        for _ in range(count):
            sock = socket.socket()
            sock.bind(("127.0.0.1", 0))
            sockets.append(sock)
        return [str(sock.getsockname()[1]) for sock in sockets]
    finally:
        for sock in sockets:
            sock.close()


def main():
    if os.environ.get("PORTURUN_TEST_LOCK_HELD") != "1":
        os.execv(
            sys.executable,
            [
                sys.executable,
                str(ROOT / "scripts/test-lock.py"),
                "--",
                sys.executable,
                str(Path(__file__).resolve()),
                *sys.argv[1:],
            ],
        )
    interrupted = None

    def terminate(signum, _frame):
        nonlocal interrupted
        interrupted = signum
        raise KeyboardInterrupt

    previous_int = signal.getsignal(signal.SIGINT)
    previous = signal.signal(signal.SIGTERM, terminate)
    try:
        shards = int(os.environ.get("E2E_SHARDS", "1"))
        if not 1 <= shards <= 4:
            raise ValueError
    except ValueError:
        print("E2E_SHARDS must be an integer from 1 to 4", file=sys.stderr)
        return 2
    if shards > 1 and any(arg.startswith("--shard") for arg in sys.argv[1:]):
        print("Use E2E_SHARDS or --shard, not both", file=sys.stderr)
        return 2
    fingerprint = hashlib.sha256(str(ROOT).encode()).hexdigest()[:12]
    evidence = Path(tempfile.mkdtemp(prefix="porturun-e2e-metrics-", dir="/tmp"))
    (evidence / "empty.env").touch(mode=0o600)
    env = check_environment(
        (*PORTS, "PLAYWRIGHT_BROWSERS_PATH", "E2E_NEXT_COMMAND", "QA_UNIFIED_AUTH", "QA_PUBLIC_BETA")
    )
    env.update(
        PORTURUN_E2E_SANITIZED="1",
        DEVELOPMENT_IMAGE_PREFIX=f"porturun-e2e-{fingerprint}",
        PORTURUN_TIMING_FILE=str(evidence / "timings.jsonl"),
        E2E_BUILD_CACHE_VOLUME=f"porturun-e2e-{fingerprint}-next-cache",
    )
    evidence_record = CheckEvidence(
        ROOT,
        evidence,
        "e2e",
        env,
        {
            "shards": shards,
            "unified_auth": env.get("QA_UNIFIED_AUTH") == "True",
            "public_beta": env.get("QA_PUBLIC_BETA") == "True",
            "selection_sha256": hashlib.sha256(
                json.dumps(sys.argv[1:]).encode()
            ).hexdigest(),
        },
    )
    print(f"E2E evidence: {evidence}", flush=True)
    jobs = []
    preparations = []
    logs = []
    children = []
    status = 0

    def run_setup(command, **kwargs):
        process = subprocess.Popen(command, start_new_session=True, **kwargs)
        preparations.append(process)
        code = process.wait()
        if code:
            raise subprocess.CalledProcessError(code, command)

    try:
        # Build once, then run the same source snapshot in independent projects.
        compose = [
            "docker",
            "compose",
            "--env-file",
            str(evidence / "empty.env"),
            "-f",
            "docker-compose.yml",
            "-f",
            "compose.e2e.yml",
            "-p",
            f"porturun-e2e-build-{fingerprint}",
        ]
        run_setup(
            [
                "docker",
                "volume",
                "create",
                "--label",
                "io.porturun.kind=check-cache",
                env["E2E_BUILD_CACHE_VOLUME"],
            ],
            cwd=ROOT,
            env=env,
        )
        run_setup(
            [
                sys.executable,
                str(ROOT / "scripts/time-step"),
                "e2e.images",
                *compose,
                "build",
                "django",
                "next",
            ],
            cwd=ROOT,
            env=env,
        )
        evidence_record.images(
            [
                f"porturun-e2e-{fingerprint}-django-development",
                f"porturun-e2e-{fingerprint}-next-development",
            ]
        )
        ports = available_ports(shards * len(PORTS)) if shards > 1 else []
        for index in range(1, shards + 1):
            child_env = {
                **env,
                "PORTURUN_E2E_PREBUILT": "1",
                "E2E_ARTIFACT_DIRECTORY": str(evidence / f"shard-{index}-artifacts"),
                "PORTURUN_E2E_PROJECT": f"porturun-e2e-{fingerprint}-{secrets.token_hex(4)}",
                "QA_ACCOUNT_PASSWORD": secrets.token_hex(24),
                "QA_ADMIN_TOTP_SECRET": secrets.token_hex(32),
            }
            arguments = sys.argv[1:]
            if shards > 1:
                offset = (index - 1) * len(PORTS)
                child_env.update(zip(PORTS, ports[offset : offset + len(PORTS)]))
                arguments = [*arguments, f"--shard={index}/{shards}"]
            output = None
            if shards > 1:
                output = (evidence / f"shard-{index}.log").open("w")
                logs.append(output)
            children.append((child_env, arguments, output))
        # Starting all builds together can exhaust Docker's memory before any
        # browser opens. Prepare each runtime, then parallelize only the tests.
        if shards > 1:
            for index, (child_env, arguments, output) in enumerate(children, 1):
                print(f"Preparing E2E shard {index}/{shards}", flush=True)
                preparation = subprocess.Popen(
                    [
                        sys.executable,
                        str(ROOT / "scripts/time-step"),
                        f"e2e.prepare-{index}",
                        "bash",
                        str(ROOT / "scripts/test-e2e"),
                        *arguments,
                    ],
                    cwd=ROOT,
                    env={**child_env, "PORTURUN_E2E_PREPARE_ONLY": "1"},
                    stdout=output,
                    stderr=subprocess.STDOUT if output else None,
                    start_new_session=True,
                )
                preparations.append(preparation)
                code = preparation.wait()
                if code:
                    raise subprocess.CalledProcessError(code, preparation.args)
        for index, (child_env, arguments, output) in enumerate(children, 1):
            if shards > 1:
                child_env["PORTURUN_E2E_READY"] = "1"
            job = subprocess.Popen(
                [
                    sys.executable,
                    str(ROOT / "scripts/time-step"),
                    f"e2e.shard-{index}",
                    "bash",
                    str(ROOT / "scripts/test-e2e"),
                    *arguments,
                ],
                cwd=ROOT,
                env=child_env,
                stdout=output,
                stderr=subprocess.STDOUT if output else None,
                start_new_session=True,
            )
            jobs.append(job)
            print(f"Started E2E shard {index}/{shards}", flush=True)
        while any(job.poll() is None for job in jobs):
            time.sleep(0.2)
        for index, job in enumerate(jobs, 1):
            print(f"E2E shard {index}/{shards}: exit={job.returncode}", flush=True)
        status = next((job.returncode for job in jobs if job.returncode), 0)
    except subprocess.CalledProcessError as error:
        status = error.returncode
    except KeyboardInterrupt:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        for job in [*preparations, *jobs]:
            if job.poll() is None:
                os.killpg(job.pid, signal.SIGTERM)
        for job in [*preparations, *jobs]:
            job.wait()
        status = 128 + (interrupted or signal.SIGINT)
    finally:
        # Also clean runtimes prepared before another shard failed or was cancelled.
        for child_env, _, _ in children:
            cleanup = [
                *compose[:-1],
                child_env["PORTURUN_E2E_PROJECT"],
                "down",
                "--volumes",
                "--remove-orphans",
            ]
            result = subprocess.run(
                cleanup,
                cwd=ROOT,
                env=child_env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
            if result.returncode:
                print(
                    f"Cleanup failed; project: {child_env['PORTURUN_E2E_PROJECT']}",
                    file=sys.stderr,
                )
                status = status or 1
        for log in logs:
            log.close()
        print(f"E2E evidence: {evidence}", flush=True)
        signal.signal(signal.SIGTERM, previous)
        signal.signal(signal.SIGINT, previous_int)
    return evidence_record.finish(status if status >= 0 else 128 - status)


if __name__ == "__main__":
    sys.exit(main())
