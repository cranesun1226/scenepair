from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Event

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import connections, transaction
from django.test import TransactionTestCase, tag
from django.utils import timezone

from .home import home_data
from .models import CompanyAdvertisingEvidence, CompanyDirectoryEntry
from .test_factories import directory_logo


@tag("transaction")
class DiscoveryRevisionTransactionTests(TransactionTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.user = get_user_model().objects.create_user(username="revision-creator")
        self.first = self.company("첫 번째", "COMMIT00001")
        self.second = self.company("두 번째", "COMMIT00002")

    def company(self, name, video):
        entry = CompanyDirectoryEntry.objects.create(
            name=name, website=f"https://{video.lower()}.example", status="HIDDEN"
        )
        directory_logo(entry)
        today = timezone.localdate()
        CompanyAdvertisingEvidence.objects.create(
            entry=entry,
            source="YOUTUBE",
            url=f"https://youtu.be/{video}",
            title=name,
            checked_on=today,
            published_on=today - timedelta(days=1),
        )
        return entry

    def market(self):
        return home_data(self.user, "analysis")["market"]

    def test_earlier_token_committing_later_invalidates_cached_counts(self):
        self.assertEqual(self.market()["videos"], 0)
        written, release = Event(), Event()

        def publish_late():
            try:
                with transaction.atomic():
                    CompanyDirectoryEntry.objects.filter(pk=self.first.pk).update(
                        status="PUBLISHED"
                    )
                    written.set()
                    if not release.wait(10):
                        raise TimeoutError("late commit was not released")
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=1) as workers:
            first = workers.submit(publish_late)
            try:
                self.assertTrue(written.wait(5))
                # This later-assigned revision commits first. MAX(revision) would
                # keep the same key when the earlier transaction finally commits.
                CompanyDirectoryEntry.objects.filter(pk=self.second.pk).update(status="PUBLISHED")
                self.assertEqual(self.market()["videos"], 1)
            finally:
                release.set()
            first.result(timeout=5)
        self.assertEqual(self.market()["videos"], 2)

    def test_rolled_back_cache_cannot_be_reused_for_another_publication(self):
        self.assertEqual(self.market()["videos"], 0)
        with self.assertRaises(RuntimeError):
            with transaction.atomic():
                CompanyDirectoryEntry.objects.filter(pk=self.first.pk).update(status="PUBLISHED")
                self.assertEqual(self.market()["videos"], 1)
                raise RuntimeError("rollback fixture")
        self.assertEqual(self.market()["videos"], 0)
        CompanyDirectoryEntry.objects.filter(pk=self.second.pk).update(status="PUBLISHED")
        market = self.market()
        self.assertEqual(market["videos"], 1)
        self.assertEqual(
            market["rankings"]["videos"]["items"][0]["advertiser"]["id"], str(self.second.pk)
        )
