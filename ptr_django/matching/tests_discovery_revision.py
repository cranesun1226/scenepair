from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Event

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import connections, transaction
from django.test import TransactionTestCase, tag
from django.utils import timezone

from .home import home_data
from .home_cache import catalog_revision, compact_discovery_revisions
from .models import (
    CompanyAdvertisingEvidence,
    CompanyDirectoryEntry,
    DiscoveryRevision,
    DiscoveryTransactionRevision,
)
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

    def test_same_transaction_changes_remain_visible_and_title_only_changes_stay_search_only(self):
        with transaction.atomic():
            before = catalog_revision()[0]
            CompanyDirectoryEntry.objects.filter(pk=self.first.pk).update(status="PUBLISHED")
            first = catalog_revision()[0]
            CompanyDirectoryEntry.objects.filter(pk=self.second.pk).update(status="PUBLISHED")
            second = catalog_revision()[0]
            self.assertEqual(len({before, first, second}), 3)
            with connections["default"].cursor() as cursor:
                cursor.execute("SELECT pg_current_xact_id()::text")
                identifier = cursor.fetchone()[0]
            self.assertEqual(DiscoveryTransactionRevision.objects.filter(pk=identifier).count(), 1)
            search_before = catalog_revision("videos", {"q": "검색"})[0]
            CompanyAdvertisingEvidence.objects.filter(entry=self.first).update(title="제목 변경")
            self.assertEqual(catalog_revision()[0], second)
            self.assertNotEqual(catalog_revision("videos", {"q": "검색"})[0], search_before)

    def test_compaction_rotates_cache_generation_without_removing_source_history(self):
        CompanyDirectoryEntry.objects.filter(pk=self.first.pk).update(status="PUBLISHED")
        self.assertEqual(self.market()["videos"], 1)
        source_rows = list(
            DiscoveryRevision.objects.exclude(key__in=("generation", "transaction-generation"))
            .order_by("key")
            .values_list("key", "catalog", "search")
        )
        before = catalog_revision()[0]
        self.assertGreater(compact_discovery_revisions(limit=1), 0)
        self.assertNotEqual(catalog_revision()[0], before)
        self.assertEqual(self.market()["videos"], 1)
        self.assertEqual(
            list(
                DiscoveryRevision.objects.exclude(key__in=("generation", "transaction-generation"))
                .order_by("key")
                .values_list("key", "catalog", "search")
            ),
            source_rows,
        )
        CompanyDirectoryEntry.objects.filter(pk=self.second.pk).update(status="PUBLISHED")
        self.assertEqual(self.market()["videos"], 2)

    def test_late_commit_survives_compaction_and_invalidates_its_cached_generation(self):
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
                CompanyDirectoryEntry.objects.filter(pk=self.second.pk).update(status="PUBLISHED")
                self.assertGreater(compact_discovery_revisions(limit=1), 0)
                before = catalog_revision()[0]
                self.assertEqual(self.market()["videos"], 1)
            finally:
                release.set()
            first.result(timeout=5)
        self.assertNotEqual(catalog_revision()[0], before)
        self.assertEqual(self.market()["videos"], 2)

    def test_rolled_back_compaction_and_publication_cannot_poison_later_cache(self):
        before = catalog_revision()[0]
        self.assertEqual(self.market()["videos"], 0)
        with self.assertRaises(RuntimeError):
            with transaction.atomic():
                CompanyDirectoryEntry.objects.filter(pk=self.first.pk).update(status="PUBLISHED")
                self.assertGreater(compact_discovery_revisions(limit=1), 0)
                self.assertEqual(self.market()["videos"], 1)
                raise RuntimeError("rollback compaction")
        self.assertEqual(catalog_revision()[0], before)
        self.assertEqual(self.market()["videos"], 0)
        CompanyDirectoryEntry.objects.filter(pk=self.second.pk).update(status="PUBLISHED")
        self.assertEqual(
            self.market()["rankings"]["videos"]["items"][0]["advertiser"]["id"], str(self.second.pk)
        )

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
