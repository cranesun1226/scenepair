"""Real PostgreSQL evidence for cross-operator locks and atomic public mutations."""

import copy
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import monotonic, sleep
from unittest import skipUnless

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import close_old_connections, connection, transaction
from django.db.models.signals import post_save
from django.test import TransactionTestCase
from django.utils import timezone

from compliance.models import ReleaseApproval
from compliance.test_factories import advertiser_derivation
from matching.directory_services import transition_entries
from matching.logo_candidates import transition_logo_candidates
from matching.models import CompanyAdvertisingEvidence, CompanyDirectoryEntry, CompanyLogoCandidate

from .models import OfficialSourceCandidate, OfficialSourceReview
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

    def test_linked_mixed_writes_recheck_revocation_after_final_approval_lock_wait(self):
        advertiser_derivation(self)  # Synthetic test approval only.
        candidate, _ = save_candidate(self.actor, example(), expected_revision=0, upload=image())
        candidate = review_candidate(
            self.actor,
            candidate.pk,
            expected_revision=candidate.revision,
            approve=True,
            reason="격리 검수",
        )
        entry, _ = register_draft(self.actor, candidate.pk, expected_revision=candidate.revision)
        mixed = CompanyAdvertisingEvidence.objects.create(
            entry=entry, source="YOUTUBE", url="https://youtu.be/ABCDEFGHIJK"
        )
        mixed.delete()
        candidate = review_candidate(
            self.actor,
            candidate.pk,
            expected_revision=candidate.revision,
            approve=True,
            reason="혼합 연결 후보 합성 승인 ON 재검수",
        )
        original_evidence, original_logos = (
            entry.evidence.count(),
            CompanyLogoCandidate.objects.filter(entry=entry).count(),
        )
        original_revision, original_payload = candidate.revision, copy.deepcopy(candidate.payload)
        original_reviews = OfficialSourceReview.objects.count()
        changed = copy.deepcopy(original_payload)
        changed["fields"]["description"]["value"] = "승인 철회 후 commit 금지"
        operations = (
            lambda: save_candidate(self.actor, changed, expected_revision=original_revision),
            lambda: review_candidate(
                self.actor,
                candidate.pk,
                expected_revision=original_revision,
                approve=True,
                reason="승인 철회 경쟁 검사",
            ),
            lambda: register_draft(self.actor, candidate.pk, expected_revision=original_revision),
        )
        for operation in operations:
            with self.subTest(operation=operation):
                ReleaseApproval.objects.filter(kind="YOUTUBE").update(revoked_at=None)
                started, backend = Event(), {}

                def write():
                    close_old_connections()
                    try:
                        with connection.cursor() as cursor:
                            cursor.execute("SELECT pg_backend_pid()")
                            backend["pid"] = cursor.fetchone()[0]
                        started.set()
                        return operation()
                    finally:
                        connection.close()

                with ThreadPoolExecutor(max_workers=1) as pool:
                    with transaction.atomic():
                        ReleaseApproval.objects.select_for_update().get(kind="YOUTUBE")
                        future = pool.submit(write)
                        self.assertTrue(started.wait(5))
                        until = monotonic() + 10
                        waited = False
                        while monotonic() < until:
                            with connection.cursor() as cursor:
                                cursor.execute("SELECT pg_stat_clear_snapshot()")
                                cursor.execute(
                                    "SELECT wait_event_type FROM pg_stat_activity WHERE pid=%s",
                                    [backend["pid"]],
                                )
                                row = cursor.fetchone()
                            if row and row[0] == "Lock":
                                waited = True
                                break
                            sleep(0.02)
                        self.assertTrue(
                            waited, "Mixed official write must reach the final approval row lock"
                        )
                        ReleaseApproval.objects.filter(kind="YOUTUBE").update(
                            revoked_at=timezone.now()
                        )
                    with self.assertRaises(ValidationError):
                        future.result(timeout=10)
                candidate.refresh_from_db()
                entry.refresh_from_db()
                self.assertEqual(candidate.revision, original_revision)
                self.assertEqual(candidate.payload, original_payload)
                self.assertEqual(candidate.status, "READY")
                self.assertEqual(entry.evidence.count(), original_evidence)
                self.assertEqual(
                    CompanyLogoCandidate.objects.filter(entry=entry).count(), original_logos
                )
                self.assertEqual(OfficialSourceReview.objects.count(), original_reviews)
                self.assertEqual(
                    entry.description, original_payload["fields"]["description"]["value"]
                )
