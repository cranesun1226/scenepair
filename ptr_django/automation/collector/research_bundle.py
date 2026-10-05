"""네트워크·DB 비밀값이 없는 버전 1 교환 묶음."""

import hashlib
import json
import os
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

from automation.collector import advertiser_policy


def export_bundle(store, run, candidates, suggestions, logos=None):
    advertiser_policy.require_server_approval()
    output = Path(run["output"]).resolve()
    if not output.is_relative_to(store.directory):
        raise ValueError(
            "결과 폴더는 작업 저장소 안에 지정해 주세요. 만료 파일도 이곳에서 관리합니다."
        )
    output.mkdir(parents=True, exist_ok=True, mode=0o700)
    grouped = {}
    for row in suggestions:
        grouped.setdefault(row["video_id"], []).append(row)
    chunks, current, total, suggestion_count = [], [], 0, 0
    for candidate in candidates:
        related = grouped.get(candidate["video_id"], [])
        size = len(json.dumps(candidate, ensure_ascii=False).encode()) + sum(
            len(json.dumps(row, ensure_ascii=False).encode())
            + len((logos or {}).get(row.get("logo", {}).get("file"), b""))
            for row in related
        )
        if size > 7 * 1024 * 1024:
            raise ValueError("영상 한 건의 조사 결과가 너무 큽니다.")
        if current and (
            total + size > 7 * 1024 * 1024
            or len(current) >= 1000
            or suggestion_count + len(related) > 5000
        ):
            chunks.append(current)
            current, total, suggestion_count = [], 0, 0
        current.append(candidate)
        total += size
        suggestion_count += len(related)
    chunks.append(current)
    targets = []
    for index, chunk in enumerate(chunks, 1):
        ids = {row["video_id"] for row in chunk}
        proposed = [row for row in suggestions if row["video_id"] in ids]
        targets.append(
            write_part(
                store, run, output, chunk, proposed, logos or {}, index, len(chunks)
            )
        )
    return targets


def write_part(store, run, output, candidates, suggestions, logos, part, parts):
    advertiser_policy.require_server_approval()
    content = {
        name: "".join(
            json.dumps(row, ensure_ascii=False) + "\n" for row in records
        ).encode()
        for name, records in [
            ("candidates.jsonl", candidates),
            ("suggestions.jsonl", suggestions),
        ]
    }
    for row in suggestions:
        name = row.get("logo", {}).get("file")
        if name in logos:
            content[name] = logos[name]
    fetched = [datetime.fromisoformat(row["fetched_at"]) for row in candidates]
    expires = (
        min(fetched or [datetime.fromisoformat(run["created_at"])]) + timedelta(days=30)
    ).isoformat()
    manifest = {
        "version": 1,
        "run_id": run["id"],
        "since": run["since"],
        "until": run["until"],
        "complete": run["complete"],
        "stats": run.get("stats", {}),
        "counts": {
            "videos": len(candidates),
            "brand_suggestions": len(suggestions),
            "unidentified": sum(not row.get("brand") for row in suggestions),
        },
        "expires_at": expires,
        "part": part,
        "parts": parts,
        "errors": run["errors"],
        "files": {
            name: hashlib.sha256(data).hexdigest() for name, data in content.items()
        },
    }
    target = output / (run["id"] + f"-{part:03}.zip")
    temporary = target.with_suffix(".tmp")
    with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False))
        for name, data in content.items():
            archive.writestr(name, data)
    os.chmod(temporary, 0o600)
    temporary.replace(target)
    store.register_export(target, expires)
    return target
