"""독립 작업 저장소. 잠금·재개·원문 만료와 결과 파일을 함께 관리한다."""

from __future__ import annotations

import fcntl
import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path


def utcnow():
    return datetime.now(timezone.utc)


def stamp():
    return utcnow().isoformat()


class Store:
    def __init__(self, directory):
        self.directory = Path(directory).resolve()
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.connection = sqlite3.connect(self.directory / "jobs.sqlite3")
        self.connection.execute("PRAGMA foreign_keys=ON")
        self.connection.execute("PRAGMA secure_delete=ON")
        self.connection.executescript("""
            CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS jobs (
                run_id TEXT NOT NULL REFERENCES runs(id), key TEXT NOT NULL,
                payload TEXT NOT NULL, PRIMARY KEY(run_id,key));
            CREATE TABLE IF NOT EXISTS videos (
                id TEXT PRIMARY KEY, payload TEXT NOT NULL, fetched_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS exports (path TEXT PRIMARY KEY, expires_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS proposals (
                id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, payload TEXT NOT NULL,
                logo BLOB, expires_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS llm_calls (
                id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL,
                payload TEXT NOT NULL, started_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS analysis_limits (
                fingerprint TEXT PRIMARY KEY, dispatches INTEGER NOT NULL DEFAULT 0,
                payload TEXT NOT NULL DEFAULT '{}');
            CREATE INDEX IF NOT EXISTS llm_calls_fingerprint ON llm_calls(fingerprint);
        """)
        os.chmod(self.directory / "jobs.sqlite3", 0o600)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.connection.close()

    @contextmanager
    def locked(self):
        with (self.directory / "run.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise RuntimeError("같은 작업 저장소에서 이미 실행 중입니다.") from None
            try:
                self.purge()
                yield self
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)

    def get_run(self, run_id):
        row = self.connection.execute("SELECT payload FROM runs WHERE id=?", (run_id,)).fetchone()
        if not row:
            raise ValueError("작업 ID를 찾을 수 없습니다.")
        return json.loads(row[0])

    def save_run(self, run):
        run["updated_at"] = stamp()
        self.connection.execute(
            "INSERT OR REPLACE INTO runs VALUES (?,?)",
            (run["id"], json.dumps(run, ensure_ascii=False)),
        )
        self.connection.commit()

    def new_run(self, since, until, output):
        from automation.ppl_policy import POLICY_VERSION

        run = {
            "policy_version": POLICY_VERSION,
            "id": str(uuid.uuid4()),
            "since": since.isoformat(),
            "until": until.isoformat(),
            "output": str(Path(output).resolve()),
            "complete": False,
            "video_ids": [],
            "channels": [],
            "errors": [],
            "created_at": stamp(),
        }
        self.save_run(run)
        return run

    def jobs(self, run_id, prefix=None):
        query = "SELECT payload FROM jobs WHERE run_id=?"
        params = [run_id]
        if prefix is not None:
            query += " AND key>=? AND key<?"
            params.extend((prefix, prefix + "\uffff"))
        query += " ORDER BY rowid"
        return [json.loads(row[0]) for row in self.connection.execute(query, params)]

    def job(self, run_id, key):
        row = self.connection.execute(
            "SELECT payload FROM jobs WHERE run_id=? AND key=?", (run_id, key)
        ).fetchone()
        return json.loads(row[0]) if row else None

    def save_job(self, run_id, job):
        self.connection.execute(
            "INSERT INTO jobs VALUES (?,?,?) ON CONFLICT(run_id,key) DO UPDATE SET payload=excluded.payload",
            (run_id, job["key"], json.dumps(job, ensure_ascii=False)),
        )
        self.connection.commit()

    def save_video(self, record):
        self.connection.execute(
            "INSERT OR REPLACE INTO videos VALUES (?,?,?)",
            (
                record["video_id"],
                json.dumps(record, ensure_ascii=False),
                record["fetched_at"],
            ),
        )
        self.connection.commit()

    def forget_video(self, video_id):
        self.connection.execute("DELETE FROM videos WHERE id=?", (video_id,))
        self.connection.commit()

    def video(self, video_id):
        row = self.connection.execute(
            "SELECT payload FROM videos WHERE id=?", (video_id,)
        ).fetchone()
        return json.loads(row[0]) if row else None

    def purge(self):
        cutoff = (utcnow() - timedelta(days=30)).isoformat()
        if self.connection.execute(
            "SELECT name FROM sqlite_master WHERE name='automatic_cache'"
        ).fetchone():
            self.connection.execute("DELETE FROM automatic_cache WHERE expires<=?", (stamp(),))
        self.connection.execute("DELETE FROM videos WHERE fetched_at<=?", (cutoff,))
        self.connection.execute("DELETE FROM proposals WHERE expires_at<=?", (stamp(),))
        self.connection.execute("DELETE FROM llm_calls WHERE started_at<=?", (cutoff,))
        stale_runs = [
            row[0]
            for row in self.connection.execute("SELECT id,payload FROM runs")
            if json.loads(row[1]).get("updated_at", json.loads(row[1])["created_at"]) <= cutoff
        ]
        for run_id in stale_runs:
            self.connection.execute("DELETE FROM jobs WHERE run_id=?", (run_id,))
            self.connection.execute("DELETE FROM runs WHERE id=?", (run_id,))

        def fresh(record):
            return record.get("fetched_at", "") > cutoff and all(
                source.get("checked_at", "") > cutoff
                for source in record.get("supplemental_sources", [])
            )

        for video_id, payload in self.connection.execute(
            "SELECT id,payload FROM videos"
        ).fetchall():
            if not fresh(json.loads(payload)):
                self.connection.execute("DELETE FROM videos WHERE id=?", (video_id,))

        # 오래 유지되는 checkpoint도 개별 원문 확인 기한을 넘기지 않는다.
        from automation.automatic_contract import fingerprint

        for run_id, key, payload in self.connection.execute(
            "SELECT run_id,key,payload FROM jobs"
        ).fetchall():
            job = json.loads(payload)
            expired = []
            records = job.get("records", [])
            retained = [r for r in records if fresh(r)]
            expired.extend(r["video_id"] for r in records if r not in retained)
            old_index = job.get("index", 0)
            job["index"] = sum(fresh(r) for r in records[:old_index])
            if "records" in job:
                job["records"] = retained
            pending = job.get("pending_record")
            if pending and not fresh(pending):
                expired.append(job.pop("pending_record")["video_id"])
            outbox = job.get("outbox")
            if outbox and not fresh(outbox.get("result", {}).get("record", {})):
                record = outbox["result"]["record"]
                expired.append(record["video_id"])
                job.setdefault("superseded_receipts", []).append(
                    {
                        "key": outbox["key"],
                        "digest": fingerprint(outbox["result"]),
                        "superseded_at": stamp(),
                    }
                )
                job.pop("outbox", None)
                job.pop("outbox_algorithm", None)
            if expired:
                self.save_job(
                    run_id,
                    {
                        "key": "refresh:retention:" + key,
                        "ids": list(dict.fromkeys(expired)),
                        "done": False,
                    },
                )
                job["done"] = not retained
                if job.get("pending_record") and not job.get("outbox"):
                    current = job.pop("pending_record")
                    rest = [
                        r for r in retained[job["index"] :] if r["video_id"] != current["video_id"]
                    ]
                    job.update(records=[current, *rest], index=0, done=False)
            if job.get("source_fetched_at", stamp()) <= cutoff:
                for name in (
                    "ids",
                    "token",
                    "seen",
                    "next_token",
                    "source_fetched_at",
                    "playlist_id",
                ):
                    job.pop(name, None)
            self.save_job(run_id, job)
        for path, expires in self.connection.execute(
            "SELECT path,expires_at FROM exports"
        ).fetchall():
            if expires <= stamp():
                target = Path(path)
                if target.is_relative_to(self.directory):
                    target.unlink(missing_ok=True)
                self.connection.execute("DELETE FROM exports WHERE path=?", (path,))
        self.connection.commit()
        # 삭제한 API 원문이 SQLite의 빈 페이지에도 남지 않게 한다.
        self.connection.execute("VACUUM")

    def proposal(self, key, fingerprint):
        row = self.connection.execute(
            "SELECT payload,logo FROM proposals WHERE id=? AND fingerprint=? AND expires_at>?",
            (key, fingerprint, stamp()),
        ).fetchone()
        return (json.loads(row[0]), row[1]) if row else None

    def save_proposal(self, result, fingerprint, logo, fetched_at):

        expires = (datetime.fromisoformat(fetched_at) + timedelta(days=30)).isoformat()
        self.connection.execute(
            "INSERT OR REPLACE INTO proposals VALUES (?,?,?,?,?)",
            (
                result["id"],
                fingerprint,
                json.dumps(result, ensure_ascii=False),
                logo,
                expires,
            ),
        )
        self.connection.commit()

    def register_export(self, path, expires):
        self.connection.execute(
            "INSERT OR REPLACE INTO exports VALUES (?,?)",
            (str(Path(path).resolve()), expires),
        )
        self.connection.commit()
