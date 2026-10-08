from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

import pytest

from automation.collector.transcript_source import (
    CachedTranscript,
    TranscriptUnavailable,
    fetch_free_transcript,
)


class Cache:
    def __init__(self):
        self.rows = {}

    def get(self, key):
        return self.rows.get(key)

    def set(self, key, value, days=30):
        self.rows[key] = value


def test_resume_success_is_reused_without_refreshing_source_time():
    cache = Cache()
    source = {"text": "native source", "checked_at": "original"}
    fetch = Mock(return_value=source)
    assert CachedTranscript(cache, fetch)({"video_id": "abcdefghijk"}) == source
    restarted = CachedTranscript(cache, fetch)
    assert restarted({"video_id": "abcdefghijk"}) == source
    assert restarted.last_status == {"state": "SUCCESS", "cache_hit": True}
    assert fetch.call_count == 1


def test_transient_failure_retries_after_backoff_on_restart():
    now = datetime(2026, 10, 8, tzinfo=timezone.utc)
    clock = Mock(return_value=now)
    cache = Cache()
    fetch = Mock(side_effect=[TranscriptUnavailable("transcript_request_failed"), {"text": "ok"}])
    wrapped = CachedTranscript(cache, fetch, now=clock)
    row = {"video_id": "abcdefghijk"}
    with pytest.raises(TranscriptUnavailable):
        wrapped(row)
    assert wrapped.last_status["state"] == "RETRY_PENDING"
    with pytest.raises(TranscriptUnavailable):
        CachedTranscript(cache, fetch, now=clock)(row)
    assert fetch.call_count == 1
    clock.return_value = now + timedelta(seconds=61)
    assert CachedTranscript(cache, fetch, now=clock)(row)["text"] == "ok"
    assert fetch.call_count == 2


def test_provider_block_stops_other_videos_and_does_not_switch_to_paid():
    cache = Cache()
    fetch = Mock(side_effect=TranscriptUnavailable("transcript_ip_blocked"))
    wrapped = CachedTranscript(cache, fetch)
    for video_id in ("abcdefghijk", "lmnopqrstuv"):
        with pytest.raises(TranscriptUnavailable, match="transcript_ip_blocked"):
            wrapped({"video_id": video_id})
    assert fetch.call_count == 1


def test_missing_korean_transcript_is_unavailable_not_advertiser_absent():
    from youtube_transcript_api._errors import NoTranscriptFound

    api = Mock()
    api.fetch.side_effect = NoTranscriptFound("abcdefghijk", ["ko"], "synthetic list")
    with pytest.raises(TranscriptUnavailable, match="transcript_not_found"):
        fetch_free_transcript({"video_id": "abcdefghijk"}, lambda: None, api=api)


def test_error_is_allowlisted_without_provider_message():
    assert str(TranscriptUnavailable("secret upstream URL")) == "transcript_request_failed"


def test_provider_pacing_applies_across_distinct_videos_not_cache_hits():
    now = datetime(2026, 10, 8, tzinfo=timezone.utc)
    clock = Mock(return_value=now)
    sleep = Mock()
    fetch = Mock(return_value={"text": "source"})
    wrapped = CachedTranscript(Cache(), fetch, now=clock, sleep=sleep)
    wrapped({"video_id": "abcdefghijk"})
    wrapped({"video_id": "lmnopqrstuv"})
    wrapped({"video_id": "lmnopqrstuv"})
    sleep.assert_called_once_with(10)
    assert fetch.call_count == 2


def test_repeated_ip_blocks_increase_provider_cooldown_across_restart():
    now = datetime(2026, 10, 8, tzinfo=timezone.utc)
    clock = Mock(return_value=now)
    cache = Cache()
    fetch = Mock(side_effect=TranscriptUnavailable("transcript_ip_blocked"))
    first = CachedTranscript(cache, fetch, now=clock, sleep=Mock())
    with pytest.raises(TranscriptUnavailable):
        first({"video_id": "abcdefghijk"})
    assert first.last_status["retry_at"] == (now + timedelta(hours=6)).isoformat()
    clock.return_value = now + timedelta(hours=6, seconds=1)
    second = CachedTranscript(cache, fetch, now=clock, sleep=Mock())
    with pytest.raises(TranscriptUnavailable):
        second({"video_id": "lmnopqrstuv"})
    assert second.last_status["provider_blocks"] == 2
    assert second.last_status["retry_at"] == (clock.return_value + timedelta(hours=12)).isoformat()
    assert fetch.call_count == 2
