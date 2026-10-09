"""Admin 요청만 실행하는 독립 수집기. DB·관리자 자격 증명 없이 내부 API에 등록한다."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import threading
import time
import uuid
import zipfile
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from automation.collector import config
from automation.collector.company_research import CompanyResearch
from automation.collector.research import APIError, details, execute, start_jobs
from automation.collector.research_bundle import export_bundle
from automation.collector.research_detector import suggestions
from automation.collector.research_store import Store, stamp, utcnow
from automation.collector.youtube_client import build_client
from automation.ppl_policy import POLICY_VERSION, classify
from automation.ppl_policy import REASONS as FILTER_REASONS


class RemoteFailure(Exception):
    def __init__(self, status=None):
        self.status = status
        super().__init__("internal_api_error")


class Stopped(Exception):
    pass


class LeaseHeartbeat:
    """긴 외부 요청 중에도 임대를 갱신한다. 저장소는 주 스레드만 접근한다."""

    def __init__(self, callback, stats, interval=30):
        self.callback, self.stats, self.interval = callback, stats, interval
        self.lock = threading.Lock()
        self.stopped = threading.Event()
        self.failure = None
        self.thread = threading.Thread(target=self._run, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *args):
        self.stopped.set()
        # 진행 중인 내부 요청을 finish보다 먼저 끝낸다. 요청 자체는 제한 시간이 있다.
        self.thread.join()

    def __call__(self, stats, checkpoint=None):
        with self.lock:
            if self.failure is not None:
                raise self.failure
            self.callback(dict(stats), checkpoint)

    def _run(self):
        while not self.stopped.wait(self.interval):
            try:
                self(self.stats)
            except Exception as exc:
                self.failure = exc
                return


class Remote:
    def __init__(self, origin, token):
        parsed = urlsplit(origin)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
            or parsed.path not in {"", "/"}
            or len(token) < 32
        ):
            raise ValueError("수집 내부 API 설정을 확인해 주세요.")
        self.origin, self.token = origin.rstrip("/"), token

    def post(self, operation, body):
        for attempt in range(3):
            try:
                with httpx.Client(timeout=20, trust_env=False, follow_redirects=False) as client:
                    response = client.post(
                        self.origin + "/internal/advertiser-research/v1/" + operation + "/",
                        json=body,
                        headers={"Authorization": "Bearer " + self.token},
                    )
                if response.status_code == 204:
                    return None
                if response.status_code == 200:
                    return response.json()
                if response.status_code < 500 and response.status_code != 429:
                    raise RemoteFailure(response.status_code)
            except (httpx.HTTPError, ValueError):
                pass
            if attempt < 2:
                time.sleep(2**attempt)
        raise RemoteFailure()


def _api_failure_outcome(error):
    """동일한 재개 가능 오류를 조사·보완 작업에서 같은 종료 상태로 보고한다."""
    partial = error.reason in {
        "budget_exhausted",
        "quotaExceeded",
        "dailyLimitExceeded",
        "network_error",
        "temporary_api_error",
    }
    reason = "network_error" if error.reason == "temporary_api_error" else error.reason
    return ("PARTIAL" if partial else "FAILED"), reason


class Budget:
    def __init__(self, heartbeat, max_api=200, max_search=80, max_videos=1000, seconds=1800):
        self.heartbeat = heartbeat
        self.max_api, self.max_search, self.max_videos = max_api, max_search, max_videos
        self.deadline = time.monotonic() + seconds
        self.stats = {"api_calls": 0, "search_calls": 0, "videos": 0}
        self.ids = set()

    def check(self):
        self.heartbeat(self.stats)
        if time.monotonic() >= self.deadline:
            raise APIError("budget_exhausted")

    def before(self, resource, parameters):
        self.check()
        ids = (
            set(parameters.get("id", "").split(",")) - {""}
            if resource == "videos" and "snippet" in parameters.get("part", "")
            else set()
        )
        if (
            self.stats["api_calls"] >= self.max_api
            or resource in {"search", "naver"}
            and self.stats["search_calls"] >= self.max_search
            or len(self.ids | ids) > self.max_videos
        ):
            raise APIError("budget_exhausted")
        self.stats["api_calls"] += 1
        if resource in {"search", "naver"}:
            self.stats["search_calls"] += 1
        self.ids |= ids
        self.stats["videos"] = len(self.ids)


class LimitedClient:
    def __init__(self, client, budget):
        self.client, self.budget = client, budget

    def __getattr__(self, name):
        def resource():
            original = getattr(self.client, name)()
            budget = self.budget

            class Resource:
                def list(self, **parameters):
                    request = original.list(**parameters)

                    class Request:
                        def execute(self):
                            budget.before(name, parameters)
                            from googleapiclient.errors import HttpError

                            try:
                                return request.execute()
                            except HttpError as exc:
                                failure = getattr(budget, "failed", None)
                                if failure:
                                    try:
                                        reason = json.loads(exc.content)["error"]["errors"][0][
                                            "reason"
                                        ]
                                    except (ValueError, KeyError, IndexError, TypeError):
                                        reason = "api_error"
                                    failure(name, reason)
                                raise

                    return Request()

            return Resource()

        return resource


def collect(store, run, client, researcher, budget, emit):
    """페이지별 작업을 순환하며 완료 페이지를 즉시 전달한다."""
    if run.get("policy_version") != POLICY_VERSION:
        return "FAILED", "policy_changed"
    run["complete"] = False
    candidates, proposed, logos = [], [], {}
    try:
        while True:
            jobs = [job for job in store.jobs(run["id"]) if not job.get("done")]
            if not jobs:
                run["complete"] = True
                run["completed_at"] = stamp()
                store.save_run(run)
                return "COMPLETE", ""
            choices = [row for row in jobs if row["stage"] == "search"]
            if not choices:
                return "FAILED", "policy_changed"
            job = min(
                choices,
                key=lambda row: (
                    row.get("turn", 0),
                    int(row["key"].split(":")[1]) if row["stage"] == "search" else 0,
                    row["key"],
                ),
            )
            run["last_stage"] = job["stage"]
            candidates, proposed, logos = [], [], {}
            budget.check()
            if job.get("pending_ids") is None:
                parameters = {
                    "part": "snippet",
                    "type": "video",
                    "q": job["query"],
                    "relevanceLanguage": "ko",
                    "order": "date",
                    "publishedAfter": job["since"],
                    "publishedBefore": job["until"],
                    "maxResults": 25,
                }
                if job["paid"]:
                    parameters["videoPaidProductPlacement"] = "true"
                if job.get("page_token"):
                    parameters["pageToken"] = job["page_token"]
                response = execute(client.search().list(**parameters))
                ids = [item.get("id", {}).get("videoId") for item in response.get("items", [])]
                job["pending_ids"] = list(
                    dict.fromkeys(i for i in ids if i and re.fullmatch(r"[A-Za-z0-9_-]{11}", i))
                )
                job["pending_token"] = response.get("nextPageToken")
                store.save_job(run["id"], job)
            records, missing = [], []
            for video_id in job["pending_ids"]:
                cached = store.video(video_id)
                if cached:
                    records.append(cached)
                else:
                    missing.append(video_id)
            if missing:
                records.extend(details(client, missing, [job["key"]]))
            candidates, proposed, logos = [], [], {}
            for record in records:
                if record.get("published_at"):
                    from datetime import datetime

                    date = datetime.fromisoformat(record["published_at"].replace("Z", "+00:00"))
                    if (
                        not datetime.fromisoformat(run["since"])
                        <= date
                        <= datetime.fromisoformat(run["until"])
                    ):
                        continue
                old = store.video(record["video_id"])
                record["discovery"] = sorted(
                    set(record["discovery"] + [job["key"]] + (old or {}).get("discovery", []))
                )
                record["discovery_details"] = [
                    {
                        k: job[k]
                        for k in (
                            "stage",
                            "query",
                            "paid",
                            "since",
                            "until",
                            "channel_id",
                        )
                        if k in job
                    }
                ]
                decision = classify(record)
                run.setdefault("screened", {})[record["video_id"]] = decision["reason"]
                budget.stats["ppl_videos"] = sum(not reason for reason in run["screened"].values())
                for reason in FILTER_REASONS:
                    budget.stats["rejected_" + reason] = sum(
                        value == reason for value in run["screened"].values()
                    )
                store.save_run(run)
                detected = suggestions(record, True)
                if not detected:
                    store.forget_video(record["video_id"])
                else:
                    store.save_video(record)
                # 채널 발견은 탐색용이다. 광고 단서가 없는 전체 영상을 등록하지 않는다.
                if detected or (old or {}).get("candidate_exported"):
                    record["candidate_exported"] = True
                    record["refresh_only"] = not bool(detected)
                    if detected:
                        store.save_video(record)
                    candidates.append(record)
                    for suggestion in detected:
                        # Preserve discovered brands even when supplementary research hits a limit.
                        proposed.append(suggestion)
                        budget.check()
                        fingerprint = hashlib.sha256(
                            json.dumps(suggestion, sort_keys=True).encode()
                        ).hexdigest()
                        cached = store.proposal(suggestion["id"], fingerprint)
                        result, logo = cached or researcher.investigate(suggestion)
                        store.save_proposal(result, fingerprint, logo, record["fetched_at"])
                        proposed[-1] = result
                        if logo:
                            logos[result["logo"]["file"]] = logo
            if candidates:
                emit(export_bundle(store, run, candidates, proposed, logos))
            token = job.get("pending_token")
            if token and token in job.get("seen_tokens", []):
                raise APIError("api_error")
            job["done"] = not token
            if token and not job["done"]:
                job.setdefault("seen_tokens", []).append(token)
                job["page_token"] = token
            job.pop("pending_ids", None)
            job.pop("pending_token", None)
            job["turn"] = job.get("turn", 0) + 1
            store.save_job(run["id"], job)
            store.save_run(run)
    except Stopped:
        if candidates:
            emit(export_bundle(store, run, candidates, proposed, logos))
        return "STOPPED", "operator_stopped"
    except APIError as exc:
        if candidates:
            emit(export_bundle(store, run, candidates, proposed, logos))
        return _api_failure_outcome(exc)


def capabilities():
    return {
        "policy_version": POLICY_VERSION,
        "video_links_version": 2,
        "refresh_feed_version": 1,
        "automatic_ready": bool(os.getenv("RESEARCH_OPENAI_API_KEY", ""))
        and os.getenv("RESEARCH_LLM_APPROVED", "false").lower() == "true",
    }


def process(remote, job, directory, settings, client_factory=build_client):
    if job["kind"] == "automatic":
        from automation.collector.automatic_worker import run_automatic

        credentials = {"job_id": job["id"], "lease_token": job["lease_token"]}
        checkpoint = job.get("checkpoint", {})

        def heartbeat(stats, value=None):
            if value:
                checkpoint.update(value)
            response = remote.post(
                "heartbeat",
                {**credentials, **capabilities(), "checkpoint": checkpoint, "stats": stats},
            )
            Path("/tmp/collector-progress").write_text(str(time.time()))
            if response.get("stop"):
                raise Stopped()

        from automation.collector.automatic_limits import AutomaticBudget

        budget = AutomaticBudget(heartbeat)
        with Store(Path(directory) / "automatic") as store, store.locked():
            with LeaseHeartbeat(heartbeat, budget.stats) as pulse:
                budget.heartbeat = pulse
                try:
                    status, reason = run_automatic(
                        remote,
                        job,
                        store,
                        LimitedClient(client_factory(settings.youtube_api_key), budget),
                        budget,
                        pulse,
                    )
                    pulse(budget.stats)
                except Stopped:
                    status, reason = "STOPPED", "operator_stopped"
                except APIError as exc:
                    status, reason = _api_failure_outcome(exc)
            remote.post(
                "finish", {**credentials, "status": status, "reason": reason, "stats": budget.stats}
            )
        return
    if job["kind"] == "research" and (job["options"].get("policy_version") != POLICY_VERSION):
        remote.post(
            "finish",
            {
                "job_id": job["id"],
                "lease_token": job["lease_token"],
                "status": "FAILED",
                "reason": "policy_changed",
            },
        )
        return
    with Store(Path(directory) / job["id"]) as store:
        _process_store(remote, job, store, settings, client_factory)


def _process_store(remote, job, store, settings, client_factory):
    """호출자가 소유한 저장소에서 잠금·전송·종료 처리를 수행한다."""
    credentials = {"job_id": job["id"], "lease_token": job["lease_token"]}
    checkpoint = job.get("checkpoint", {})

    def heartbeat(progress):
        response = remote.post(
            "heartbeat",
            {**credentials, **capabilities(), "checkpoint": checkpoint, "stats": progress},
        )
        Path("/tmp/collector-progress").write_text(str(time.time()))
        if response.get("stop"):
            raise Stopped()

    with store.locked():
        store.connection.execute(
            "CREATE TABLE IF NOT EXISTS outbox (id TEXT PRIMARY KEY, content BLOB, digest TEXT, expires_at TEXT)"
        )
        store.connection.execute("DELETE FROM outbox WHERE expires_at<=?", (stamp(),))
        store.connection.commit()

        def flush():
            for key, content, digest in store.connection.execute(
                "SELECT id,content,digest FROM outbox WHERE content IS NOT NULL ORDER BY rowid"
            ).fetchall():
                remote.post(
                    "batches",
                    {
                        **credentials,
                        "policy_version": POLICY_VERSION,
                        "key": key,
                        "digest": digest,
                        "bundle": base64.b64encode(content).decode(),
                    },
                )
                store.connection.execute("UPDATE outbox SET content=NULL WHERE id=?", (key,))
                store.connection.commit()

        def emit(paths):
            for path in paths:
                content = Path(path).read_bytes()
                digest = hashlib.sha256(content).hexdigest()
                key = str(uuid.uuid5(uuid.NAMESPACE_URL, digest))
                store.connection.execute(
                    "INSERT OR IGNORE INTO outbox VALUES (?,?,?,?)",
                    (
                        key,
                        content,
                        digest,
                        json.loads(zipfile.ZipFile(io.BytesIO(content)).read("manifest.json"))[
                            "expires_at"
                        ],
                    ),
                )
            store.connection.commit()
            flush()
            # 이번에 만든 전송용 ZIP은 성공 응답을 받은 뒤 제거한다.
            for path in paths:
                target = Path(path).resolve()
                if target.is_relative_to(store.directory):
                    target.unlink(missing_ok=True)
                    store.connection.execute("DELETE FROM exports WHERE path=?", (str(target),))
            store.connection.commit()

        if job["kind"] == "research" and checkpoint:
            try:
                checkpoint_run = store.get_run(checkpoint["run_id"])
            except ValueError:
                checkpoint_run = None
            if checkpoint_run and checkpoint_run.get("policy_version") != POLICY_VERSION:
                remote.post(
                    "finish", {**credentials, "status": "FAILED", "reason": "policy_changed"}
                )
                return
        flush()
        budget = Budget(heartbeat)
        researcher = CompanyResearch(
            os.getenv("NAVER_SEARCH_CLIENT_ID", ""),
            os.getenv("NAVER_SEARCH_CLIENT_SECRET", ""),
            os.getenv("RESEARCH_BROWSER", "false").lower() == "true",
            provider=os.getenv("NAVER_SEARCH_PROVIDER", "developers"),
            search_approved=os.getenv("NAVER_SEARCH_APPROVED", "false").lower() == "true",
            before_api=lambda: budget.before("naver", {}),
            deadline=budget.deadline,
        )
        if checkpoint:
            try:
                run = store.get_run(checkpoint["run_id"])
            except ValueError:
                checkpoint.clear()
        if not checkpoint:
            now = utcnow()
            run = store.new_run(
                now - timedelta(days=job["options"].get("days", 30)),
                now,
                store.directory / "exports",
            )
            checkpoint["run_id"] = run["id"]
            if job["kind"] == "research":
                start_jobs(store, run, job["options"]["terms"])
        try:
            heartbeat(budget.stats)
            if job["kind"] == "enrich":
                payload = job["enrichment"]
                candidates, proposed, logos = [], [], {}
                for row in payload["suggestions"]:
                    budget.check()
                    result, logo = researcher.investigate(row["suggestion"], row["website"])
                    candidates.append(row["candidate"])
                    proposed.append(result)
                    if logo:
                        logos[result["logo"]["file"]] = logo
                emit(export_bundle(store, run, candidates, proposed, logos))
                status, reason = (
                    ("PARTIAL", "company_pending")
                    if any(row.get("failures") for row in proposed)
                    else ("COMPLETE", "")
                )
            else:
                client = LimitedClient(client_factory(settings.youtube_api_key), budget)
                status, reason = collect(
                    store,
                    run,
                    client,
                    researcher,
                    budget,
                    emit,
                )
        except Stopped:
            status, reason = "STOPPED", "operator_stopped"
        except APIError as exc:
            status, reason = _api_failure_outcome(exc)
        stats = budget.stats
        remote.post(
            "finish",
            {**credentials, "status": status, "reason": reason, "stats": stats},
        )


def purge(directory):
    for database in Path(directory).glob("*/jobs.sqlite3"):
        store = Store(database.parent)
        try:
            with store.locked():
                store.connection.execute(
                    "CREATE TABLE IF NOT EXISTS outbox (id TEXT PRIMARY KEY, content BLOB, digest TEXT, expires_at TEXT)"
                )
                store.connection.execute("DELETE FROM outbox WHERE expires_at<=?", (stamp(),))
                store.connection.commit()
        except RuntimeError:
            pass
        finally:
            store.connection.close()


def main():
    settings = config.load_settings()
    remote = Remote(os.getenv("RESEARCH_API_ORIGIN", ""), os.getenv("RESEARCH_API_TOKEN", ""))
    directory = os.getenv("RESEARCH_DATA_DIR", "/state")
    purged = 0
    while True:
        job = None
        try:
            if time.monotonic() - purged >= 3600:
                purge(directory)
                purged = time.monotonic()
            job = remote.post("claim", capabilities())
            Path("/tmp/collector-progress").write_text(str(time.time()))
            if job:
                process(remote, job, directory, settings)
        except Exception as exc:
            if job and (not isinstance(exc, RemoteFailure) or exc.status is not None):
                try:
                    remote.post(
                        "finish",
                        {
                            "job_id": job["id"],
                            "lease_token": job["lease_token"],
                            "status": "FAILED",
                            "reason": "worker_error",
                        },
                    )
                except RemoteFailure:
                    pass
            # API 오류 객체·URL·인증값·영상 제목을 출력하지 않는다. 점유 만료 후 재개한다.
            print(json.dumps({"stage": "collector", "reason": "worker_error"}))
            time.sleep(30)
        time.sleep(5)


if __name__ == "__main__":
    main()
