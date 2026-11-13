"""Admin 요청만 실행하는 독립 수집기. DB·관리자 자격 증명 없이 내부 API에 등록한다."""

from __future__ import annotations

import json
import os
import signal
import sqlite3
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from automation.collector import config
from automation.collector.research import APIError
from automation.collector.research_store import Store, stamp
from automation.collector.supply_funnel import LOCAL_SUPPLY_COUNTERS
from automation.collector.youtube_client import build_client
from automation.ppl_policy import POLICY_VERSION


class RemoteFailure(Exception):
    def __init__(self, status=None, operation=None):
        self.status, self.operation = status, operation
        super().__init__("internal_api_error")


class Stopped(Exception):
    pass


class Interrupted(Exception):
    """프로세스 교체 시 남은 작업을 다음 worker에 인계한다."""


def sqlite_diagnostics(exc):
    if not isinstance(exc, sqlite3.Error):
        return {}
    value = {
        "sqlite_errorcode": getattr(exc, "sqlite_errorcode", None),
        "sqlite_errorname": getattr(exc, "sqlite_errorname", None),
    }
    trace = exc.__traceback__
    if trace:
        while trace.tb_next:
            trace = trace.tb_next
        value["location"] = f"{Path(trace.tb_frame.f_code.co_filename).name}:{trace.tb_lineno}"
    return value


SHUTDOWN = threading.Event()


class LeaseHeartbeat:
    """긴 외부 요청 중에도 임대를 갱신한다. 저장소는 주 스레드만 접근한다."""

    def __init__(self, callback, stats, interval=30):
        self.callback, self.stats, self.interval = callback, dict(stats), interval
        self.sent = 0
        self.checkpoint = None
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
            if SHUTDOWN.is_set():
                raise Interrupted()
            self.stats = dict(stats)
            now = time.monotonic()
            if checkpoint is None:
                checkpoint = self.checkpoint
            if checkpoint != self.checkpoint or now - self.sent >= self.interval:
                self.callback(self.stats, checkpoint)
                self.checkpoint = dict(checkpoint) if checkpoint else None
                self.sent = now

    def _run(self):
        while not self.stopped.wait(self.interval):
            try:
                with self.lock:
                    self.callback(dict(self.stats), self.checkpoint)
                    self.sent = time.monotonic()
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
                    raise RemoteFailure(response.status_code, operation)
            except (httpx.HTTPError, ValueError):
                pass
            if attempt < 2:
                time.sleep(2**attempt)
        raise RemoteFailure(operation=operation)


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
                        automatic_budget = budget if hasattr(budget, "succeeded") else None
                        resource_name = name

                        def execute(self):
                            request_id = budget.before(name, parameters)
                            try:
                                value = request.execute()
                            except Exception as exc:
                                if hasattr(budget, "finish_request"):
                                    budget.finish_request(request_id, exc)
                                raise
                            if hasattr(budget, "finish_request"):
                                budget.finish_request(request_id)
                            return value

                    return Request()

            return Resource()

        return resource


def capabilities():
    return {
        "analysis_protocol_version": 4,
        "paid_discovery_version": 1,
        "policy_version": POLICY_VERSION,
        "video_links_version": 2,
        "refresh_feed_version": 1,
        "advertiser_identity_version": 2,
        "automatic_ready": bool(os.getenv("RESEARCH_OPENAI_API_KEY", ""))
        and os.getenv("RESEARCH_LLM_APPROVED", "false").lower() == "true",
    }


def public_progress(stats):
    """추가 로컬 진단은 이전 서버의 정수 heartbeat 계약에 섞지 않는다."""
    return {key: value for key, value in stats.items() if key not in LOCAL_SUPPLY_COUNTERS}


def process(
    remote, job, directory, settings, client_factory=build_client, *, purged_directories=None
):
    if purged_directories is None:
        purged_directories = set()
    if job["kind"] == "automatic":
        from automation.collector.automatic_worker import run_automatic

        credentials = {"job_id": job["id"], "lease_token": job["lease_token"]}
        checkpoint = job.get("checkpoint", {})
        baseline = dict(job.get("stats", {}))

        def reported_stats(stats):
            # 이번 점유의 카운터는 매 보고마다 같은 기준값에 더한다.
            # 대기열 크기·동시성처럼 현재 상태인 값은 누적하지 않는다.
            gauges = {
                "analysis_pending",
                "analysis_retrying",
                "analysis_inflight",
                "analysis_concurrency",
                "batch_pending",
                "discovered",
                "uploads_channels",
                "uploads_backfill_completed",
                "uploads_backfill_pending",
                "channel_seed_inflight",
            }
            values = {**public_progress(baseline), "analysis_inflight": 0}
            for key, value in public_progress(stats).items():
                previous = baseline.get(key, 0)
                values[key] = (
                    value
                    if key in gauges
                    else max(previous, value)
                    if key == "analysis_peak_inflight"
                    else previous + value
                )
            return values

        def heartbeat(stats, value=None):
            if value:
                checkpoint.update(value)
            response = remote.post(
                "heartbeat",
                {
                    **credentials,
                    **capabilities(),
                    "checkpoint": checkpoint,
                    "stats": reported_stats(stats),
                },
            )
            Path("/tmp/collector-progress").write_text(str(time.time()))
            if response.get("stop"):
                raise Stopped()
            budget.analysis_paused = bool(response.get("analysis_paused"))
            budget.analysis_control_id = response.get("analysis_control_id", "")

        from automation.collector.automatic_limits import AutomaticBudget

        budget = AutomaticBudget(heartbeat)
        interrupted = False
        with LeaseHeartbeat(heartbeat, budget.stats) as pulse:
            budget.heartbeat = pulse
            # 저장소 정리도 임대보다 오래 걸릴 수 있다. 같은 checkpoint로 갱신하며
            # 원문 정리·잠금·클라이언트 준비부터 heartbeat의 보호를 받는다.
            try:
                pulse(budget.stats, checkpoint)
                with (
                    Store(Path(directory) / "automatic") as store,
                    store.locked(purge=store.directory not in purged_directories),
                ):
                    if store.directory not in purged_directories:
                        purge_outbox(store)
                    purged_directories.add(store.directory)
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
            except Interrupted:
                # 이전 서버도 이해하는 종료 상태를 사용한다. 새 서버는 같은
                # 작업을 즉시 인계하고, 이전 서버는 기존 부분 작업 예약을 따른다.
                status, reason, interrupted = "PARTIAL", "network_error", True
            except sqlite3.OperationalError as exc:
                code = getattr(exc, "sqlite_errorcode", 0) & 255
                if code not in {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED}:
                    raise
                # 읽기 점검/백업과의 일시 경합은 같은 체크포인트를 인계한다.
                status, reason, interrupted = "PARTIAL", "network_error", True
                print(json.dumps({"stage": "sqlite", **sqlite_diagnostics(exc)}), flush=True)
            except APIError as exc:
                status, reason = _api_failure_outcome(exc)
                # APIError는 허용된 오류 코드만 보관한다. URL/키/원문은 출력하지 않는다.
                print(json.dumps({"stage": "youtube", **exc.diagnostics}), flush=True)
        remote.post(
            "finish",
            {
                **credentials,
                "status": status,
                "reason": reason,
                "stats": reported_stats(budget.stats),
                **({"interrupted": True} if interrupted else {}),
            },
        )
        return
    # 종료된 수집·기업 조사 작업은 외부 요청과 outbox 재전송 없이 닫는다.
    # SQLite 원문·영수증은 삭제하지 않고 기존 만료/복구 절차에 맡긴다.
    remote.post(
        "finish",
        {
            "job_id": job["id"],
            "lease_token": job["lease_token"],
            "status": "STOPPED",
            "reason": "retired_workflow",
        },
    )


def purge_outbox(store):
    store.connection.execute(
        "CREATE TABLE IF NOT EXISTS outbox (id TEXT PRIMARY KEY, content BLOB, digest TEXT, expires_at TEXT)"
    )
    store.connection.execute("DELETE FROM outbox WHERE expires_at<=?", (stamp(),))
    store.connection.commit()


def purge(directory):
    purged = set()
    for database in Path(directory).glob("*/jobs.sqlite3"):
        store = Store(database.parent)
        try:
            with store.locked():
                purge_outbox(store)
                purged.add(store.directory)
        except RuntimeError:
            pass
        finally:
            store.connection.close()
    return purged


def main():
    for name in (signal.SIGTERM, signal.SIGINT):
        signal.signal(name, lambda *_: SHUTDOWN.set())
    settings = config.load_settings()
    remote = Remote(os.getenv("RESEARCH_API_ORIGIN", ""), os.getenv("RESEARCH_API_TOKEN", ""))
    directory = os.getenv("RESEARCH_DATA_DIR", "/state")
    purged = None
    purged_directories = set()
    while not SHUTDOWN.is_set():
        job = None
        try:
            poll_started = time.monotonic()
            cleanup_due = purged is None or poll_started - purged >= 3600
            if cleanup_due:
                purged_directories.clear()
            job = remote.post("claim", capabilities())
            Path("/tmp/collector-progress").write_text(str(time.time()))
            if job:
                # The claimed store is cleaned under its lease heartbeat in process().
                # A large startup cleanup must not precede job ownership/liveness.
                process(remote, job, directory, settings, purged_directories=purged_directories)
                if cleanup_due and purged_directories:
                    purged = poll_started
            elif cleanup_due:
                purged_directories.update(purge(directory))
                purged = time.monotonic()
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
            print(
                json.dumps(
                    {
                        "stage": "collector",
                        "reason": "worker_error",
                        "type": type(exc).__name__,
                        **(
                            {"operation": exc.operation, "http_status": exc.status}
                            if isinstance(exc, RemoteFailure)
                            else {}
                        ),
                        **sqlite_diagnostics(exc),
                    }
                )
            )
            SHUTDOWN.wait(30)
        SHUTDOWN.wait(5)


if __name__ == "__main__":
    main()
