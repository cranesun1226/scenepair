"""Real PostgreSQL evidence for cross-operator locks and atomic public mutations."""

from concurrent.futures import ThreadPoolExecutor
from time import monotonic, sleep
from unittest import skipUnless

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import close_old_connections, connection, transaction
from django.db.models.signals import post_save
from django.test import TransactionTestCase

from matching.directory_services import transition_entries
from matching.logo_candidates import transition_logo_candidates
from matching.models import CompanyDirectoryEntry, CompanyLogoCandidate

from .models import OfficialSourceCandidate
from .official_sources import lock_pipeline, register_draft, review_candidate, save_candidate
from .test_official_sources import example, image


@skipUnless(connection.vendor == "postgresql", "Requires real PostgreSQL advisory locks and MVCC")
class OfficialRaceTests(TransactionTestCase):
    def setUp(self):
        self.actor = get_user_model().objects.create_superuser(
            "official-race", password="isolated-only"
        )
        self.other = get_user_model().objects.create_superuser(
            "official-race-other", password="isolated-only"
        )

    def test_cross_operator_duplicate_waits_for_global_commit_lock(self):
        payload = example()
        duplicate = example()

        def second():
            close_old_connections()
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET application_name = 'official-source-race'")
                actor = get_user_model().objects.get(pk=self.other.pk)
                try:
                    save_candidate(actor, duplicate, expected_revision=0)
                except ValidationError:
                    return "duplicate-held"
                return "unexpected-success"
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=1) as pool:
            with transaction.atomic():
                lock_pipeline()
                save_candidate(self.actor, payload, expected_revision=0)
                waiting = pool.submit(second)
                until = monotonic() + 15
                saw_lock = False
                while monotonic() < until:
                    with connection.cursor() as cursor:
                        # This transaction caches pg_stat_activity's first snapshot.
                        # Refresh it so workers arriving after the first poll are visible.
                        cursor.execute("SELECT pg_stat_clear_snapshot()")
                        cursor.execute(
                            "SELECT EXISTS(SELECT 1 FROM pg_stat_activity WHERE application_name='official-source-race' AND wait_event='advisory')"
                        )
                        saw_lock = cursor.fetchone()[0]
                    if saw_lock:
                        break
                    sleep(0.02)
                self.assertTrue(
                    saw_lock, "Second operator must actually wait on the PG advisory lock"
                )
            self.assertEqual(waiting.result(timeout=5), "duplicate-held")
        self.assertEqual(OfficialSourceCandidate.objects.count(), 1)

    def test_reader_cannot_observe_changed_public_entry_before_demotion(self):
        candidate, _ = save_candidate(self.actor, example(), expected_revision=0, upload=image())
        candidate = review_candidate(
            self.actor,
            candidate.pk,
            expected_revision=candidate.revision,
            approve=True,
            reason="격리 이미지 검수",
        )
        entry, _ = register_draft(self.actor, candidate.pk, expected_revision=candidate.revision)
        logos = CompanyLogoCandidate.objects.filter(entry=entry)
        transition_logo_candidates(self.actor, logos, "approve")
        transition_logo_candidates(self.actor, logos, "apply")
        transition_entries(self.actor, CompanyDirectoryEntry.objects.filter(pk=entry.pk), "publish")
        original = entry.description
        observed = []

        def read():
            close_old_connections()
            try:
                return CompanyDirectoryEntry.objects.values_list("status", "description").get(
                    pk=entry.pk
                )
            finally:
                connection.close()

        def probe(sender, instance, **kwargs):
            if instance.pk == entry.pk:
                self.assertTrue(connection.in_atomic_block)
                with ThreadPoolExecutor(max_workers=1) as pool:
                    observed.append(pool.submit(read).result(timeout=5))

        post_save.connect(probe, sender=CompanyDirectoryEntry, weak=False)
        try:
            entry.refresh_from_db()
            entry.description = "미검수 변경"
            entry.save()
        finally:
            post_save.disconnect(probe, sender=CompanyDirectoryEntry)
        self.assertEqual(observed, [("PUBLISHED", original)])
        entry.refresh_from_db()
        self.assertEqual(entry.status, "DRAFT")
