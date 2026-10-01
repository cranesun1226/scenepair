"""외부 호출 없이 저장 경계·실제 Admin 폼·공개 품질 관문을 검증한다."""

import base64
import copy
import io
import json
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from html.parser import HTMLParser
from threading import Barrier, Event
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.cache import cache
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import DatabaseError, close_old_connections, connection, transaction
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image, ImageDraw

from accounts.operator_roles import OPERATIONS_MANAGER, OPERATIONS_VIEWER, sync_operator_roles
from config.admin_test_utils import force_admin_login
from matching.directory_services import transition_entries, validate_publication
from matching.logo_candidates import transition_logo_candidates
from matching.models import (
    AdvertisingCandidate,
    CompanyDirectoryEntry,
    CompanyDirectoryLogo,
    CompanyLogoCandidate,
    OperationLog,
)

from .models import BrandSuggestion, ReviewedBatchItem, ReviewedBatchReceipt, VideoSnapshot
from .reviewed_batches import REVIEW_FLAGS, preview_manifest, read_manifest, save_batch

CACHE = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}


class HiddenInputs(HTMLParser):
    def __init__(self, content):
        super().__init__()
        self.values = {}
        self.feed(content.decode())

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "input" and attrs.get("type") == "hidden":
            self.values[attrs["name"]] = attrs.get("value", "")


class BatchFixtures:
    def setup_fixtures(self):
        sync_operator_roles()
        self.actor = get_user_model().objects.create_user(username="batch-manager", is_staff=True)
        self.actor.groups.add(Group.objects.get(name=OPERATIONS_MANAGER))
        self.viewer = get_user_model().objects.create_user(username="batch-viewer", is_staff=True)
        self.viewer.groups.add(Group.objects.get(name=OPERATIONS_VIEWER))
        image = Image.new("RGBA", (160, 80), (0, 0, 0, 0))
        ImageDraw.Draw(image).rectangle((16, 16, 144, 64), fill="red")
        out = io.BytesIO()
        image.save(out, "PNG")
        self.logo = base64.b64encode(out.getvalue()).decode()
        self.rows = [self.row(0), self.row(1)]
        self.manifest = {"version": 1, "batch_id": str(uuid.uuid4()), "companies": self.rows}

    def row(self, index):
        now = timezone.now()
        brand = f"브랜드{index}"
        candidate = AdvertisingCandidate.objects.create(
            video_id=f"TEST{index:07d}",
            url=f"https://www.youtube.com/watch?v=TEST{index:07d}",
            title=brand + " 영상",
            excerpt=brand + "의 유료광고를 포함합니다.",
            collected_at=now,
        )
        VideoSnapshot.objects.create(
            candidate=candidate,
            fetched_at=now,
            expires_at=now + timedelta(days=20),
            payload={"title": candidate.title, "description": candidate.excerpt},
        )
        suggestion = BrandSuggestion.objects.create(
            candidate=candidate, brand=brand, revision=1, fetched_at=now
        )
        return {
            "suggestion_id": str(suggestion.pk),
            "expected_revision": 1,
            "brand": brand,
            "operator": "공식 운영사",
            "website": f"https://brand{index}.example.test/",
            "company_source": f"https://brand{index}.example.test/about",
            "company_source_excerpt": "공식 하단에 운영사가 표시됨",
            "description": "검토한 기업 소개",
            "products": "검토한 대표 제품",
            "paid_quote": candidate.excerpt,
            "paid_source_field": "description",
            "checked_on": timezone.localdate().isoformat(),
            "visual_timestamp_seconds": 12,
            "visual_note": "12초에 해당 브랜드 제품을 확인함",
            "logo_base64": self.logo,
            "logo_source_url": f"https://cdn.example.test/brand{index}.png",
            "logo_source_page": f"https://brand{index}.example.test/about",
            "logo_usage_conditions": "합성 테스트에만 사용하는 자체 도형",
            "logo_rights_basis": "테스트에서 자체 제작한 합성 도형",
            "logo_checked_on": timezone.localdate().isoformat(),
            **{key: True for key in REVIEW_FLAGS},
        }

    def preview(self, manifest=None):
        return preview_manifest(
            self.actor, read_manifest(json.dumps(manifest or self.manifest).encode())
        )


@override_settings(CACHES=CACHE, MATCHING_EMAIL_ENABLED=False)
class ReviewedBatchTests(BatchFixtures, TestCase):
    def setUp(self):
        cache.clear()
        self.setup_fixtures()
        self.client = Client()
        force_admin_login(self.client, self.actor)
        self.url = reverse("admin:advertiser_reviewed_batch")

    def test_preview_is_read_only_and_save_is_idempotent_draft_only(self):
        with patch(
            "requests.sessions.Session.request", side_effect=AssertionError("외부 호출 금지")
        ):
            prepared = self.preview()
            self.assertEqual(len(prepared["companies"]), 2)
            self.assertFalse(CompanyDirectoryEntry.objects.exists())
            self.assertFalse(ReviewedBatchReceipt.objects.exists())
            result = save_batch(self.actor, prepared)
            self.assertEqual(save_batch(self.actor, prepared), result)
        self.assertEqual(CompanyDirectoryEntry.objects.filter(status="DRAFT").count(), 2)
        self.assertEqual(CompanyLogoCandidate.objects.filter(status="PENDING").count(), 2)
        self.assertFalse(CompanyDirectoryLogo.objects.exists())
        self.assertEqual(ReviewedBatchReceipt.objects.count(), 1)
        self.assertEqual(ReviewedBatchItem.objects.count(), 2)
        self.assertEqual(OperationLog.objects.filter(action="검토 묶음 초안 저장").count(), 2)
        self.assertFalse(
            BrandSuggestion.objects.exclude(
                status="NEW", revision=1, reviewed_at=None, company=None
            ).exists()
        )
        self.assertFalse(AdvertisingCandidate.objects.exclude(status="NEW").exists())
        # Current API quote stays only in expiring source, never in durable identity/audit records.
        entry = CompanyDirectoryEntry.objects.first()
        self.assertNotIn("유료광고를 포함합니다", entry.internal_note)
        self.assertIn("logo_small_size_reviewed", entry.internal_note)

    def test_each_missing_manual_check_is_held(self):
        for flag in REVIEW_FLAGS:
            with self.subTest(flag=flag):
                manifest = copy.deepcopy(self.manifest)
                manifest["companies"][0][flag] = False
                prepared = self.preview(manifest)
                self.assertEqual(len(prepared["held"]), 1)
                self.assertEqual(len(prepared["companies"]), 1)
        self.assertFalse(CompanyDirectoryEntry.objects.exists())

    def test_changed_brand_bad_quote_unofficial_logo_and_tiny_logo_are_held(self):
        cases = [
            ("brand", "다른 브랜드"),
            ("paid_quote", "원문에 없는 내용"),
            ("logo_source_page", "https://unrelated.example.test/"),
            ("logo_base64", "invalid"),
        ]
        image = io.BytesIO()
        Image.new("RGB", (16, 16), "red").save(image, "PNG")
        cases.append(("logo_base64", base64.b64encode(image.getvalue()).decode()))
        for key, value in cases:
            with self.subTest(key=key, value=value):
                manifest = copy.deepcopy(self.manifest)
                manifest["companies"][0][key] = value
                self.assertEqual(len(self.preview(manifest)["held"]), 1)

    def test_mixed_and_duplicate_rows_are_explicitly_held(self):
        manifest = copy.deepcopy(self.manifest)
        manifest["companies"].append(copy.deepcopy(self.rows[0]))
        manifest["companies"][1]["expected_revision"] = 0
        prepared = self.preview(manifest)
        self.assertEqual([row["row"] for row in prepared["held"]], [2, 3])
        self.assertEqual(len(save_batch(self.actor, prepared)), 1)

    def test_expired_and_missing_sources_are_held_without_raw_fallback(self):
        VideoSnapshot.objects.filter(
            candidate__brand_suggestions__pk=self.rows[0]["suggestion_id"]
        ).update(expires_at=timezone.now() - timedelta(seconds=1))
        VideoSnapshot.objects.filter(
            candidate__brand_suggestions__pk=self.rows[1]["suggestion_id"]
        ).update(available=False, payload={})
        self.assertEqual(len(self.preview()["held"]), 2)

    def test_second_row_stale_rolls_back_entire_batch(self):
        prepared = self.preview()
        BrandSuggestion.objects.filter(pk=self.rows[1]["suggestion_id"]).update(revision=2)
        with self.assertRaises(ValidationError):
            save_batch(self.actor, prepared)
        self.assertFalse(CompanyDirectoryEntry.objects.exists())
        self.assertFalse(CompanyLogoCandidate.objects.exists())
        self.assertFalse(ReviewedBatchReceipt.objects.exists())
        self.assertFalse(OperationLog.objects.exists())

    def test_changed_snapshot_and_expiry_between_preview_and_save(self):
        for change in (
            {"payload": {"title": "changed", "description": "changed"}},
            {"expires_at": timezone.now() - timedelta(seconds=1)},
            {"available": False},
        ):
            with self.subTest(change=change):
                prepared = self.preview()
                snapshot = VideoSnapshot.objects.get(
                    candidate__brand_suggestions__pk=self.rows[0]["suggestion_id"]
                )
                original = {key: getattr(snapshot, key) for key in change}
                VideoSnapshot.objects.filter(pk=snapshot.pk).update(**change)
                with self.assertRaises(ValidationError):
                    save_batch(self.actor, prepared)
                VideoSnapshot.objects.filter(pk=snapshot.pk).update(**original)
        self.assertFalse(ReviewedBatchReceipt.objects.exists())

    def test_existing_draft_requires_explicit_id_and_version_and_published_is_held(self):
        entry = CompanyDirectoryEntry.objects.create(
            name=self.rows[0]["brand"], website=self.rows[0]["website"]
        )
        self.assertEqual(len(self.preview()["held"]), 1)
        self.rows[0].update(
            entry_id=str(entry.pk), expected_updated_at=entry.updated_at.isoformat()
        )
        prepared = self.preview()
        entry.description = "다른 운영자의 수정"
        entry.save()
        with self.assertRaises(ValidationError):
            save_batch(self.actor, prepared)
        self.rows[0]["expected_updated_at"] = entry.updated_at.isoformat()
        self.assertEqual(len(self.preview()["companies"]), 2)
        CompanyDirectoryEntry.objects.filter(pk=entry.pk).update(status="PUBLISHED")
        self.assertEqual(len(self.preview()["held"]), 1)

    def test_viewer_cannot_preview_or_save_and_reused_id_cannot_change_digest(self):
        with self.assertRaises(PermissionDenied):
            preview_manifest(self.viewer, read_manifest(json.dumps(self.manifest).encode()))
        prepared = self.preview()
        save_batch(self.actor, prepared)
        prepared["digest"] = "a" * 64
        with self.assertRaises(ValidationError):
            save_batch(self.actor, prepared)
        prepared["digest"] = "b" * 64
        with self.assertRaises(PermissionDenied):
            save_batch(self.viewer, prepared)

    def upload(self, manifest=None):
        return self.client.post(
            self.url,
            {
                "file": SimpleUploadedFile(
                    "reviewed.json",
                    json.dumps(manifest or self.manifest).encode(),
                    content_type="application/json",
                )
            },
        )

    def test_rendered_form_requires_confirmation_and_repeated_post_creates_once(self):
        response = self.upload()
        self.assertContains(response, "저장 가능 2개")
        self.assertContains(response, "data:image/webp;base64,")
        data = HiddenInputs(response.content).values
        response = self.client.post(self.url, data)
        self.assertContains(response, "저장 대상을 확인")
        self.assertFalse(CompanyDirectoryEntry.objects.exists())
        data["confirm"] = "yes"
        for _ in range(2):
            response = self.client.post(self.url, data)
            self.assertContains(response, "초안 2개 저장 완료")
        self.assertEqual(CompanyDirectoryEntry.objects.count(), 2)

    def test_expired_or_cross_session_preview_does_not_write(self):
        response = self.upload()
        data = HiddenInputs(response.content).values | {"confirm": "yes"}
        cache.clear()
        self.assertContains(self.client.post(self.url, data), "미리보기가 만료")
        data = HiddenInputs(self.upload().content).values | {"confirm": "yes"}
        other = Client()
        force_admin_login(other, self.actor)
        self.assertEqual(other.post(self.url, data).status_code, 403)
        self.assertFalse(CompanyDirectoryEntry.objects.exists())

    def test_csrf_is_required_for_admin_upload(self):
        client = Client(enforce_csrf_checks=True)
        force_admin_login(client, self.actor)
        self.assertEqual(client.post(self.url, {}).status_code, 403)

    def test_publication_requires_applied_exact_logo_and_unchanged_review(self):
        save_batch(self.actor, self.preview())
        entry = CompanyDirectoryEntry.objects.get(name=self.rows[0]["brand"])
        with self.assertRaisesMessage(ValidationError, "로고"):
            validate_publication(entry)
        logo = entry.logo_candidates.get()
        transition_logo_candidates(
            self.actor, CompanyLogoCandidate.objects.filter(pk=logo.pk), "approve"
        )
        transition_logo_candidates(
            self.actor, CompanyLogoCandidate.objects.filter(pk=logo.pk), "apply"
        )
        validate_publication(entry)
        entry.description = "검토 후 달라진 소개"
        with self.assertRaisesMessage(ValidationError, "다시 검토"):
            validate_publication(entry)
        entry.refresh_from_db()
        VideoSnapshot.objects.filter(
            candidate__brand_suggestions__pk=self.rows[0]["suggestion_id"]
        ).update(expires_at=timezone.now() - timedelta(seconds=1))
        with self.assertRaisesMessage(ValidationError, "다시 검토"):
            validate_publication(entry)

    def test_interrupted_save_rolls_back_and_can_retry_same_preview(self):
        prepared = self.preview()
        with patch(
            "advertiser_research.reviewed_batches.OperationLog.objects.create",
            side_effect=RuntimeError("합성 중단"),
        ):
            with self.assertRaises(RuntimeError):
                save_batch(self.actor, prepared)
        self.assertFalse(ReviewedBatchReceipt.objects.exists())
        self.assertFalse(CompanyDirectoryEntry.objects.exists())
        self.assertEqual(len(save_batch(self.actor, prepared)), 2)

    def test_api_quote_cannot_be_copied_to_durable_company_notes(self):
        self.rows[0]["company_source_excerpt"] = self.rows[0]["paid_quote"]
        self.assertEqual(len(self.preview()["held"]), 1)

    def test_candidate_url_changes_and_ignored_video_block_save(self):
        for change in (
            {"url": "https://www.youtube.com/watch?v=DIFFERENT00"},
            {"status": "IGNORED"},
        ):
            with self.subTest(change=change):
                prepared = self.preview()
                candidate = AdvertisingCandidate.objects.get(
                    brand_suggestions__pk=self.rows[0]["suggestion_id"]
                )
                original = {key: getattr(candidate, key) for key in change}
                AdvertisingCandidate.objects.filter(pk=candidate.pk).update(**change)
                with self.assertRaises(ValidationError):
                    save_batch(self.actor, prepared)
                self.assertEqual(len(self.preview()["held"]), 1)
                AdvertisingCandidate.objects.filter(pk=candidate.pk).update(**original)

    def test_logo_review_age_is_rechecked_at_publication(self):
        save_batch(self.actor, self.preview())
        entry = CompanyDirectoryEntry.objects.get(name=self.rows[0]["brand"])
        record = entry.batch_reviews.get()
        record.checks["logo_checked_on"] = (timezone.localdate() - timedelta(days=31)).isoformat()
        record.save()
        with self.assertRaisesMessage(ValidationError, "다시 검토"):
            validate_publication(entry)

    def test_mixed_quality_publication_is_atomic(self):
        save_batch(self.actor, self.preview())
        with self.assertRaises(ValidationError):
            transition_entries(self.actor, CompanyDirectoryEntry.objects.all(), "publish")
        self.assertEqual(CompanyDirectoryEntry.objects.filter(status="DRAFT").count(), 2)

    def test_expiry_clears_api_fields_and_keeps_separate_official_identity_records(self):
        save_batch(self.actor, self.preview())
        VideoSnapshot.objects.all().update(expires_at=timezone.now() - timedelta(seconds=1))
        call_command("expire_advertiser_research", stdout=io.StringIO())
        self.assertTrue(all(not snap.payload for snap in VideoSnapshot.objects.all()))
        self.assertEqual(ReviewedBatchItem.objects.count(), 2)
        for entry in CompanyDirectoryEntry.objects.all():
            self.assertIn("공식 운영사", entry.internal_note)
            self.assertNotIn("유료광고를 포함합니다", entry.internal_note)
            self.assertEqual(entry.evidence.get().title, "")
            with self.assertRaises(ValidationError):
                validate_publication(entry)

    def test_non_string_uuid_values_return_errors_or_held_rows(self):
        for value in (123, 0, True, False, [], {}, ""):
            with self.subTest(value=value):
                manifest = copy.deepcopy(self.manifest)
                manifest["batch_id"] = value
                with self.assertRaises(ValidationError):
                    read_manifest(json.dumps(manifest).encode())
                manifest = copy.deepcopy(self.manifest)
                manifest["companies"][0]["entry_id"] = value
                self.assertEqual(len(self.preview(manifest)["held"]), 1)
                response = self.upload(self.manifest | {"batch_id": value})
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "검토 묶음")
        self.assertFalse(CompanyDirectoryEntry.objects.exists())

    def test_deadline_bound_to_source_and_rechecked_after_final_write(self):
        prepared = self.preview()
        self.assertLessEqual(
            timezone.datetime.fromisoformat(prepared["confirmation_expires_at"]),
            timezone.now() + timedelta(minutes=15),
        )
        prepared["confirmation_expires_at"] = (timezone.now() - timedelta(seconds=1)).isoformat()
        with self.assertRaisesMessage(ValidationError, "확인 시간이 만료"):
            save_batch(self.actor, prepared)
        self.assertFalse(ReviewedBatchReceipt.objects.exists())
        prepared = self.preview()
        original_create = OperationLog.objects.create

        def late_write(**kwargs):
            result = original_create(**kwargs)
            prepared["confirmation_expires_at"] = (
                timezone.now() - timedelta(seconds=1)
            ).isoformat()
            return result

        with patch(
            "advertiser_research.reviewed_batches.OperationLog.objects.create",
            side_effect=late_write,
        ):
            with self.assertRaisesMessage(ValidationError, "확인 시간이 만료"):
                save_batch(self.actor, prepared)
        self.assertFalse(CompanyDirectoryEntry.objects.exists())
        self.assertFalse(ReviewedBatchReceipt.objects.exists())
        self.assertFalse(OperationLog.objects.exists())

    def test_manifest_limits_and_ten_synthetic_rows(self):
        for rows in ([], [{}] * 21):
            with self.assertRaises(ValidationError):
                read_manifest(json.dumps(self.manifest | {"companies": rows}).encode())
        with self.assertRaises(ValidationError):
            read_manifest(b"[1]")
        self.manifest["companies"] += [self.row(index) for index in range(2, 10)]
        self.assertEqual(len(save_batch(self.actor, self.preview())), 10)
        self.assertEqual(CompanyDirectoryEntry.objects.filter(status="DRAFT").count(), 10)


@skipUnless(connection.vendor == "postgresql", "PostgreSQL 행 잠금 검증")
@override_settings(CACHES=CACHE)
class ReviewedBatchConcurrencyTests(BatchFixtures, TransactionTestCase):
    def setUp(self):
        self.setup_fixtures()

    def test_concurrent_identical_submission_creates_once(self):
        prepared = self.preview()
        barrier = Barrier(2)

        def worker():
            close_old_connections()
            try:
                actor = get_user_model().objects.get(pk=self.actor.pk)
                barrier.wait(timeout=10)
                return save_batch(actor, prepared)
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(worker) for _ in range(2)]
            results = [future.result(timeout=20) for future in futures]
        self.assertEqual(results[0], results[1])
        self.assertEqual(CompanyDirectoryEntry.objects.count(), 2)
        self.assertEqual(ReviewedBatchReceipt.objects.count(), 1)
        self.assertEqual(CompanyLogoCandidate.objects.count(), 2)

    def test_publication_holds_source_lock_until_commit(self):
        save_batch(self.actor, self.preview())
        entry = CompanyDirectoryEntry.objects.get(name=self.rows[0]["brand"])
        logos = CompanyLogoCandidate.objects.filter(entry=entry)
        transition_logo_candidates(self.actor, logos, "approve")
        transition_logo_candidates(self.actor, logos, "apply")
        entered, release = Event(), Event()

        def validate(target):
            entered.set()
            if not release.wait(timeout=10):
                raise AssertionError("공개 검증 동기화 시간 초과")
            return validate_publication(target)

        def publisher():
            close_old_connections()
            try:
                actor = get_user_model().objects.get(pk=self.actor.pk)
                with patch(
                    "matching.directory_services.validate_publication", side_effect=validate
                ):
                    return transition_entries(
                        actor, CompanyDirectoryEntry.objects.filter(pk=entry.pk), "publish"
                    )
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(publisher)
            try:
                self.assertTrue(entered.wait(timeout=10))
                with self.assertRaises(DatabaseError), transaction.atomic():
                    AdvertisingCandidate.objects.select_for_update(nowait=True).get(
                        brand_suggestions__pk=self.rows[0]["suggestion_id"]
                    )
            finally:
                release.set()
            self.assertEqual(future.result(timeout=10), 1)
        entry.refresh_from_db()
        self.assertEqual(entry.status, "PUBLISHED")

    def test_confirmation_expiry_while_waiting_for_source_lock_rolls_back(self):
        prepared = self.preview()
        real_now = timezone.now
        expired = Event()

        def clock():
            return real_now() + (timedelta(minutes=16) if expired.is_set() else timedelta())

        def worker():
            close_old_connections()
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET application_name = 'task11_batch_expiry_worker'")
                actor = get_user_model().objects.get(pk=self.actor.pk)
                return save_batch(actor, prepared)
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=1) as pool:
            with patch("advertiser_research.reviewed_batches.timezone.now", side_effect=clock):
                with transaction.atomic():
                    AdvertisingCandidate.objects.select_for_update().get(
                        pk=prepared["companies"][0]["candidate_id"]
                    )
                    future = pool.submit(worker)
                    waiting = False
                    until = time.monotonic() + 10
                    while time.monotonic() < until:
                        with connection.cursor() as cursor:
                            # pg_stat_activity caches within this observer transaction.
                            cursor.execute("SELECT pg_stat_clear_snapshot()")
                            cursor.execute(
                                "SELECT EXISTS (SELECT 1 FROM pg_stat_activity WHERE application_name = 'task11_batch_expiry_worker' AND wait_event_type = 'Lock' AND query LIKE '%%matching_advertisingcandidate%%')"
                            )
                            waiting = cursor.fetchone()[0]
                        if waiting:
                            break
                        time.sleep(0.02)
                    self.assertTrue(waiting, "실제 PostgreSQL 원문 행 잠금 대기를 확인해야 합니다.")
                    expired.set()
                with self.assertRaisesMessage(ValidationError, "확인 시간이 만료"):
                    future.result(timeout=10)
        self.assertFalse(ReviewedBatchReceipt.objects.exists())
        self.assertFalse(CompanyDirectoryEntry.objects.exists())
        self.assertFalse(CompanyLogoCandidate.objects.exists())
        self.assertFalse(OperationLog.objects.exists())
