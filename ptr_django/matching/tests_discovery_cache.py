import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Lock, get_ident
from unittest.mock import Mock, patch

from django.core.cache import caches
from django.core.cache.backends.locmem import LocMemCache
from django.test import SimpleTestCase
from django.utils import timezone

from .discovery_lease import DiscoveryLease
from .home_cache import shared_discovery


class DiscoveryCacheTests(SimpleTestCase):
    def setUp(self):
        deadline = timezone.now().timestamp() + 30
        self.enterContext(
            patch(
                "matching.home_cache.catalog_revision", return_value=(str(uuid.uuid4()), deadline)
            )
        )
        self.enterContext(patch("matching.home_cache.catalog_deadline", return_value=deadline))
        entries = self.enterContext(patch("matching.home_cache.CompanyDirectoryEntry"))
        entries.objects.filter.return_value.order_by.return_value.values_list.return_value = []

    def read(self, compute):
        return shared_discovery(None, "test", {}, compute)

    def test_six_slow_requests_share_one_computation_on_both_backends(self):
        for backend in (caches["default"], LocMemCache(str(uuid.uuid4()), {})):
            with self.subTest(backend=type(backend).__name__):
                entered, waiting, release, duplicate = Event(), Event(), Event(), Event()
                guard = Lock()
                waiter_ids, calls = set(), []
                original = DiscoveryLease.acquire

                def acquire(lease, timeout):
                    acquired = original(lease, timeout)
                    if acquired is False:
                        with guard:
                            waiter_ids.add(get_ident())
                            if len(waiter_ids) == 5:
                                waiting.set()
                    return acquired

                def compute():
                    with guard:
                        calls.append(True)
                        if len(calls) > 1:
                            duplicate.set()
                    entered.set()
                    if not release.wait(5):
                        raise TimeoutError("test owner was not released")
                    return {"total": 9}

                with (
                    patch("matching.home_cache.cache", backend),
                    patch.object(DiscoveryLease, "acquire", acquire),
                    ThreadPoolExecutor(max_workers=6) as workers,
                ):
                    first = workers.submit(self.read, compute)
                    try:
                        self.assertTrue(entered.wait(2))
                        others = [workers.submit(self.read, compute) for _ in range(5)]
                        self.assertTrue(waiting.wait(2))
                        # The old one-second wait started five duplicate calculations.
                        self.assertFalse(duplicate.wait(1.2))
                    finally:
                        release.set()
                    for result in [first, *others]:
                        self.assertEqual(result.result(timeout=2), {"total": 9})
                    self.assertEqual(self.read(compute), {"total": 9})
                self.assertEqual(len(calls), 1)

    def test_failed_owner_releases_lease_and_waiter_recomputes(self):
        entered, waiting, release = Event(), Event(), Event()
        original = DiscoveryLease.acquire

        def acquire(lease, timeout):
            result = original(lease, timeout)
            if result is False:
                waiting.set()
            return result

        def fail():
            entered.set()
            if not release.wait(5):
                raise TimeoutError("test owner was not released")
            raise ValueError("failed computation")

        compute = Mock(return_value={"total": 3})
        with patch.object(DiscoveryLease, "acquire", acquire), ThreadPoolExecutor(2) as workers:
            first = workers.submit(self.read, fail)
            try:
                self.assertTrue(entered.wait(2))
                second = workers.submit(self.read, compute)
                self.assertTrue(waiting.wait(2))
            finally:
                release.set()
            with self.assertRaisesMessage(ValueError, "failed computation"):
                first.result(timeout=2)
            self.assertEqual(second.result(timeout=2), {"total": 3})
        compute.assert_called_once()

    def test_waiter_acquires_expired_abandoned_lease(self):
        def abandoned(backend, key, owner):
            lease = DiscoveryLease(backend, key, owner)
            self.assertTrue(DiscoveryLease(backend, key, "abandoned").acquire(0.1))
            return lease

        compute = Mock(return_value={"total": 4})
        with patch("matching.home_cache.DiscoveryLease", side_effect=abandoned):
            self.assertEqual(self.read(compute), {"total": 4})
        self.assertEqual(self.read(compute), {"total": 4})
        compute.assert_called_once()

    def test_expired_owner_cannot_publish_or_release_new_owners_lease(self):
        for backend in (caches["default"], LocMemCache(str(uuid.uuid4()), {})):
            with self.subTest(backend=type(backend).__name__):
                key = f"test:discovery:{uuid.uuid4()}"
                first = DiscoveryLease(backend, key, "first")
                second = DiscoveryLease(backend, key, "second")
                self.assertTrue(first.acquire(0.05))
                stop = time.monotonic() + 2
                while not second.acquire(5):
                    self.assertLess(time.monotonic(), stop)
                    time.sleep(0.01)
                self.assertTrue(second.publish(key + ":data", {"total": 2}, 5))
                self.assertFalse(first.publish(key + ":data", {"total": 1}, 5))
                self.assertFalse(first.release())
                self.assertEqual(backend.get(key + ":data"), {"total": 2})
                self.assertTrue(second.release())
                backend.delete(key + ":data")

    def test_wait_budget_fallback_does_not_publish_or_release_another_owner(self):
        lease = Mock()
        lease.acquire.return_value = False
        compute = Mock(return_value={"total": 5})
        with (
            patch("matching.home_cache.DiscoveryLease", return_value=lease),
            patch("matching.home_cache.COALESCE_SECONDS", 0),
        ):
            self.assertEqual(self.read(compute), {"total": 5})
        compute.assert_called_once()
        lease.publish.assert_not_called()
        lease.release.assert_not_called()

    def test_cache_outage_while_waiting_falls_back_once_without_writing(self):
        for failure in (None, OSError("offline")):
            with self.subTest(failure=failure):
                lease = Mock()
                lease.acquire.side_effect = [False, failure]
                compute = Mock(return_value={"total": 6})
                with patch("matching.home_cache.DiscoveryLease", return_value=lease):
                    self.assertEqual(self.read(compute), {"total": 6})
                compute.assert_called_once()
                lease.publish.assert_not_called()
                lease.release.assert_not_called()

    def test_publication_failure_keeps_response_and_releases_lease(self):
        lease = Mock()
        lease.acquire.return_value = True
        lease.publish.side_effect = OSError("offline")
        compute = Mock(return_value={"total": 7})
        with patch("matching.home_cache.DiscoveryLease", return_value=lease):
            self.assertEqual(self.read(compute), {"total": 7})
        compute.assert_called_once()
        lease.release.assert_called_once()

    def test_new_owner_reuses_result_published_between_read_and_acquisition(self):
        deadline = timezone.now().timestamp() + 30
        backend = Mock()
        backend.get.side_effect = [
            None,
            {"at": deadline - 30, "until": deadline, "data": {"total": 8}},
        ]
        lease = Mock()
        lease.acquire.return_value = True
        compute = Mock()
        with (
            patch("matching.home_cache.cache", backend),
            patch("matching.home_cache.DiscoveryLease", return_value=lease),
        ):
            self.assertEqual(self.read(compute), {"total": 8})
        compute.assert_not_called()
        lease.publish.assert_not_called()
        lease.release.assert_called_once()
