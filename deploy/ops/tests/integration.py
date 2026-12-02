"""Use only the isolated production-smoke DB; never connect to real AWS."""

import json
import os
import tempfile
import time
from pathlib import Path

from host import backup, heartbeat, restore_check, containers, service, run
from monitor import transition
from tests.scenepair_status import issues
from recover import recover
from seal import generate
from tests.test_ops import MemoryS3


def worker_stall_check(config, storage):
    base = containers(config["project"])
    slot = run("docker", "exec", service(base, "caddy")["Id"], "cat", "/data/active-slot").decode().strip()
    worker = service(containers(config["project"] + "-" + slot), "matching-worker")
    # Stop only the worker Python process. The init process and container stay alive.
    find_and_signal = (
        "import os, pathlib, signal; "
        "pids=[int(p.name) for p in pathlib.Path('/proc').iterdir() if p.name.isdigit() "
        "and p.name not in ('1',str(os.getpid())) and (p/'cmdline').exists() "
        "and b'manage.py\\x00matching_worker' in (p/'cmdline').read_bytes()]; "
        "assert len(pids)==1; os.kill(pids[0], signal.{})"
    )
    for _ in range(45):
        heartbeat(config, storage)
        before = json.loads(storage.objects["status/host.json"])
        if before["worker_progress"]["matching-worker"]["completed_at"] > 0:
            break
        time.sleep(1)
    else:
        raise RuntimeError("Worker never completed its initial cycle")
    try:
        run("docker", "exec", worker["Id"], "python", "-c", find_and_signal.format("SIGSTOP"))
        time.sleep(2)
        heartbeat(config, storage)
        stopped = json.loads(storage.objects["status/host.json"])
        assert stopped["services"]["matching-worker"] is True
        assert stopped["worker_progress"]["matching-worker"]["completed_at"] == before["worker_progress"]["matching-worker"]["completed_at"]
        # Move only the evaluation clock past the alert threshold; no 30 minute wait
        # and no mutation of worker progress or real SNS/S3 calls.
        now = stopped["at"] + 1801
        stopped["at"] = now
        found = issues(stopped, {"at": now, "restored_at": now}, [True] * 4, now)
        assert "matching_worker_stalled" in found
        first, notified = transition({}, found, now)
        assert not notified
        _, notified = transition(first, found, now + 300)
        assert notified
    finally:
        run("docker", "exec", worker["Id"], "python", "-c", find_and_signal.format("SIGCONT"))
    for _ in range(45):
        heartbeat(config, storage)
        recovered = json.loads(storage.objects["status/host.json"])
        if recovered["worker_progress"]["matching-worker"]["completed_at"] > before["worker_progress"]["matching-worker"]["completed_at"]:
            assert "matching_worker_stalled" not in issues(recovered, {"at": recovered["at"], "restored_at": recovered["at"]}, [True] * 4, recovered["at"])
            break
        time.sleep(1)
    else:
        raise RuntimeError("Worker completion did not resume")
    print("worker 정체 스모크 통과: 실행 중 컨테이너의 내부 작업 정지·경보·완료 시각 복구")


def main():
    project = os.environ["OPS_SMOKE_PROJECT"]
    if not project.startswith("porturun-smoke-"):
        raise RuntimeError("Only isolated smoke projects are allowed")
    os.umask(0o077)
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        private, public = root / "private.pem", root / "public.pem"
        generate(private, public)
        environment = root / "production.env"
        environment.write_text("FAKE_SECRET=operations-smoke-only\n")
        config = {"env_file": str(environment), "public_key": str(public), "state_dir": str(root / "state"),
                  "project": project, "bucket": "smoke-only"}
        storage = MemoryS3()
        backup(config, storage)
        status = json.loads(storage.objects["status/backup.json"])
        if status["at"] != status["restored_at"]:
            raise RuntimeError("Restore check did not run")
        encrypted = root / "downloaded.sealed"
        encrypted.write_bytes(storage.objects[status["key"]])
        recovered = root / "recovered"
        recover(encrypted, private, recovered)
        if (recovered / "production.env").read_text() != environment.read_text():
            raise RuntimeError("Environment recovery mismatch")
        restore_check(recovered / "database.dump")
        worker_stall_check(config, storage)
    print("운영 백업 스모크 통과: 실제 DB dump·격리 복원·암호화·다운로드 검증·복호화 후 재복원")


if __name__ == "__main__":
    main()
