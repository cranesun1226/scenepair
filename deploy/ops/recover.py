"""Decrypt and validate an off-host backup without changing a running database."""

import argparse
import json
import os
import tarfile
import tempfile
from pathlib import Path

from seal import decrypt, digest, generate


def recover(backup, private_key, destination):
    output = Path(destination)
    output.mkdir(mode=0o700, parents=False, exist_ok=False)
    complete = False
    try:
        with tempfile.TemporaryDirectory(dir=output) as work:
            archive = Path(work) / "recovery.tar"
            decrypt(backup, archive, private_key)
            with tarfile.open(archive) as bundle:
                members = bundle.getmembers()
                expected = {"database.dump", "production.env", "manifest.json"}
                if len(members) != 3 or {member.name for member in members} != expected:
                    raise ValueError("Unexpected backup contents")
                for member in members:
                    if not member.isfile():
                        raise ValueError("Backup member must be a regular file")
                    with bundle.extractfile(member) as source, (output / member.name).open("xb") as target:
                        os.chmod(output / member.name, 0o600)
                        while chunk := source.read(1024 * 1024):
                            target.write(chunk)
            manifest = json.loads((output / "manifest.json").read_text())
            if manifest["format"] != 1:
                raise ValueError("Unsupported manifest")
            for name, field in (("database.dump", "database_sha256"), ("production.env", "environment_sha256")):
                if digest(output / name) != manifest[field]:
                    raise ValueError("Recovery checksum mismatch")
        (output / "COMPLETE").touch(mode=0o600)
        complete = True
    finally:
        if not complete:
            for name in ("database.dump", "production.env", "manifest.json"):
                (output / name).unlink(missing_ok=True)
            output.rmdir()


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="action", required=True)
    key = commands.add_parser("keygen")
    key.add_argument("private")
    key.add_argument("public")
    restore = commands.add_parser("decrypt")
    restore.add_argument("backup")
    restore.add_argument("private")
    restore.add_argument("destination")
    arguments = parser.parse_args()
    if arguments.action == "keygen":
        generate(arguments.private, arguments.public)
    else:
        recover(arguments.backup, arguments.private, arguments.destination)
        print("복호화와 파일 검증 완료. 실행 중인 DB는 변경하지 않았습니다.")
