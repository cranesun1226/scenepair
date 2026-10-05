"""실제 기업·후보 잠금이 편집과 적용의 오래된 요청을 직렬화한다."""

import io
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace
from unittest import skipUnless

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import close_old_connections, connection, transaction
from django.test import RequestFactory, TransactionTestCase
from PIL import Image

from .directory_admin import LogoCandidateAdmin
from .logo_candidates import transition_logo_candidates
from .logos import normalize_logo
from .models import (
    CompanyDirectoryEntry,
    CompanyDirectoryLogo,
    CompanyLogoCandidate,
    CompanyLogoReview,
)


@skipUnless(connection.vendor == "postgresql", "PostgreSQL 실제 행 잠금 검증")
class LogoCandidateConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.manager = get_user_model().objects.create_superuser(
            username="logo-concurrent-manager", password="test-password"
        )
        self.entry = CompanyDirectoryEntry.objects.create(
            name="동시 검수 기업", website="https://brand.example.test"
        )
        output = io.BytesIO()
        Image.new("RGBA", (16, 8), "black").save(output, format="PNG")
        self.candidate = CompanyLogoCandidate.objects.create(
            entry=self.entry,
            created_by=self.manager,
            content=normalize_logo(
                SimpleUploadedFile("logo.png", output.getvalue(), content_type="image/png")
            ),
            source_url="https://brand.example.test/logo.png",
            source_page_url=self.entry.website,
            rights_status="REVIEWED",
            rights_basis="격리 동시성 검사 근거",
        )
        transition_logo_candidates(self.manager, self.query(), "approve")
        self.candidate.refresh_from_db()

    def query(self):
        return CompanyLogoCandidate.objects.filter(pk=self.candidate.pk)

    def save_edit(self, stale):
        request = RequestFactory().post("/")
        request.user = self.manager
        form = SimpleNamespace(cleaned_data={}, has_changed=lambda: True)
        LogoCandidateAdmin(CompanyLogoCandidate, admin.site).save_model(request, stale, form, True)

    def test_edit_committed_first_requires_reapproval_before_waiting_apply(self):
        locked, release, applying = Event(), Event(), Event()
        stale = CompanyLogoCandidate.objects.get(pk=self.candidate.pk)
        stale.source_url = "https://brand.example.test/changed.png"

        def edit():
            close_old_connections()
            try:
                with transaction.atomic():
                    CompanyDirectoryEntry.objects.select_for_update().get(pk=self.entry.pk)
                    locked.set()
                    if not release.wait(10):
                        raise AssertionError("편집 잠금 해제 시간 초과")
                    self.save_edit(stale)
            finally:
                close_old_connections()

        def apply():
            close_old_connections()
            try:
                applying.set()
                try:
                    transition_logo_candidates(self.manager, self.query(), "apply")
                except ValidationError:
                    return "reapproval-required"
                return "applied"
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            editing = pool.submit(edit)
            try:
                self.assertTrue(locked.wait(5))
                application = pool.submit(apply)
                self.assertTrue(applying.wait(5))
                self.assertFalse(application.done())
            finally:
                release.set()
            editing.result(timeout=10)
            self.assertEqual(application.result(timeout=10), "reapproval-required")
        self.candidate.refresh_from_db()
        self.assertEqual(self.candidate.status, "PENDING")
        self.assertFalse(CompanyDirectoryLogo.objects.exists())
        self.assertEqual(
            CompanyLogoReview.objects.get().source_url, "https://brand.example.test/logo.png"
        )

    def test_apply_committed_first_rejects_waiting_stale_edit(self):
        locked, release, editing = Event(), Event(), Event()
        stale = CompanyLogoCandidate.objects.get(pk=self.candidate.pk)
        stale.source_url = "https://brand.example.test/changed.png"

        def apply():
            close_old_connections()
            try:
                with transaction.atomic():
                    CompanyDirectoryEntry.objects.select_for_update().get(pk=self.entry.pk)
                    transition_logo_candidates(self.manager, self.query(), "apply")
                    locked.set()
                    if not release.wait(10):
                        raise AssertionError("적용 잠금 해제 시간 초과")
            finally:
                close_old_connections()

        def edit():
            close_old_connections()
            try:
                editing.set()
                with transaction.atomic():
                    try:
                        self.save_edit(stale)
                    except PermissionDenied:
                        return "immutable"
                return "edited"
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            application = pool.submit(apply)
            try:
                self.assertTrue(locked.wait(5))
                modification = pool.submit(edit)
                self.assertTrue(editing.wait(5))
                self.assertFalse(modification.done())
            finally:
                release.set()
            application.result(timeout=10)
            self.assertEqual(modification.result(timeout=10), "immutable")
        self.candidate.refresh_from_db()
        self.assertEqual(self.candidate.status, "APPLIED")
        self.assertEqual(self.candidate.source_url, "https://brand.example.test/logo.png")
        self.assertEqual(CompanyDirectoryLogo.objects.get().version, self.candidate.applied_version)
