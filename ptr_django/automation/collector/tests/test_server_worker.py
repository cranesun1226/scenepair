import copy
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from automation.collector.research import APIError
from automation.collector.research_store import Store, utcnow
from automation.collector.server_worker import (
    Budget,
    LimitedClient,
    RemoteFailure,
    Stopped,
    process,
    purge,
)
from automation.collector.server_worker import (
    collect as collect_real,
)


def collect(*args, **kwargs):
    kwargs.setdefault("extraction", True)
    return collect_real(*args, **kwargs)


class API:
    def __init__(self):
        self.calls = []

    def resource(self, name):
        def listing(**params):
            self.calls.append((name, params))
            if name == "search":
                body = {"items": [{"id": {"videoId": "ABCDEFGHIJK"}}]}
            elif name == "channels":
                body = {"items": [{"contentDetails": {"relatedPlaylists": {"uploads": "uploads"}}}]}
            elif name == "playlistItems":
                body = {"items": [{"contentDetails": {"videoId": "LMNOPQRSTUV"}}]}
            elif params["part"] == "brandPartner":
                body = {"items": []}
            else:
                body = {
                    "items": [
                        {
                            "id": key,
                            "snippet": {
                                "channelId": "UC-example",
                                "title": "유료 광고 영상" if key == "ABCDEFGHIJK" else "일반 영상",
                                "description": "브랜드의 유료광고 포함",
                                "publishedAt": (utcnow() - timedelta(minutes=1)).isoformat(),
                            },
                            "paidProductPlacementDetails": {
                                "hasPaidProductPlacement": key == "ABCDEFGHIJK"
                            },
                        }
                        for key in params["id"].split(",")
                    ]
                }
            return Mock(execute=Mock(return_value=body))

        return SimpleNamespace(list=listing)

    def __getattr__(self, name):
        return lambda: self.resource(name)


class Remote:
    def __init__(self):
        self.calls = []
        self.fail_batch = False

    def post(self, operation, payload):
        self.calls.append((operation, copy.deepcopy(payload)))
        if operation == "batches" and self.fail_batch:
            self.fail_batch = False
            raise RemoteFailure()
        return {"stop": False}


def researcher():
    return SimpleNamespace(investigate=lambda row: (row, None))


def run(store):
    now = utcnow()
    value = store.new_run(
        now - timedelta(days=30),
        now + timedelta(minutes=1),
        store.directory / "exports",
    )
    store.save_job(
        value["id"],
        {
            "key": "search:0",
            "stage": "search",
            "query": "식품 유료광고",
            "paid": False,
            "since": value["since"],
            "until": value["until"],
            "done": False,
        },
    )
    return value


def test_streams_paid_candidate_and_skips_unmarked_channel_videos(tmp_path):
    store = Store(tmp_path)
    value, api, emitted = run(store), API(), []
    budget = Budget(lambda _: None)
    result = collect(store, value, LimitedClient(api, budget), researcher(), budget, emitted.extend)
    assert result == ("COMPLETE", "")
    import json
    import zipfile

    candidates = []
    for path in emitted:
        with zipfile.ZipFile(path) as archive:
            candidates.extend(
                json.loads(line) for line in archive.read("candidates.jsonl").splitlines()
            )
    assert [row["video_id"] for row in candidates] == ["ABCDEFGHIJK"]
    assert budget.stats["videos"] == 1


@pytest.mark.parametrize(
    "kwargs,resource,params",
    [
        ({"max_api": 0}, "search", {}),
        ({"max_search": 0}, "search", {}),
        (
            {"max_videos": 1},
            "videos",
            {"part": "snippet", "id": "ABCDEFGHIJK,LMNOPQRSTUV"},
        ),
        ({"seconds": 0}, "search", {}),
    ],
)
def test_limits_stop_before_external_request(kwargs, resource, params):
    api = API()
    limited = LimitedClient(api, Budget(lambda _: None, **kwargs))
    with pytest.raises(APIError, match="budget_exhausted"):
        getattr(limited, resource)().list(**params).execute()


def test_partial_run_retains_page_checkpoint_and_resumes(tmp_path):
    store, api = Store(tmp_path), API()
    value = run(store)
    budget = Budget(lambda _: None, max_api=1)
    assert collect(
        store, value, LimitedClient(api, budget), researcher(), budget, lambda _: None
    ) == ("PARTIAL", "budget_exhausted")
    assert store.jobs(value["id"])[0]["pending_ids"] == ["ABCDEFGHIJK"]
    resumed = Budget(lambda _: None)
    assert collect(
        store, value, LimitedClient(api, resumed), researcher(), resumed, lambda _: None
    ) == ("COMPLETE", "")
    assert len([call for call in api.calls if call[0] == "search"]) == 1


def test_stopped_collection_preserves_jobs(tmp_path):
    store = Store(tmp_path)
    value = run(store)

    def stop(_):
        raise Stopped()

    budget = Budget(stop)
    assert collect(
        store, value, LimitedClient(API(), budget), researcher(), budget, lambda _: None
    ) == ("STOPPED", "operator_stopped")
    assert not store.jobs(value["id"])[0]["done"]


def test_outbox_replays_unacknowledged_batch_before_more_requests(tmp_path, monkeypatch):
    monkeypatch.setenv("YOUTUBE_EXTRACTION_APPROVED", "true")
    monkeypatch.delenv("NAVER_SEARCH_CLIENT_ID", raising=False)
    monkeypatch.delenv("NAVER_SEARCH_CLIENT_SECRET", raising=False)
    import uuid

    remote = Remote()
    job = {
        "id": str(uuid.uuid4()),
        "kind": "research",
        "options": {"days": 30, "terms": ["식품"], "policy_version": 2},
        "lease_token": str(uuid.uuid4()),
        "checkpoint": {},
    }
    remote.fail_batch = True
    with pytest.raises(RemoteFailure):
        process(
            remote,
            job,
            tmp_path,
            SimpleNamespace(youtube_api_key="synthetic"),
            lambda _: API(),
        )
    checkpoint = [payload["checkpoint"] for op, payload in remote.calls if op == "heartbeat"][-1]
    original = [payload for op, payload in remote.calls if op == "batches"][0]
    job["checkpoint"] = checkpoint
    process(
        remote,
        job,
        tmp_path,
        SimpleNamespace(youtube_api_key="synthetic"),
        lambda _: API(),
    )
    replay = [payload for op, payload in remote.calls if op == "batches"][1]
    assert replay["key"] == original["key"]
    assert replay["digest"] == original["digest"]
    assert remote.calls[-1][0] == "finish"
    assert remote.calls[-1][1]["status"] == "COMPLETE"
    assert not list((tmp_path / job["id"] / "exports").glob("*.zip"))


def test_idle_purge_clears_expired_outbox_and_api_raw(tmp_path):
    directory = tmp_path / "job"
    store = Store(directory)
    store.connection.execute(
        "CREATE TABLE outbox (id TEXT PRIMARY KEY, content BLOB, digest TEXT, expires_at TEXT)"
    )
    old = (utcnow() - timedelta(days=31)).isoformat()
    store.connection.execute("INSERT INTO outbox VALUES ('batch', X'01','digest',?)", (old,))
    store.save_video({"video_id": "ABCDEFGHIJK", "fetched_at": old})
    store.connection.commit()
    store.connection.close()
    purge(tmp_path)
    reopened = Store(directory)
    assert reopened.connection.execute("SELECT count(*) FROM outbox").fetchone()[0] == 0
    assert reopened.video("ABCDEFGHIJK") is None


def test_industries_and_channels_take_alternating_turns(tmp_path):
    from automation.collector.research import start_jobs

    store, api = Store(tmp_path), API()
    now = utcnow()
    value = store.new_run(now - timedelta(days=30), now, store.directory / "exports")
    start_jobs(store, value, ["식품", "게임", "건강"])
    budget = Budget(lambda _: None)
    assert collect(
        store, value, LimitedClient(api, budget), researcher(), budget, lambda _: None
    ) == ("COMPLETE", "")
    queries = [params["q"] for name, params in api.calls if name == "search"]
    assert queries[:3] == ["식품 유료광고", "게임 유료광고", "건강 유료광고"]
    stages = [name for name, _ in api.calls if name in {"search", "playlistItems"}]
    assert stages and set(stages) == {"search"}


def test_company_search_shares_total_api_budget(monkeypatch):
    from automation.collector.company_research import CompanyResearch

    budget = Budget(lambda _: None, max_api=0)
    researcher = CompanyResearch(
        "synthetic",
        "synthetic",
        search_approved=True,
        before_api=lambda: budget.before("naver", {}),
    )
    with pytest.raises(APIError, match="budget_exhausted"):
        researcher.search("브랜드")


def test_quota_error_finishes_partial_and_keeps_unfinished_search(tmp_path):
    import json

    from googleapiclient.errors import HttpError
    from httplib2 import Response

    store = Store(tmp_path)
    value = run(store)
    api = API()
    failure = HttpError(
        Response({"status": "403"}),
        json.dumps({"error": {"errors": [{"reason": "quotaExceeded"}]}}).encode(),
    )
    api.resource = lambda _: SimpleNamespace(
        list=lambda **_: Mock(execute=Mock(side_effect=failure))
    )
    budget = Budget(lambda _: None)
    assert collect(
        store, value, LimitedClient(api, budget), researcher(), budget, lambda _: None
    ) == ("PARTIAL", "quotaExceeded")
    assert not store.jobs(value["id"])[0]["done"]
    assert budget.stats["search_calls"] == 1


def test_search_budget_is_shared_with_company_search():
    budget = Budget(lambda _: None, max_search=1)
    budget.before("search", {})
    with pytest.raises(APIError, match="budget_exhausted"):
        budget.before("naver", {})
    assert budget.stats["search_calls"] == 1


def test_partial_supplementary_research_streams_discovered_brand_and_resumes(tmp_path):
    store, api = Store(tmp_path), API()
    value, emitted = run(store), []
    investigate = Mock(side_effect=APIError("budget_exhausted"))
    limited = LimitedClient(api, Budget(lambda _: None))
    result = collect(
        store,
        value,
        limited,
        SimpleNamespace(investigate=investigate),
        limited.budget,
        emitted.extend,
    )
    assert result == ("PARTIAL", "budget_exhausted")
    assert emitted and store.jobs(value["id"])[0]["pending_ids"]
    calls_before = len([name for name, _ in api.calls if name == "videos"])
    resumed = Budget(lambda _: None)
    assert collect(
        store, value, LimitedClient(api, resumed), researcher(), resumed, emitted.extend
    ) == ("COMPLETE", "")
    assert len([name for name, _ in api.calls if name == "search"]) == 1
    # The fetched page survives the pause; only the newly found channel needs details.
    assert len([name for name, _ in api.calls if name == "videos"]) == calls_before


def test_disabled_filter_makes_no_external_calls(tmp_path):
    api = API()
    store = Store(tmp_path)
    value = run(store)
    budget = Budget(lambda _: None)
    assert collect_real(
        store, value, LimitedClient(api, budget), researcher(), budget, lambda _: None, False
    ) == ("FAILED", "extraction_not_approved")
    assert api.calls == []


def test_legacy_outbox_is_not_replayed(tmp_path, monkeypatch):
    monkeypatch.setenv("YOUTUBE_EXTRACTION_APPROVED", "true")
    import uuid

    remote = Remote()
    job = {
        "id": str(uuid.uuid4()),
        "lease_token": str(uuid.uuid4()),
        "kind": "research",
        "options": {"days": 30},
        "checkpoint": {},
    }
    process(
        remote,
        job,
        tmp_path,
        SimpleNamespace(youtube_api_key="synthetic"),
        lambda _: pytest.fail("구버전 작업에서 API를 호출하면 안 됩니다"),
    )
    assert [op for op, _ in remote.calls] == ["finish"]
    assert remote.calls[0][1]["reason"] == "policy_changed"


def test_old_checkpoint_cannot_flush_outbox_even_if_job_options_are_new(tmp_path, monkeypatch):
    import uuid

    monkeypatch.setenv("YOUTUBE_EXTRACTION_APPROVED", "true")
    job_id = str(uuid.uuid4())
    store = Store(tmp_path / job_id)
    value = run(store)
    value.pop("policy_version")
    store.save_run(value)
    store.connection.execute(
        "CREATE TABLE outbox (id TEXT PRIMARY KEY, content BLOB, digest TEXT, expires_at TEXT)"
    )
    store.connection.execute(
        "INSERT INTO outbox VALUES ('legacy',X'01','digest',?)",
        ((utcnow() + timedelta(days=1)).isoformat(),),
    )
    store.connection.commit()
    store.connection.close()
    remote = Remote()
    job = {
        "id": job_id,
        "lease_token": str(uuid.uuid4()),
        "kind": "research",
        "options": {"policy_version": 2},
        "checkpoint": {"run_id": value["id"]},
    }
    process(
        remote,
        job,
        tmp_path,
        SimpleNamespace(youtube_api_key="synthetic"),
        lambda _: pytest.fail("구버전 API 호출"),
    )
    assert [op for op, _ in remote.calls] == ["finish"]
    assert remote.calls[0][1]["reason"] == "policy_changed"
    retained = Store(tmp_path / job_id)
    assert (
        retained.connection.execute("SELECT content FROM outbox WHERE id='legacy'").fetchone()[0]
        == b"\x01"
    )


@pytest.mark.parametrize(
    "reason,status,reported",
    [
        ("budget_exhausted", "PARTIAL", "budget_exhausted"),
        ("network_error", "PARTIAL", "network_error"),
        ("temporary_api_error", "PARTIAL", "network_error"),
        ("forbidden", "FAILED", "forbidden"),
    ],
)
def test_enrichment_reports_known_api_failure(tmp_path, monkeypatch, reason, status, reported):
    import uuid

    from automation.collector import server_worker

    remote = Remote()
    job = {
        "id": str(uuid.uuid4()),
        "lease_token": str(uuid.uuid4()),
        "kind": "enrich",
        "options": {},
        "enrichment": {"suggestions": [{"candidate": {}, "suggestion": {}, "website": ""}]},
    }
    monkeypatch.setattr(
        server_worker,
        "CompanyResearch",
        lambda *args, **kwargs: SimpleNamespace(
            investigate=Mock(side_effect=APIError(reason)),
        ),
    )
    process(remote, job, tmp_path, SimpleNamespace(youtube_api_key="synthetic"))
    finish = [payload for op, payload in remote.calls if op == "finish"]
    assert len(finish) == 1
    assert (finish[0]["status"], finish[0]["reason"]) == (status, reported)
    assert finish[0]["stats"]["api_calls"] == 0


@pytest.mark.parametrize("fail_batch", [False, True])
def test_worker_closes_store_after_success_or_transport_failure(tmp_path, monkeypatch, fail_batch):
    import sqlite3
    import uuid

    from automation.collector import server_worker

    opened = []

    def open_store(directory):
        store = Store(directory)
        opened.append(store)
        return store

    monkeypatch.setattr(server_worker, "Store", open_store)
    monkeypatch.setenv("YOUTUBE_EXTRACTION_APPROVED", "true")
    remote = Remote()
    remote.fail_batch = fail_batch
    job = {
        "id": str(uuid.uuid4()),
        "lease_token": str(uuid.uuid4()),
        "kind": "research",
        "options": {"days": 30, "terms": ["식품"], "policy_version": 2},
    }
    if fail_batch:
        with pytest.raises(RemoteFailure):
            process(
                remote, job, tmp_path, SimpleNamespace(youtube_api_key="synthetic"), lambda _: API()
            )
    else:
        process(
            remote, job, tmp_path, SimpleNamespace(youtube_api_key="synthetic"), lambda _: API()
        )
    assert len(opened) == 1
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        opened[0].connection.execute("SELECT 1")
