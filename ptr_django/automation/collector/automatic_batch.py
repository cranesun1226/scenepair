"""단일 coordinator의 영속 Batch 제출/회수. 원문은 기존 TTL 안에서만 보존한다."""

import json
import os
import time
import uuid
from datetime import datetime, timedelta

import httpx

from automation.collector.automatic_analysis import relation_retention_days
from automation.collector.automatic_llm import CallOutcome, LLMError
from automation.collector.research_store import stamp, utcnow

# 제공자의 요청/파일 규격이다. 일일 처리량이나 동시 Batch 수 상한이 아니다.
MAX_BATCH_REQUESTS = 50000
MAX_BATCH_BYTES = 200 * 1000 * 1000
UPLOAD_RECOVERY_DELAY = timedelta(minutes=5)


class BatchQueue:
    def __init__(self, store, llm, ledger, cache, stats, stage, run_id):
        self.store, self.db, self.llm, self.ledger = store, store.connection, llm, ledger
        self.cache, self.stats, self.stage, self.run_id = cache, stats, stage, run_id
        self.enabled = os.getenv("RESEARCH_BATCH_ENABLED", "false").lower() == "true"
        self.limit = int(os.getenv("RESEARCH_BATCH_SIZE", "1000"))
        if not 1 <= self.limit <= MAX_BATCH_REQUESTS:
            raise ValueError("Batch 크기는 제공자 요청 규격 안의 양수로 설정해 주세요.")
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS llm_batch_groups (id TEXT PRIMARY KEY, payload TEXT NOT NULL)"
        )
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS llm_batch_items (id TEXT PRIMARY KEY, batch_id TEXT NOT NULL, payload TEXT NOT NULL)"
        )
        self.db.execute(
            "CREATE INDEX IF NOT EXISTS llm_batch_group_items ON llm_batch_items(batch_id)"
        )
        self.db.commit()
        self.next_poll = 0

    def save(self, group):
        self.db.execute(
            "INSERT OR REPLACE INTO llm_batch_groups VALUES (?,?)", (group["id"], json.dumps(group))
        )
        self.db.commit()

    def group(self):
        row = self.db.execute(
            "SELECT payload FROM llm_batch_groups ORDER BY rowid LIMIT 1"
        ).fetchone()
        return json.loads(row[0]) if row else None

    def building_group(self):
        row = self.db.execute(
            "SELECT payload FROM llm_batch_groups "
            "WHERE json_extract(payload,'$.state')='BUILDING' ORDER BY rowid LIMIT 1"
        ).fetchone()
        return json.loads(row[0]) if row else None

    def request(self, method, path, **kwargs):
        # HTTP 응답 본문/오류·key·URL을 로그에 남기지 않는다.
        response = self.llm.client.request(
            method,
            "https://api.openai.com/v1/" + path,
            headers={"Authorization": "Bearer " + self.llm.key},
            **kwargs,
        )
        if method != "DELETE" or response.status_code != 404:
            response.raise_for_status()
        return response

    def find_remote(self, path, predicate, **params):
        seen = set()
        while True:
            listing = self.request("GET", path, params={"limit": 100, **params}).json()
            rows = listing["data"]
            if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
                raise ValueError("Invalid provider listing")
            found = next((row for row in rows if predicate(row)), None)
            if found:
                return found
            cursor = listing.get("last_id") or (rows[-1].get("id") if rows else None)
            has_more = listing.get("has_more", False)
            if type(has_more) is not bool:
                raise ValueError("Invalid provider pagination")
            if not has_more:
                return None
            if not cursor or cursor in seen:
                raise ValueError("Incomplete provider listing")
            seen.add(cursor)
            params["after"] = cursor

    def eligible(self, request):
        if not self.enabled or request["context"]["purpose"] not in {"initial", "repair"}:
            return False
        try:
            recent = datetime.fromisoformat(
                request["record"]["published_at"]
            ) > utcnow() - timedelta(days=1)
        except (KeyError, ValueError, TypeError):
            return False
        if recent or relation_retention_days(request["record"]) <= 4:
            return False
        return True

    def can_enqueue(self):
        if self.cache.get("batch-disabled"):
            return False
        group = self.building_group()
        return (
            group is None
            or group["state"] == "BUILDING"
            and group["count"] < group["limit"]
            and group["bytes"] < MAX_BATCH_BYTES
            and not group.get("sealed")
        )

    def enqueue(self, page, request, specification):
        group = self.building_group()
        if group and (group["count"] >= group["limit"] or group["bytes"] >= MAX_BATCH_BYTES):
            raise LLMError("llm_batch_pending")
        if group is None:
            group = {
                "id": str(uuid.uuid4()),
                "state": "BUILDING",
                "count": 0,
                "bytes": 0,
                "limit": self.limit,
                "created": stamp(),
                "file": None,
                "batch": None,
            }
            self.save(group)
        body = json.loads(self.llm.plan(*specification))
        size = len(self.line("0" * 36, body).encode()) + 1
        if size > MAX_BATCH_BYTES:
            raise LLMError("llm_input_too_large")
        if group["bytes"] + size > MAX_BATCH_BYTES:
            group["sealed"] = True
            self.save(group)
            raise LLMError("llm_batch_pending")
        self.llm.context = request["context"]
        prepared = self.llm.prepare(*specification)
        measurement = json.loads(prepared.measurement)
        measurement["processing_mode"] = "batch"
        item = {
            "record": request["record"],
            "measurement": measurement,
            "body": json.loads(prepared.payload),
            "page": page["key"],
            "run_id": self.run_id,
            "expires": (
                utcnow() + timedelta(days=relation_retention_days(request["record"]))
            ).isoformat(),
        }
        with self.db:
            self.db.execute(
                "INSERT INTO llm_batch_items VALUES (?,?,?)",
                (measurement["call_id"], group["id"], json.dumps(item)),
            )
            group["count"] += 1
            group["bytes"] += size
            self.db.execute(
                "UPDATE llm_batch_groups SET payload=? WHERE id=?", (json.dumps(group), group["id"])
            )
        state = self.ledger.state(measurement["fingerprint"])
        self.ledger.save_state(
            measurement["fingerprint"], {**state, "batch_pending": measurement["call_id"]}
        )
        current = self.store.job(self.run_id, page["key"])
        current.update(
            retry_reason="llm_batch_pending", retry_at=(utcnow() + timedelta(minutes=5)).isoformat()
        )
        self.store.save_job(self.run_id, current)
        self.stats["batch_pending"] = self.db.execute(
            "SELECT count(*) FROM llm_batch_items"
        ).fetchone()[0]

    def tick(self, allow_submit=True):
        allow_submit = allow_submit and self.enabled
        if time.monotonic() < self.next_poll:
            return
        self.next_poll = time.monotonic() + 30
        groups = [
            json.loads(row[0])
            for row in self.db.execute(
                "SELECT payload FROM llm_batch_groups ORDER BY rowid"
            ).fetchall()
        ]
        for group in groups:
            self.tick_group(group, allow_submit and not self.cache.get("batch-disabled"))

    @staticmethod
    def line(call_id, body):
        return json.dumps(
            {"custom_id": call_id, "method": "POST", "url": "/v1/responses", "body": body},
            ensure_ascii=False,
        )

    def upload(self, group):
        # Uploading a file cannot execute inference. Reuse the persisted requests
        # and call IDs; never reserve another paid attempt during upload recovery.
        if group.get("file") or group.get("batch"):
            raise ValueError("Upload intent already has a provider object")
        rows = self.db.execute(
            "SELECT id,payload FROM llm_batch_items WHERE batch_id=? ORDER BY rowid", (group["id"],)
        ).fetchall()
        if not rows:
            raise ValueError("Upload intent has no requests")
        lines = [self.line(call_id, json.loads(payload)["body"]) for call_id, payload in rows]
        group.update(
            state="UPLOADING",
            upload_started_at=stamp(),
            upload_attempts=group.get("upload_attempts", 0) + 1,
            count=len(rows),
        )
        self.save(group)
        value = self.request(
            "POST",
            "files",
            files={
                "file": (
                    "porturun-" + group["id"] + ".jsonl",
                    "\n".join(lines).encode(),
                    "application/jsonl",
                )
            },
            data={
                "purpose": "batch",
                "expires_after[anchor]": "created_at",
                "expires_after[seconds]": "172800",
            },
        ).json()
        if not isinstance(value["id"], str) or not value["id"]:
            raise ValueError("Invalid provider file")
        group.update(file=value["id"], state="READY")
        self.save(group)

    def tick_group(self, group, allow_submit):
        try:
            expired = self.db.execute(
                "SELECT id,payload FROM llm_batch_items WHERE batch_id=?", (group["id"],)
            ).fetchall()
            for call_id, payload in expired:
                if json.loads(payload)["expires"] <= stamp():
                    self.apply(group, call_id, error="llm_outcome_unknown")
            if (
                expired
                and not self.db.execute(
                    "SELECT 1 FROM llm_batch_items WHERE batch_id=?", (group["id"],)
                ).fetchone()
                and group["state"] != "CLEANUP"
            ):
                if group["batch"]:
                    self.request("POST", "batches/" + group["batch"] + "/cancel")
                group["state"] = "CLEANUP"
                self.save(group)
            if group["state"] == "BUILDING":
                if (
                    not allow_submit
                    or group["count"] == 0
                    or (
                        group["count"] < group["limit"]
                        and not group.get("sealed")
                        and group["bytes"] < MAX_BATCH_BYTES
                        and datetime.fromisoformat(group["created"])
                        > utcnow() - timedelta(seconds=30)
                    )
                ):
                    return
                self.upload(group)
            if group["state"] == "UPLOADING":
                if group.get("file") or group.get("batch"):
                    raise ValueError("Upload intent already has a provider object")
                found = self.find_remote(
                    "files",
                    lambda f: f.get("filename") == "porturun-" + group["id"] + ".jsonl",
                    purpose="batch",
                )
                if not found:
                    started = datetime.fromisoformat(
                        group.get("upload_started_at", group["created"])
                    )
                    if not allow_submit or utcnow() - started < UPLOAD_RECOVERY_DELAY:
                        return
                    # Only an exhaustive successful lookup permits upload retry.
                    # CREATING/SUBMITTED never use this path: inference creation
                    # with an unknown outcome must keep its existing dedup guard.
                    self.upload(group)
                else:
                    group.update(file=found["id"], state="READY")
                    self.save(group)
            if group["state"] == "READY" and allow_submit:
                group["state"] = "CREATING"
                self.save(group)
                response = self.request(
                    "POST",
                    "batches",
                    json={
                        "input_file_id": group["file"],
                        "endpoint": "/v1/responses",
                        "completion_window": "24h",
                        "metadata": {"porturun_batch_key": group["id"]},
                        "output_expires_after": {"anchor": "created_at", "seconds": 86400},
                    },
                )
                group.update(batch=response.json()["id"], state="SUBMITTED")
                self.stats["batch_submitted"] = (
                    self.stats.get("batch_submitted", 0) + group["count"]
                )
                self.save(group)
            if group["state"] == "CREATING":
                found = self.find_remote(
                    "batches",
                    lambda b: (
                        b.get("metadata", {}).get("porturun_batch_key") == group["id"]
                        and b.get("input_file_id") == group["file"]
                    ),
                )
                if not found:
                    return  # 결과 불명 생성 요청을 반복하지 않는다.
                group.update(batch=found["id"], state="SUBMITTED")
                self.save(group)
            if group["state"] == "SUBMITTED":
                value = self.request("GET", "batches/" + group["batch"]).json()
                if value["status"] not in {"completed", "failed", "expired", "cancelled"}:
                    return
                group.update(
                    state="RESULTS",
                    result={
                        k: value[k]
                        for k in (
                            "status",
                            "request_counts",
                            "output_file_id",
                            "error_file_id",
                            "errors",
                        )
                        if k in value
                    },
                )
                self.save(group)
            if group["state"] == "RESULTS":
                self.results(group)
            if group["state"] == "CLEANUP":
                for field in ("file", "output_file_id", "error_file_id"):
                    file_id = group.get(field)
                    if file_id:
                        self.request("DELETE", "files/" + file_id)
                        group[field] = None
                        self.save(group)
                self.db.execute("DELETE FROM llm_batch_groups WHERE id=?", (group["id"],))
                self.db.commit()
        except httpx.HTTPStatusError as exc:
            # 4xx가 명시적으로 생성/업로드 거부했을 때만 다른 경로로 풀 수 있다.
            if (
                exc.request.method == "POST"
                and exc.request.url.path in {"/v1/files", "/v1/batches"}
                and exc.response.status_code in {400, 401, 403, 404, 422, 429}
                and group["state"]
                in {
                    "CREATING",
                    "UPLOADING",
                }
            ):
                group.update(
                    state="RESULTS",
                    result={
                        "status": "failed",
                        "request_counts": {"completed": 0, "failed": 0},
                        "error": "llm_rate_limited"
                        if exc.response.status_code == 429
                        else "llm_auth_failed"
                        if exc.response.status_code in {401, 403}
                        else "llm_batch_rejected",
                    },
                )
                self.save(group)
                self.cache.set("batch-disabled", True, days=15 / 1440)
                self.results(group)
        except (httpx.HTTPError, ValueError, KeyError):
            # 영속 intent를 조회해서 회수한다. 불명한 제출을 다시 보내지 않는다.
            return

    def apply(self, group, call_id, value=None, error=None):
        row = self.db.execute(
            "SELECT payload FROM llm_batch_items WHERE id=? AND batch_id=?", (call_id, group["id"])
        ).fetchone()
        if not row:
            return
        item = json.loads(row[0])
        measurement = item["measurement"]
        if value and isinstance(value.get("response"), dict):
            response = value["response"]
            outcome = self.llm.decode(
                httpx.Response(
                    response["status_code"],
                    json=response.get("body"),
                    headers={"x-request-id": response.get("request_id") or ""},
                    request=httpx.Request("POST", "https://api.openai.com/v1/responses"),
                ),
                measurement,
            )
        else:
            measurement["status"] = "UNKNOWN" if error == "llm_outcome_unknown" else "FAILED"
            if error in {"llm_batch_rejected", "llm_rate_limited", "llm_auth_failed"}:
                measurement["executed"] = False
            outcome = CallOutcome(
                json.dumps(measurement), None, LLMError(error or "llm_request_failed")
            )
        if relation_retention_days(item["record"]) > 0:
            self.stage(outcome, item["record"])
        self.llm.observe(json.loads(outcome.measurement))
        state = self.ledger.state(measurement["fingerprint"])
        state.pop("batch_pending", None)
        if error == "llm_outcome_unknown":
            state["terminal_reason"] = error
        self.ledger.save_state(measurement["fingerprint"], state)
        page = self.store.job(item["run_id"], item["page"])
        if page:
            page.pop("retry_at", None)
            page.pop("retry_reason", None)
            page["analysis_result_ready"] = True
            self.store.save_job(item["run_id"], page)
        self.stats["batch_completed" if not outcome.error else "batch_failed"] = (
            self.stats.get("batch_completed" if not outcome.error else "batch_failed", 0) + 1
        )
        self.db.execute("DELETE FROM llm_batch_items WHERE id=?", (call_id,))
        self.db.commit()

    def results(self, group):
        result = group["result"]
        for field in ("output_file_id", "error_file_id"):
            file_id = result.get(field)
            if file_id:
                group[field] = file_id
                self.save(group)
                # Streaming 응답. 줄별 원장과 stage 저장이 완료되면 같은 파일 재수신도 안전하다.
                with self.llm.client.stream(
                    "GET",
                    "https://api.openai.com/v1/files/" + file_id + "/content",
                    headers={"Authorization": "Bearer " + self.llm.key},
                ) as response:
                    if response.status_code == 404:
                        continue  # TTL 삭제 뒤 결과는 UNKNOWN으로 보존하고 다시 과금하지 않는다.
                    response.raise_for_status()
                    for line in response.iter_lines():
                        if line:
                            value = json.loads(line)
                            self.apply(group, value["custom_id"], value)
        counts = result.get("request_counts", {})
        unexecuted = (
            result["status"] == "failed"
            and counts.get("completed") == 0
            and counts.get("failed") == 0
        )
        if unexecuted:
            # 제공자 비동기 검증/queued-token 거부도 같은 Batch에 반복 제출하지 않는다.
            self.cache.set("batch-disabled", True, days=15 / 1440)
        error = result.get("error", "llm_batch_rejected")
        codes = json.dumps(result.get("errors", {})).lower()
        if any(code in codes for code in ("token_limit", "enqueued_tokens", "rate_limit", "quota")):
            error = "llm_rate_limited"
        for (call_id,) in self.db.execute(
            "SELECT id FROM llm_batch_items WHERE batch_id=?", (group["id"],)
        ).fetchall():
            self.apply(group, call_id, error=error if unexecuted else "llm_outcome_unknown")
        group.pop("result", None)
        group["state"] = "CLEANUP"
        self.save(group)
        self.stats["batch_pending"] = self.db.execute(
            "SELECT count(*) FROM llm_batch_items"
        ).fetchone()[0]
