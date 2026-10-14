from unittest.mock import Mock

import pytest

from automation.collector.automatic_analysis import description_evidence
from automation.collector.automatic_worker import AutomaticCache
from automation.collector.publication_priority import PublicationPriority
from automation.collector.research_store import Store
from automation.collector.tests.test_automatic import queue, record


@pytest.mark.parametrize(
    ("source_wait", "llm_wait", "expected"),
    [(False, False, "ABCDEFGHIJK"), (True, False, "SECONDVID12"), (True, True, "ABCDEFGHIJK")],
)
def test_new_llm_inputs_progress_alongside_cached_replays(
    tmp_path, source_wait, llm_wait, expected
):
    with Store(tmp_path) as store:
        run, _ = queue(store, [record(), {**record(), "video_id": "SECONDVID12"}])
        cache = AutomaticCache(store)
        cache.set("advertisers:legacy-result", {"advertisers": [{"name": "브랜드A"}]})
        page = store.job(run["id"], "analysis:ABCDEFGHIJK")
        page["analysis_fingerprint"] = "legacy-result"
        store.save_job(run["id"], page)
        store.index_jobs(run["id"])
        before = list(store.connection.execute("SELECT * FROM jobs"))
        selected = store.next_analysis(run, sources_blocked=source_wait, llm_blocked=llm_wait)
        assert selected["records"][0]["video_id"] == expected
        assert list(store.connection.execute("SELECT * FROM jobs")) == before
        # 진행 중인 LLM과 무관하게 확정 영수증은 항상 먼저 접수한다.
        page["outbox"] = {"key": "confirmed-receipt"}
        store.save_job(run["id"], page)
        assert store.next_analysis(run, sources_blocked=source_wait, llm_blocked=llm_wait)[
            "outbox"
        ] == {"key": "confirmed-receipt"}


def test_public_videos_yield_to_unpublished_descriptions_without_changing_jobs(tmp_path):
    with Store(tmp_path) as store:
        videos = [record(), {**record(), "video_id": "SECONDVID12"}]
        run, _ = queue(store, videos)
        before = list(store.connection.execute("SELECT * FROM jobs"))
        cache, remote = AutomaticCache(store), Mock()
        store.index_jobs(run["id"])
        remote.post.return_value = {"public_video_ids": [videos[0]["video_id"]]}
        priority = PublicationPriority(store, cache, remote, {}, run["id"], True)
        priority.tick()
        assert priority.counts == {"checked": 2, "already_public": 1, "unpublished": 1}
        selected = store.next_analysis(run, sources_blocked=True)
        assert selected["records"][0]["video_id"] == "SECONDVID12"
        assert list(store.connection.execute("SELECT * FROM jobs")) == before
        assert store.next_analysis(run, sources_blocked=True, excluded=(selected["key"],)) is None


def test_old_server_contract_does_not_call_new_status_endpoint(tmp_path):
    with Store(tmp_path) as store:
        run, _ = queue(store, [record()])
        remote = Mock()
        PublicationPriority(store, AutomaticCache(store), remote, {}, run["id"], False).tick()
        remote.post.assert_not_called()


def test_promotional_description_is_ready_but_comment_only_signpost_waits():
    assert description_evidence({"description": "브랜드A 추천 혜택을 확인하세요."})
    assert description_evidence({"description": "브랜드A 구매: https://brand.example"})
    assert not description_evidence({"description": "자세한 광고 안내는 댓글에 있어요."})


def test_secure_expiry_removes_original_text_without_database_rewrite(tmp_path):
    from datetime import timedelta

    from automation.collector.research_store import utcnow

    marker = "EXPIRED_ORIGINAL_937bd70e_" * 200
    with Store(tmp_path) as store:
        assert store.connection.execute("PRAGMA secure_delete").fetchone() == (1,)
        store.save_video(
            {
                **record(),
                "description": marker,
                "fetched_at": (utcnow() - timedelta(days=31)).isoformat(),
            }
        )
        store.save_video({**record(), "video_id": "RETAINED001"})
        store.purge()
        assert store.video("ABCDEFGHIJK") is None
        assert store.video("RETAINED001")["description"] == record()["description"]
        assert marker.encode() not in (tmp_path / "jobs.sqlite3").read_bytes()


def test_unpublished_status_is_reused_until_expiry(tmp_path):
    with Store(tmp_path) as store:
        run, _ = queue(store, [record()])
        cache, remote = AutomaticCache(store), Mock()
        store.index_jobs(run["id"])
        remote.post.return_value = {"public_video_ids": []}
        priority = PublicationPriority(store, cache, remote, {}, run["id"], True)
        priority.tick()
        for _ in range(3):
            priority.cursor, priority.next_poll = 0, 0
            priority.tick()
        assert remote.post.call_count == 1
        assert priority.counts["checked"] == 1
        store.connection.execute(
            "UPDATE automatic_cache SET expires='0000' WHERE key LIKE 'public-video:%'"
        )
        store.connection.commit()
        priority.cursor, priority.next_poll = 0, 0
        priority.tick()
        assert remote.post.call_count == 2
        assert priority.counts["checked"] == 2
