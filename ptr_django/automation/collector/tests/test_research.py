from datetime import timedelta
from unittest.mock import Mock

import pytest

from automation.collector.research import details, video_record
from automation.collector.research_store import Store, stamp, utcnow


def record(description="", paid=None):
    return video_record(
        {
            "id": "ABCDEFGHIJK",
            "snippet": {
                "title": "리니지M 리뷰",
                "description": description,
                "publishedAt": stamp(),
            },
            "paidProductPlacementDetails": {"hasPaidProductPlacement": paid},
        },
        ["search:0"],
    )


class Resource:
    def __init__(self, api, name):
        self.api, self.name = api, name

    def list(self, **params):
        self.api.calls.append((self.name, params))
        value = self.api.respond(self.name, params)
        request = Mock()
        request.execute.side_effect = value if isinstance(value, Exception) else None
        request.execute.return_value = value
        return request


class API:
    def __init__(self, respond):
        self.respond, self.calls = respond, []

    def __getattr__(self, name):
        return lambda: Resource(self, name)


def test_missing_fields_and_deleted_video_use_one_detail_call():
    api = API(lambda name, params: {"items": [{"id": "ABCDEFGHIJK"}]})
    rows = details(api, ["ABCDEFGHIJK", "12345678901"], [])
    assert rows[0]["paid_promotion"] is None
    assert rows[1]["available"] is False
    assert len(api.calls) == 1


def test_lock_expiration_and_packaging(tmp_path):
    store = Store(tmp_path)
    other = Store(tmp_path)
    expired = record("원문", True)
    expired["fetched_at"] = (utcnow() - timedelta(days=31)).isoformat()
    store.save_video(expired)
    legacy_export = tmp_path / "legacy-export.zip"
    legacy_export.write_bytes(b"expired synthetic legacy export")
    store.connection.execute(
        "INSERT INTO exports VALUES (?,?)", (str(legacy_export), expired["fetched_at"])
    )
    store.connection.commit()
    with store.locked():
        with pytest.raises(RuntimeError):
            with other.locked():
                pass
        assert store.video(expired["video_id"]) is None
        assert not legacy_export.exists()
