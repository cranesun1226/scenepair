"""Use only the isolated production-smoke DB; never connect to real AWS."""

import json
import os
import tempfile
from pathlib import Path

from host import backup, restore_check
from recover import recover
from seal import generate
from tests.test_ops import MemoryS3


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
    print("운영 백업 스모크 통과: 실제 DB dump·격리 복원·암호화·다운로드 검증·복호화 후 재복원")


if __name__ == "__main__":
    main()
