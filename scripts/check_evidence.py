"""Identify inspected source and runtime without storing arguments or credentials."""

import hashlib
import json
import os
import platform
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path


def git(root, *args):
    return subprocess.check_output(["git", *args], cwd=root, stderr=subprocess.DEVNULL)


def source_state(root):
    files = git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    digest = hashlib.sha256()
    names = sorted(set(files.split(b"\0")) - {b""})
    for name in names:
        path = root / os.fsdecode(name)
        digest.update(len(name).to_bytes(8, "big") + name)
        if path.is_symlink():
            data = b"symlink:" + os.fsencode(os.readlink(path))
        elif path.is_file():
            data = (
                b"executable:" if path.stat().st_mode & 0o111 else b"file:"
            ) + path.read_bytes()
        else:
            data = b"missing:"
        digest.update(hashlib.sha256(data).digest())
    return {
        "head": git(root, "rev-parse", "HEAD").decode().strip(),
        "dirty": bool(git(root, "status", "--porcelain", "-z")),
        "source_sha256": digest.hexdigest(),
        "file_count": len(names),
    }


class CheckEvidence:
    def __init__(self, root, directory, suite, environment, options=None):
        self.root = root
        self.path = directory / "manifest.json"
        self.document = {
            "schema_version": 1,
            "run_id": str(uuid.uuid4()),
            "suite": suite,
            "started_at": datetime.now(timezone.utc).isoformat(),
            "source": source_state(root),
            "runtime": {
                "system": platform.system(),
                "machine": platform.machine(),
                "python": platform.python_version(),
            },
            # Callers supply only bounded, non-secret execution options.
            "options": options or {},
            "environment_sha256": hashlib.sha256(
                json.dumps(
                    {
                        key: value
                        for key, value in environment.items()
                        if key not in ("PORTURUN_TIMING_FILE", "PORTURUN_RUN_ID")
                    },
                    sort_keys=True,
                ).encode()
            ).hexdigest(),
            "images": {},
        }
        self.environment = environment
        environment["PORTURUN_RUN_ID"] = self.document["run_id"]
        self.write()

    def images(self, names):
        for name in names:
            try:
                result = subprocess.run(
                    [
                        "docker",
                        "image",
                        "inspect",
                        "--format",
                        "{{.Id}} {{.Architecture}}",
                        name,
                    ],
                    env=self.environment,
                    capture_output=True,
                    text=True,
                    timeout=10,
                    check=False,
                )
            except (OSError, subprocess.TimeoutExpired):
                continue
            if result.returncode == 0 and result.stdout:
                parts = result.stdout.strip().split()
                if len(parts) == 2 and parts[0].startswith("sha256:"):
                    self.document["images"][name] = {
                        "id": parts[0],
                        "architecture": parts[1],
                    }
        self.document["image_identity_complete"] = all(
            name in self.document["images"] for name in names
        )
        self.write()

    def finish(self, result):
        end = source_state(self.root)
        changed = end["source_sha256"] != self.document["source"]["source_sha256"]
        self.document.update(
            finished_at=datetime.now(timezone.utc).isoformat(),
            exit=1 if changed and result == 0 else result,
            source_after=end,
            source_changed=changed,
        )
        self.write()
        if changed:
            print(
                "검사 중 소스가 변경되어 성공 결과를 재사용할 수 없습니다.",
                file=sys.stderr,
            )
        return self.document["exit"]

    def write(self):
        temporary = self.path.with_suffix(".tmp")
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as output:
            json.dump(self.document, output, ensure_ascii=False, indent=2)
            output.write("\n")
        temporary.replace(self.path)
