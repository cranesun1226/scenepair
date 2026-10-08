#!/usr/bin/env python3
"""Serialize local Porturun suites across worktrees; never used by production deploy."""

import fcntl
import hashlib
import os
import signal
import subprocess
import sys
from pathlib import Path


def run(command, lock_path, worktree_path=None, scope="global", wait=False):
    # The stable per-user OS temp path is shared by every checkout on this host.
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    if (
        scope not in ("global", "worktree")
        or scope == "worktree"
        and worktree_path is None
    ):
        raise ValueError("Invalid lock scope")
    paths = ([lock_path] if scope == "global" else []) + (
        [worktree_path] if worktree_path else []
    )
    descriptors = []
    child = None
    handlers = {}
    try:
        for path in paths:
            fd = os.open(path, flags, 0o600)
            descriptors.append(fd)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
            except BlockingIOError:
                print(
                    "다른 포투런 검사가 실행 중입니다. 완료 후 다시 실행하세요.",
                    file=sys.stderr,
                )
                return 75
        environment = os.environ.copy()
        environment["PORTURUN_TEST_LOCK_HELD"] = "1"
        environment["PORTURUN_TEST_LOCK_SCOPE"] = scope
        environment["PORTURUN_TEST_LOCK_FDS"] = ",".join(str(fd) for fd in descriptors)
        # A surviving child keeps the lock after an unexpected parent termination.
        child = subprocess.Popen(
            command,
            env=environment,
            start_new_session=True,
            pass_fds=tuple(descriptors),
        )

        forwarded = False

        def forward(signum, _frame):
            nonlocal forwarded
            if forwarded:
                return
            forwarded = True
            if child.poll() is None:
                try:
                    os.killpg(child.pid, signum)
                except ProcessLookupError:
                    pass

        for signum in (signal.SIGINT, signal.SIGTERM):
            handlers[signum] = signal.signal(signum, forward)
        status = child.wait()
        return 128 - status if status < 0 else status
    finally:
        for signum, handler in handlers.items():
            signal.signal(signum, handler)
        for fd in descriptors:
            os.close(fd)


def main():
    command = sys.argv[1:]
    scope = "global"
    wait = command[:1] == ["--wait"]
    if wait:
        command = command[1:]
    if command[:1] == ["--scope"]:
        if len(command) < 3 or command[1] not in ("global", "worktree"):
            print("잠금 범위는 global 또는 worktree여야 합니다.", file=sys.stderr)
            return 2
        scope, command = command[1], command[2:]
    if command[:1] == ["--"]:
        command = command[1:]
    if not command:
        print(
            "사용법: python3 scripts/test-lock.py -- 명령 [인자 ...]", file=sys.stderr
        )
        return 2
    lock_path = Path("/tmp") / f"porturun-test-{os.getuid()}.lock"
    try:
        root = Path(__file__).resolve().parent.parent
        fingerprint = hashlib.sha256(str(root).encode()).hexdigest()[:12]
        worktree_path = Path("/tmp") / f"porturun-test-{os.getuid()}-{fingerprint}.lock"
        return run(command, lock_path, worktree_path, scope, wait=wait)
    except OSError:
        print("검사 잠금 또는 실행 명령을 확인할 수 없습니다.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
