"""Sync the local environment without printing, replacing, or generating credentials."""

import argparse
import os
import re
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ASSIGNMENT = re.compile(r"^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")
# Retired Sheets/Naver collector inputs; the active collector deliberately rejects them.
RETIRED = {
    "SPREADSHEET_ID",
    "SHEET_NAME",
    "GOOGLE_SERVICE_ACCOUNT_JSON",
    "GOOGLE_CREDENTIALS_JSON",
    "REGION_CODE",
    "MAX_RESULTS",
    "MAX_PAGES",
    "NAVER_SEARCH_PROVIDER",
    "NAVER_SEARCH_CLIENT_ID",
    "NAVER_SEARCH_CLIENT_SECRET",
    "NAVER_SEARCH_APPROVED",
}


def assignments(text):
    """Return assignment spans verbatim, including quoted multiline values."""
    lines = text.splitlines(keepends=True)
    entries = {}
    index = 0
    while index < len(lines):
        match = ASSIGNMENT.match(lines[index].rstrip("\r\n"))
        if not match:
            index += 1
            continue
        name, value = match.groups()
        start = index
        if name in entries:
            raise ValueError(f"중복 환경변수: {name}")
        if value.startswith(("'", '"')):
            quote = value[0]
            rest = value[1:]
            while True:
                escaped = False
                closed = False
                for char in rest:
                    if char == quote and not escaped:
                        closed = True
                        break
                    escaped = char == "\\" and not escaped
                if closed:
                    break
                index += 1
                if index >= len(lines):
                    raise ValueError(f"닫히지 않은 환경변수: {name}")
                rest = lines[index]
        entries[name] = (start, index + 1, "".join(lines[start : index + 1]))
        index += 1
    return lines, entries


def synchronize(example, target, retire_legacy=False):
    if target.is_symlink():
        raise ValueError("심볼릭 링크 환경 파일은 직접 확인해 주세요.")
    template = example.read_text()
    _, defaults = assignments(template)
    existing = target.read_text() if target.exists() else ""
    lines, current = assignments(existing)
    added = sorted(set(defaults) - set(current))
    removed = sorted(set(current) & RETIRED) if retire_legacy else []
    if not target.exists():
        updated = template
    else:
        deleted = {index for key in removed for index in range(*current[key][:2])}
        updated = "".join(
            line for index, line in enumerate(lines) if index not in deleted
        )
        if added:
            updated = (
                updated.rstrip("\n")
                + "\n\n# .env.example에서 추가된 설정 (기존 값은 보존)\n"
            )
            updated += "".join(
                entry[2].rstrip("\n") + "\n"
                for key, entry in defaults.items()
                if key in added
            )
    backup = None
    if updated != existing or not target.exists():
        if target.exists():
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
            backup = target.with_name(target.name + ".backup-" + stamp)
            with backup.open("xb") as destination:
                os.fchmod(destination.fileno(), 0o600)
                with target.open("rb") as source:
                    shutil.copyfileobj(source, destination)
        descriptor, name = tempfile.mkstemp(prefix=target.name + ".", dir=target.parent)
        try:
            with os.fdopen(descriptor, "w") as destination:
                destination.write(updated)
                destination.flush()
                os.fsync(destination.fileno())
            os.replace(name, target)
        finally:
            Path(name).unlink(missing_ok=True)
    os.chmod(target, 0o600)
    return added, removed, backup


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--retire-legacy",
        action="store_true",
        help="미사용 Sheets·Naver 항목을 백업 후 제거",
    )
    options = parser.parse_args()
    try:
        added, removed, backup = synchronize(
            ROOT / ".env.example", ROOT / ".env", options.retire_legacy
        )
    except ValueError as exc:
        parser.exit(1, str(exc) + "\n")
    print(".env 동기화 완료 (값은 출력하지 않습니다).")
    if added:
        print("추가: " + ", ".join(added))
    if removed:
        print("제거: " + ", ".join(removed))
    if backup:
        print("복구 사본: " + backup.name + " (권한 600)")


if __name__ == "__main__":
    main()
