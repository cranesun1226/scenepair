"""실제 PostgreSQL 잠금 대기 중 승인 철회·만료 뒤 파생 쓰기가 rollback되는지 검사한다."""

import time
from concurrent.futures import ThreadPoolExecutor
from threading import Event

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import close_old_connections, connection, transaction
from django.test import TransactionTestCase
from django.utils import timezone

from automation.bundles import import_bundle, read_bundle
from automation.models import BrandSuggestion
from automation.tests import FIRST, VIDEO_ID, bundle_bytes
from matching.candidate_import import import_rows, preview_csv
from matching.models import AdvertisingCandidate

from .models import ReleaseApproval
from .test_factories import advertiser_derivation


class AdvertiserApprovalRaceTests(TransactionTestCase):
    def setUp(self):
        if connection.vendor != "postgresql":
            self.skipTest("실제 PostgreSQL 행 잠금으로 검사합니다.")
        advertiser_derivation(self)
        self.operator = get_user_model().objects.create_superuser(username="purpose-race")

    def run_waiting_write(self, operation, holding, revoke):
        """다른 연결이 실제 DB Lock 대기에 들어간 다음에만 승인을 바꾼다."""
        started = Event()
        backend = {}

        def write():
            close_old_connections()
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT pg_backend_pid()")
                    backend["pid"] = cursor.fetchone()[0]
                started.set()
                return operation()
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=1) as executor:
            with transaction.atomic():
                holding()
                future = executor.submit(write)
                self.assertTrue(started.wait(5))
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    with connection.cursor() as cursor:
                        cursor.execute(
                            "SELECT wait_event_type FROM pg_stat_activity WHERE pid = %s",
                            [backend["pid"]],
                        )
                        waiting = cursor.fetchone()
                    if waiting and waiting[0] == "Lock":
                        break
                    time.sleep(0.01)
                else:
                    self.fail("실제 DB 잠금 대기에 도달하지 않았습니다.")
                revoke()
            with self.assertRaises(ValidationError):
                future.result(timeout=10)

    def test_bundle_candidate_wait_then_revocation_rolls_back(self):
        import_bundle(self.operator, read_bundle(bundle_bytes(brands=1)))
        candidate = AdvertisingCandidate.objects.get(video_id=VIDEO_ID)
        original = BrandSuggestion.objects.get(pk=FIRST).proposed
        update = read_bundle(
            bundle_bytes(description="철회 뒤 저장되면 안 되는 광고 근거", brands=1)
        )
        self.run_waiting_write(
            lambda: import_bundle(self.operator, update),
            lambda: AdvertisingCandidate.objects.select_for_update().get(pk=candidate.pk),
            lambda: ReleaseApproval.objects.filter(kind="YOUTUBE").update(
                revoked_at=timezone.now()
            ),
        )
        self.assertEqual(BrandSuggestion.objects.get(pk=FIRST).proposed, original)

    def test_csv_unique_insert_wait_then_revocation_rolls_back_later_rows(self):
        first, second = "RACE0000001", "RACE0000002"
        rows = preview_csv(f"videoId\n{first}\n{second}\n".encode())
        self.run_waiting_write(
            lambda: import_rows(self.operator, rows),
            lambda: AdvertisingCandidate.objects.create(
                video_id=first, url=f"https://www.youtube.com/watch?v={first}"
            ),
            lambda: ReleaseApproval.objects.filter(kind="YOUTUBE").update(
                revoked_at=timezone.now()
            ),
        )
        self.assertTrue(AdvertisingCandidate.objects.filter(video_id=first).exists())
        self.assertFalse(AdvertisingCandidate.objects.filter(video_id=second).exists())

    def test_final_approval_lock_wait_rechecks_expiry_before_commit(self):
        self.run_waiting_write(
            lambda: import_bundle(self.operator, read_bundle(bundle_bytes(brands=1))),
            lambda: ReleaseApproval.objects.select_for_update().get(kind="YOUTUBE"),
            lambda: ReleaseApproval.objects.filter(kind="YOUTUBE").update(
                expires_at=timezone.now()
            ),
        )
        self.assertFalse(AdvertisingCandidate.objects.exists())
        self.assertFalse(BrandSuggestion.objects.exists())
