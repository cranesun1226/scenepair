from unittest.mock import patch

from django.db import transaction
from django.test import SimpleTestCase, override_settings

from .models import Message
from .room_events import RoomEventChecks, room_version
from .tests_perf import ListQueryBudgetTests


class RoomEventCheckTests(SimpleTestCase):
    def test_idle_minute_rechecks_permissions_ten_times_instead_of_thirty(self):
        checks = RoomEventChecks()
        queries = 0
        for now in range(0, 60, 2):
            if checks.due("unchanged", now):
                queries += 1
                checks.checked("unchanged", [], now)
        self.assertEqual(queries, 10)

    def test_new_signal_catchup_and_cache_failure_do_not_wait_for_heartbeat(self):
        checks = RoomEventChecks()
        checks.checked("old", [], 0)
        self.assertFalse(checks.due("old", 2))
        self.assertTrue(checks.due("new", 2))
        checks.checked("new", [None] * 100, 2)
        self.assertTrue(checks.due("new", 4))
        checks.checked("new", [], 4)
        self.assertTrue(checks.due(None, 6))

    @override_settings(
        CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    )
    def test_process_local_cache_never_skips_database_checks(self):
        self.assertIsNone(room_version("synthetic-room"))

    @override_settings(
        CACHES={
            "default": {"BACKEND": "django_redis.cache.RedisCache", "LOCATION": "redis://unused"}
        }
    )
    def test_redis_failure_falls_back_without_losing_stream(self):
        with patch("matching.room_events.cache.get", side_effect=ConnectionError):
            self.assertIsNone(room_version("synthetic-room"))


class RoomSignalTests(ListQueryBudgetTests):
    def test_only_committed_messages_publish_change_signals(self):
        with patch("matching.room_events.signal_room_change") as signal:
            with self.captureOnCommitCallbacks(execute=True):
                Message.objects.create(offer=self.offers[0], side="operator", text="committed")
                signal.assert_not_called()
            signal.assert_called_once_with(self.offers[0].pk)
            signal.reset_mock()
            with self.captureOnCommitCallbacks(execute=True):
                try:
                    with transaction.atomic():
                        Message.objects.create(
                            offer=self.offers[0], side="operator", text="rollback"
                        )
                        raise ValueError("rollback")
                except ValueError:
                    pass
            signal.assert_not_called()

    def test_read_signal_only_fires_when_cursor_advances_after_commit(self):
        from .rooms import mark_read

        offer = self.offers[0]
        last = offer.messages.latest("id").pk
        with patch("matching.room_events.signal_room_change") as signal:
            with self.captureOnCommitCallbacks(execute=True):
                mark_read(offer, self.buser, last)
                signal.assert_not_called()
            signal.assert_called_once_with(offer.pk)
            signal.reset_mock()
            with self.captureOnCommitCallbacks(execute=True):
                mark_read(offer, self.buser, last)
            signal.assert_not_called()
