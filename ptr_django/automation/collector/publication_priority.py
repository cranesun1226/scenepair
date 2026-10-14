"""현재 공개 상태를 내부 API 묶음으로 확인해 미공개 원문을 먼저 처리한다."""

import json
import time
from datetime import timedelta

from automation.collector.research_store import utcnow


class PublicationPriority:
    def __init__(self, store, cache, remote, credentials, run_id, enabled):
        self.store, self.cache, self.remote = store, cache, remote
        self.credentials, self.run_id, self.enabled = credentials, run_id, enabled
        self.cursor, self.next_poll = 0, 0
        self.counts = {"checked": 0, "already_public": 0, "unpublished": 0}

    def tick(self):
        if not self.enabled or time.monotonic() < self.next_poll:
            return
        rows = self.store.connection.execute(
            "SELECT q.sequence,j.payload FROM analysis_priority p JOIN job_queue q USING(run_id,key) "
            "JOIN jobs j USING(run_id,key) WHERE q.run_id=? AND q.done=0 AND p.needs_source=0 "
            "AND p.priority IN (2,4) AND q.sequence>? ORDER BY q.sequence LIMIT 500",
            (self.run_id, self.cursor),
        ).fetchall()
        if not rows:
            self.cursor, self.next_poll = 0, time.monotonic() + 60
            return
        jobs, ids = [], []
        for sequence, payload in rows:
            job = json.loads(payload)
            records, index = job.get("records", []), job.get("index", 0)
            if index < len(records) and records[index].get("video_id"):
                # 미공개(False)도 확인한 상태다. TTL 내에는 재조회·재색인하지 않는다.
                if self.cache.get("public-video:" + records[index]["video_id"]) is not None:
                    continue
                jobs.append(job)
                ids.append(records[index]["video_id"])
        if not ids:
            self.cursor = rows[-1][0]
            return
        response = self.remote.post(
            "publication-status", {**self.credentials, "video_ids": list(dict.fromkeys(ids))}
        )
        public = response.get("public_video_ids")
        if not isinstance(public, list) or any(v not in ids for v in public):
            raise ValueError("invalid_publication_status")
        public = set(public)
        expires = (utcnow() + timedelta(minutes=20)).isoformat()
        with self.store.connection:
            self.store.connection.executemany(
                "INSERT OR REPLACE INTO automatic_cache VALUES (?,?,?)",
                [
                    ("public-video:" + v, json.dumps({"public": v in public}), expires)
                    for v in set(ids)
                ],
            )
            for job in jobs:
                self.store._index_job(self.run_id, job)
        self.counts["checked"] += len(set(ids))
        self.counts["already_public"] += len(public)
        self.counts["unpublished"] += len(set(ids) - public)
        self.cursor = rows[-1][0]
