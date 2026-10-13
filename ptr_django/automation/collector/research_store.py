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
            CREATE TABLE IF NOT EXISTS supply_funnel (
                video_id TEXT NOT NULL, stage TEXT NOT NULL, state TEXT NOT NULL,
                reason TEXT NOT NULL, fetched_at TEXT NOT NULL, expires_at TEXT NOT NULL,
                PRIMARY KEY(video_id,stage));
            CREATE INDEX IF NOT EXISTS llm_calls_fingerprint ON llm_calls(fingerprint);
            CREATE TABLE IF NOT EXISTS job_queue (
                run_id TEXT NOT NULL, key TEXT NOT NULL, sequence INTEGER NOT NULL,
                kind TEXT NOT NULL, done INTEGER NOT NULL, ready_at TEXT NOT NULL,
                urgent INTEGER NOT NULL, remaining INTEGER NOT NULL, retrying INTEGER NOT NULL,
                PRIMARY KEY(run_id,key),
                FOREIGN KEY(run_id,key) REFERENCES jobs(run_id,key) ON DELETE CASCADE);
            CREATE INDEX IF NOT EXISTS job_queue_ready
                ON job_queue(run_id,kind,done,ready_at,sequence);
            CREATE INDEX IF NOT EXISTS job_queue_sequence ON job_queue(run_id,done,sequence);
            CREATE INDEX IF NOT EXISTS job_queue_urgent ON job_queue(run_id,done,urgent,sequence);
        """)
        os.chmod(self.directory / "jobs.sqlite3", 0o600)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.connection.close()

    @contextmanager
    def locked(self, *, purge=True):
        with (self.directory / "run.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise RuntimeError("같은 작업 저장소에서 이미 실행 중입니다.") from None
            try:
                if purge:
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
        self._index_job(run_id, job)
        self.connection.commit()

    def _index_job(self, run_id, job):
        sequence = self.connection.execute(
            "SELECT rowid FROM jobs WHERE run_id=? AND key=?", (run_id, job["key"])
        ).fetchone()[0]
        records = job.get("records", [])
        index = job.get("index", 0)
        kind = (
            "scan"
            if job["key"].startswith("scan:")
            else "refresh"
            if job["key"].startswith("refresh:") and "records" not in job
            else "analysis"
            if "records" in job or job.get("outbox")
            else "other"
        )
        ready_at = job.get("retry_at", "") if not job.get("outbox") else ""
        if ready_at:
            ready_at = datetime.fromisoformat(ready_at).astimezone(timezone.utc).isoformat()
        urgent = bool(job.get("analysis_result_ready") or job.get("outbox")) or (
            job["key"].startswith("refresh:")
            and any(
                not r.get("available") or r.get("paid_promotion") is not True
                for r in records[index:]
            )
        )
        self.connection.execute(
            "INSERT INTO job_queue VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(run_id,key) "
            "DO UPDATE SET kind=excluded.kind,done=excluded.done,ready_at=excluded.ready_at,"
            "urgent=excluded.urgent,remaining=excluded.remaining,retrying=excluded.retrying",
            (
                run_id,
                job["key"],
                sequence,
                kind,
                bool(job.get("done")),
                ready_at,
                bool(urgent),
                max(0, len(job.get("records", job.get("ids", []))) - index),
                bool(job.get("retry_at")),
            ),
        )

    def index_jobs(self, run_id):
        """이전 worker의 기록도 시작 시 작은 페이지로 재색인한다."""
        cursor = 0
        while rows := self.connection.execute(
            "SELECT rowid,payload FROM jobs WHERE run_id=? AND rowid>? ORDER BY rowid LIMIT 500",
            (run_id, cursor),
        ).fetchall():
            with self.connection:
                for sequence, payload in rows:
                    self._index_job(run_id, json.loads(payload))
                cursor = rows[-1][0]
        if self.connection.execute(
            "SELECT 1 FROM sqlite_master WHERE name='automatic_cache'"
        ).fetchone():
            # 이전 worker가 이미 회수한 결과도 재호출 없이 먼저 접수한다.
            self.connection.execute(
                "UPDATE job_queue SET urgent=1 WHERE run_id=? AND done=0 AND key IN ("
                "SELECT j.key FROM jobs j JOIN automatic_cache c "
                "ON c.key='llm-outcome:' || json_extract(j.payload,'$.analysis_fingerprint') "
                "WHERE j.run_id=? AND c.expires>?)",
                (run_id, run_id, stamp()),
            )
            self.connection.commit()

    def ready_jobs(self, run_id, kind, limit=64):
        rows = self.connection.execute(
            "SELECT key FROM job_queue WHERE run_id=? AND kind=? AND done=0 AND ready_at<=? "
            "ORDER BY sequence LIMIT ?",
            (run_id, kind, stamp(), limit),
        ).fetchall()
        return [self.job(run_id, key) for (key,) in rows]

    def next_analysis(self, run, excluded=()):
        """긴 JSON 키 목록 대신 고정 순환 상한과 cursor로 최신/기존을 교대한다."""
        params = [run["id"], stamp(), *excluded]
        exclusion = " AND key NOT IN (" + ",".join("?" for _ in excluded) + ")" if excluded else ""
        where = "run_id=? AND kind='analysis' AND done=0 AND ready_at<=?" + exclusion
        row = self.connection.execute(
            "SELECT key,sequence FROM job_queue WHERE "
            + where
            + " AND urgent=1 ORDER BY sequence LIMIT 1",
            params,
        ).fetchone()
        visits = run.get("queue_visits", 0)
        if row is None and visits % 2:
            row = self.connection.execute(
                "SELECT key,sequence FROM job_queue WHERE "
                + where
                + " ORDER BY sequence DESC LIMIT 1",
                params,
            ).fetchone()
        if row is None:
            for _ in range(2):
                row = self.connection.execute(
                    "SELECT key,sequence FROM job_queue WHERE "
                    + where
                    + " AND sequence>? AND sequence<=? ORDER BY sequence LIMIT 1",
                    [*params, run.get("queue_cursor", 0), run.get("queue_highwater", 0)],
                ).fetchone()
                if row:
                    run["queue_cursor"] = row[1]
                    break
                run["queue_cursor"] = 0
                run["queue_highwater"] = self.connection.execute(
                    "SELECT coalesce(max(sequence),0) FROM job_queue WHERE run_id=?", (run["id"],)
                ).fetchone()[0]
        if row:
            run.pop("queue_round", None)
            run["queue_visits"] = visits + 1
            return self.job(run["id"], row[0])
        return None

    def queue_totals(self, run_id):
        return self.connection.execute(
            "SELECT count(*),coalesce(sum(CASE WHEN kind='analysis' OR kind='refresh' THEN remaining ELSE 0 END),0),"
            "coalesce(sum(retrying),0) FROM job_queue WHERE run_id=? AND done=0",
            (run_id,),
        ).fetchone()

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
        self.connection.execute("DELETE FROM supply_funnel WHERE expires_at<=?", (stamp(),))
        if self.connection.execute(
            "SELECT name FROM sqlite_master WHERE name='automatic_cache'"
        ).fetchone():
            self.connection.execute("DELETE FROM automatic_cache WHERE expires<=?", (stamp(),))
        if self.connection.execute(
            "SELECT 1 FROM sqlite_master WHERE name='llm_batch_items'"
        ).fetchone():
            from automation.collector.automatic_usage import CallLedger

            ledger = CallLedger(self)
            for call_id, batch_id, payload in self.rows("llm_batch_items", "id,batch_id,payload"):
                item = json.loads(payload)
                if item["expires"] > stamp():
                    continue
                value = item["measurement"]
                ledger.finish({**value, "status": "UNKNOWN"})
                state = ledger.state(value["fingerprint"])
                state.pop("batch_pending", None)
                ledger.save_state(
                    value["fingerprint"], {**state, "terminal_reason": "llm_outcome_unknown"}
                )
                self.connection.execute("DELETE FROM llm_batch_items WHERE id=?", (call_id,))
                if not self.connection.execute(
                    "SELECT 1 FROM llm_batch_items WHERE batch_id=?", (batch_id,)
                ).fetchone():
                    row = self.connection.execute(
                        "SELECT payload FROM llm_batch_groups WHERE id=?", (batch_id,)
                    ).fetchone()
                    if row:
                        group = json.loads(row[0])
                        result = group.pop("result", {})
                        group.update(
                            state="CLEANUP",
                            **{
                                k: result[k]
                                for k in ("output_file_id", "error_file_id")
                                if result.get(k)
                            },
                        )
                        self.connection.execute(
                            "UPDATE llm_batch_groups SET payload=? WHERE id=?",
                            (json.dumps(group), batch_id),
                        )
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

        for video_id, payload in self.rows("videos", "id,payload"):
            if not fresh(json.loads(payload)):
                self.connection.execute("DELETE FROM videos WHERE id=?", (video_id,))

        # 오래 유지되는 checkpoint도 개별 원문 확인 기한을 넘기지 않는다.
        from automation.automatic_contract import fingerprint

        for run_id, key, payload in self.rows("jobs", "run_id,key,payload"):
            job = json.loads(payload)
            original = json.loads(payload)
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
            if job != original:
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

    def rows(self, table, columns):
        """원문 정리는 조회 페이지 밖으로 SQLite 읽기 잠금을 유지하지 않는다."""
        highwater = self.connection.execute(
            f"SELECT coalesce(max(rowid),0) FROM {table}"
        ).fetchone()[0]
        cursor = 0
        while rows := self.connection.execute(
            f"SELECT rowid,{columns} FROM {table} WHERE rowid>? AND rowid<=? ORDER BY rowid LIMIT 50",
            (cursor, highwater),
        ).fetchall():
            cursor = rows[-1][0]
            for row in rows:
                yield row[1:]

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
