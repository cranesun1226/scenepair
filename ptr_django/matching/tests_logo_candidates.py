"""후보 수집은 공개 반영과 구분하며 출처·검수·적용 경계를 검증한다."""

import io
import time
from importlib import import_module
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from accounts.operator_roles import OPERATIONS_MANAGER, OPERATIONS_VIEWER
from config.admin_test_utils import force_admin_login
from creators.models import CreatorProfile

from .directory_admin import DirectoryEntryForm, LogoCandidateForm
from .logo_candidates import transition_logo_candidates
from .logos import normalize_logo
from .models import (
    CompanyDirectoryEntry,
    CompanyDirectoryLogo,
    CompanyLogoCandidate,
    CompanyLogoReview,
    OperationLog,
)
from .tests_discovery import make_channel


class LogoCandidateTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.manager = User.objects.create_user(username="logo-review-manager", is_staff=True)
        self.manager.groups.add(Group.objects.get(name=OPERATIONS_MANAGER))
        self.viewer = User.objects.create_user(username="logo-review-viewer", is_staff=True)
        self.viewer.groups.add(Group.objects.get(name=OPERATIONS_VIEWER))
        self.entry = CompanyDirectoryEntry.objects.create(name="후보 테스트 기업", website="https://brand.example.test")
        self.admin = Client()
        force_admin_login(self.admin, self.manager)
        self.viewer_client = Client()
        force_admin_login(self.viewer_client, self.viewer)
        self.changelist = reverse("admin:matching_companylogocandidate_changelist")
        creator = User.objects.create_user(username="logo-review-creator")
        CreatorProfile.objects.create(user=creator, consented_at=timezone.now())
        make_channel(creator, "logo-review-channel", "로고 검수 채널")
        self.creator = Client(HTTP_HOST="localhost:3100")
        self.creator.force_login(creator)

    def image(self, color=(0, 0, 0, 255)):
        output = io.BytesIO()
        Image.new("RGBA", (601, 68), color).save(output, format="PNG")
        return SimpleUploadedFile("wordmark.png", output.getvalue(), content_type="image/png")

    def candidate(self, **kwargs):
        return CompanyLogoCandidate.objects.create(entry=self.entry, content=normalize_logo(self.image()), source_url="https://brand.example.test/logo.png", source_page_url=self.entry.website, created_by=self.manager, **kwargs)

    def reviewed(self):
        return self.candidate(rights_status="REVIEWED", rights_basis="테스트용 기업 식별 표시 사용 범위와 제한을 검토한 기록")

    def transition(self, candidate, action, actor=None):
        return transition_logo_candidates(actor or self.manager, CompanyLogoCandidate.objects.filter(pk=candidate.pk), action)

    def form_data(self, candidate=None):
        return {"entry": str(self.entry.pk), "source_url": "https://brand.example.test/logo.png", "source_page_url": self.entry.website, "rights_status": candidate.rights_status if candidate else "UNKNOWN", "rights_basis": candidate.rights_basis if candidate else "", "usage_conditions": "공개 재사용 허락 미확인"}

    def test_url_only_intake_never_fetches_or_publishes(self):
        with patch("requests.get") as fetch:
            response = self.admin.post(reverse("admin:matching_companylogocandidate_add"), self.form_data())
        self.assertEqual(response.status_code, 302)
        fetch.assert_not_called()
        candidate = CompanyLogoCandidate.objects.get()
        self.assertIsNone(candidate.content)
        self.assertEqual(candidate.status, "PENDING")
        self.assertEqual(candidate.created_by, self.manager)
        self.assertFalse(CompanyDirectoryLogo.objects.exists())
        with self.assertRaises(ValidationError):
            self.transition(candidate, "approve")

    def test_file_intake_preserves_wordmark_ratio_and_is_private(self):
        response = self.admin.post(reverse("admin:matching_companylogocandidate_add"), {**self.form_data(), "image_file": self.image()})
        self.assertEqual(response.status_code, 302)
        candidate = CompanyLogoCandidate.objects.get()
        with Image.open(io.BytesIO(bytes(candidate.content))) as image:
            self.assertEqual(image.format, "WEBP")
            self.assertEqual(image.size, (256, 29))
        preview = reverse("admin:matching_companylogocandidate_preview", args=[candidate.pk])
        self.assertEqual(Client().get(preview).status_code, 302)
        response = self.viewer_client.get(preview)
        self.assertEqual(response["Content-Type"], "image/webp")
        self.assertIn("private", response["Cache-Control"])
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(self.viewer_client.post(preview).status_code, 405)
        self.assertFalse(CompanyDirectoryLogo.objects.exists())
        public_url = f"/api/matching/advertisers/{self.entry.pk}/logo/"
        unauthenticated = Client(HTTP_HOST="localhost:3100").get(public_url)
        self.assertEqual(unauthenticated.status_code, 401)
        self.assertEqual(unauthenticated.json()["error"], "LOGIN_REQUIRED")
        self.entry.status = "PUBLISHED"
        self.entry.save(update_fields=["status"])
        public = self.creator.get(public_url)
        self.assertEqual(public.status_code, 404)
        self.assertEqual(public.json()["error"], "NOT_FOUND")

    def test_unconfirmed_and_restricted_rights_cannot_be_approved(self):
        for rights in ("UNKNOWN", "RESTRICTED"):
            with self.subTest(rights=rights):
                candidate = self.candidate(rights_status=rights, usage_conditions="사용 조건·승낙 검토 대기")
                with self.assertRaises(ValidationError):
                    self.transition(candidate, "approve")
                candidate.refresh_from_db()
                self.assertEqual(candidate.status, "PENDING")
        self.assertFalse(CompanyDirectoryLogo.objects.exists())

    def test_reviewed_label_without_basis_is_invalid(self):
        form = LogoCandidateForm(data={**self.form_data(), "rights_status": "REVIEWED"})
        self.assertFalse(form.is_valid())
        self.assertIn("rights_basis", form.errors)

    def test_apply_requires_separate_approval_and_keeps_entry_state(self):
        candidate = self.reviewed()
        with self.assertRaises(ValidationError):
            self.transition(candidate, "apply")
        self.transition(candidate, "approve")
        self.assertFalse(CompanyDirectoryLogo.objects.exists())
        candidate.refresh_from_db()
        self.assertEqual(candidate.reviewed_by, self.manager)
        self.assertIsNotNone(candidate.reviewed_at)
        self.transition(candidate, "apply")
        candidate.refresh_from_db()
        logo = CompanyDirectoryLogo.objects.get(entry=self.entry)
        self.assertEqual(candidate.applied_version, logo.version)
        self.assertEqual(candidate.status, "APPLIED")
        self.assertIsNotNone(candidate.applied_at)
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.status, "DRAFT")
        self.assertIsNone(self.entry.linked_business_id)
        self.assertEqual(OperationLog.objects.filter(directory_entry=self.entry).count(), 2)

    def test_apply_rechecks_image_and_rights_after_approval(self):
        candidate = self.reviewed()
        self.transition(candidate, "approve")
        for update in ({"rights_status": "RESTRICTED"}, {"rights_status": "REVIEWED", "content": b"invalid"}):
            CompanyLogoCandidate.objects.filter(pk=candidate.pk).update(**update)
            with self.assertRaises(ValidationError):
                self.transition(candidate, "apply")
        self.assertFalse(CompanyDirectoryLogo.objects.exists())

    def test_viewer_cannot_mutate_or_approve(self):
        candidate = self.reviewed()
        with self.assertRaises(PermissionDenied):
            self.transition(candidate, "approve", self.viewer)
        self.assertEqual(self.viewer_client.post(reverse("admin:matching_companylogocandidate_add"), self.form_data()).status_code, 403)
        self.assertEqual(self.viewer_client.post(reverse("admin:matching_companylogocandidate_change", args=[candidate.pk]), self.form_data(candidate)).status_code, 403)
        self.assertNotContains(self.viewer_client.get(self.changelist), 'value="apply_candidates"')

    def test_edit_invalidates_previous_approval(self):
        candidate = self.reviewed()
        self.transition(candidate, "approve")
        response = self.admin.post(reverse("admin:matching_companylogocandidate_change", args=[candidate.pk]), self.form_data(candidate))
        self.assertEqual(response.status_code, 302)
        candidate.refresh_from_db()
        self.assertEqual(candidate.status, "PENDING")
        self.assertIsNone(candidate.reviewed_at)
        self.assertIsNone(candidate.reviewed_by)
        with self.assertRaises(ValidationError):
            self.transition(candidate, "apply")

    def test_approve_edit_reapprove_preserves_original_review_evidence(self):
        candidate = self.reviewed()
        self.transition(candidate, "approve")
        first = CompanyLogoReview.objects.get(candidate=candidate)
        original = (bytes(first.content), first.source_url, first.source_page_url, first.usage_conditions, first.rights_basis, first.reviewed_by_id, first.reviewed_at)
        data = {**self.form_data(candidate), "source_url": "https://brand.example.test/new.png", "rights_basis": "변경 파일의 별도 검토 근거", "image_file": self.image((0, 0, 255, 255))}
        self.assertEqual(self.admin.post(reverse("admin:matching_companylogocandidate_change", args=[candidate.pk]), data).status_code, 302)
        candidate.refresh_from_db()
        self.assertIsNone(candidate.approved_review)
        with self.assertRaises(ValidationError):
            self.transition(candidate, "apply")
        self.transition(candidate, "approve")
        first.refresh_from_db()
        self.assertEqual((bytes(first.content), first.source_url, first.source_page_url, first.usage_conditions, first.rights_basis, first.reviewed_by_id, first.reviewed_at), original)
        self.assertEqual(candidate.reviews.count(), 2)
        second = candidate.reviews.exclude(pk=first.pk).get()
        self.assertNotEqual(bytes(second.content), original[0])
        self.assertEqual(second.source_url, data["source_url"])
        candidate.refresh_from_db()
        self.assertEqual(candidate.approved_review, second.pk)
        with self.assertRaises(ValidationError):
            first.save()
        self.assertEqual(self.admin.post(reverse("admin:matching_companylogoreview_change", args=[first.pk]), {"rights_basis": "변조"}).status_code, 403)
        preview = reverse("admin:matching_companylogoreview_preview", args=[first.pk])
        self.assertEqual(Client().get(preview).status_code, 302)
        self.assertEqual(bytes(self.viewer_client.get(preview).content), original[0])

    def test_changed_provenance_cannot_apply_against_an_old_review(self):
        candidate = self.reviewed()
        self.transition(candidate, "approve")
        CompanyLogoCandidate.objects.filter(pk=candidate.pk).update(source_url="https://brand.example.test/replaced.png")
        with self.assertRaisesMessage(ValidationError, "승인 당시 검수 기록과 다릅니다"):
            self.transition(candidate, "apply")
        self.assertFalse(CompanyDirectoryLogo.objects.exists())

    def test_sequential_logo_replacement_preserves_both_applied_records(self):
        first, second = self.reviewed(), self.reviewed()
        second.content = normalize_logo(self.image((0, 0, 255, 255)))
        second.save()
        for candidate in (first, second):
            self.transition(candidate, "approve")
            self.transition(candidate, "apply")
        first.refresh_from_db()
        second.refresh_from_db()
        logo = CompanyDirectoryLogo.objects.get(entry=self.entry)
        self.assertEqual(logo.version, second.applied_version)
        self.assertNotEqual(first.applied_version, second.applied_version)
        self.assertEqual((first.status, second.status), ("APPLIED", "APPLIED"))
        self.assertEqual(bytes(logo.content), bytes(second.reviews.get().content))
        self.assertNotEqual(bytes(first.reviews.get().content), bytes(logo.content))
        response = self.admin.get(reverse("admin:matching_companydirectorylogo_change", args=[logo.pk]))
        self.assertContains(response, reverse("admin:matching_companylogocandidate_change", args=[second.pk]))
        self.assertNotContains(response, reverse("admin:matching_companylogocandidate_change", args=[first.pk]))

    def test_expired_reauthentication_cannot_apply_an_approved_candidate(self):
        candidate = self.reviewed()
        self.transition(candidate, "approve")
        store = import_module(settings.SESSION_ENGINE).SessionStore(session_key=self.admin.cookies[settings.ADMIN_SESSION_COOKIE_NAME].value)
        marker = store["admin_auth"]
        marker["reauth"] = time.time() - settings.ADMIN_REAUTH_SECONDS - 1
        store["admin_auth"] = marker
        store.save()
        response = self.admin.post(self.changelist, {"action": "apply_candidates", "_selected_action": str(candidate.pk), "confirm_action": "apply_candidates", "operation_reason": "support"})
        self.assertContains(response, "본인 확인이 필요합니다", status_code=403)
        candidate.refresh_from_db()
        self.assertEqual(candidate.status, "APPROVED")
        self.assertFalse(CompanyDirectoryLogo.objects.exists())

    def test_applied_record_cannot_be_edited_rejected_or_deleted(self):
        candidate = self.reviewed()
        self.transition(candidate, "approve")
        self.transition(candidate, "apply")
        for action in ("approve", "apply", "reject"):
            with self.assertRaises(ValidationError):
                self.transition(candidate, action)
        for suffix in ("change", "delete"):
            self.assertEqual(self.admin.post(reverse(f"admin:matching_companylogocandidate_{suffix}", args=[candidate.pk]), self.form_data(candidate)).status_code, 403)
        self.assertTrue(CompanyDirectoryLogo.objects.exists())

    def test_admin_apply_has_confirmation_and_operation_reason(self):
        candidate = self.reviewed()
        data = {"action": "approve_candidates", "_selected_action": str(candidate.pk)}
        self.assertContains(self.admin.post(self.changelist, data), "사용 범위 검토 후 적용 승인")
        self.assertEqual(self.admin.post(self.changelist, {**data, "confirm_action": "approve_candidates"}).status_code, 302)
        data["action"] = "apply_candidates"
        self.assertContains(self.admin.post(self.changelist, data), "검수 후보를 로고에 적용")
        response = self.admin.post(self.changelist, {**data, "confirm_action": "apply_candidates"})
        self.assertContains(response, "처리 사유를 선택해 주세요.")
        self.assertFalse(CompanyDirectoryLogo.objects.exists())
        response = self.admin.post(self.changelist, {**data, "confirm_action": "apply_candidates", "operation_reason": "support"})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(CompanyDirectoryLogo.objects.exists())

    def test_multiple_candidates_for_same_entry_cannot_apply_as_batch(self):
        first, second = self.reviewed(), self.reviewed()
        self.transition(first, "approve")
        self.transition(second, "approve")
        with self.assertRaises(ValidationError):
            transition_logo_candidates(self.manager, CompanyLogoCandidate.objects.all(), "apply")
        self.assertFalse(CompanyDirectoryLogo.objects.exists())

    def test_invalid_member_rolls_back_whole_review_batch(self):
        first, second = self.reviewed(), self.candidate()
        with self.assertRaises(ValidationError):
            transition_logo_candidates(self.manager, CompanyLogoCandidate.objects.filter(pk__in=[first.pk, second.pk]), "approve")
        self.assertFalse(CompanyLogoCandidate.objects.exclude(status="PENDING").exists())
        self.assertFalse(OperationLog.objects.exists())
        self.assertFalse(CompanyLogoReview.objects.exists())

    def test_rejected_candidate_preserves_source_and_existing_logo(self):
        logo = CompanyDirectoryLogo.objects.create(entry=self.entry, content=normalize_logo(self.image()))
        candidate = self.candidate(rights_status="RESTRICTED")
        self.transition(candidate, "reject")
        candidate.refresh_from_db()
        logo.refresh_from_db()
        self.assertEqual(candidate.status, "REJECTED")
        self.assertEqual(candidate.source_url, "https://brand.example.test/logo.png")
        self.assertIsNotNone(logo.content)

    def test_form_rejects_untrusted_file_formats_and_sizes(self):
        for upload in (SimpleUploadedFile("logo.svg", b"<svg/>", content_type="image/svg+xml"), SimpleUploadedFile("logo.png", b"x" * (2 * 1024 * 1024 + 1))):
            form = LogoCandidateForm(data=self.form_data(), files={"image_file": upload})
            self.assertFalse(form.is_valid())
            self.assertIn("image_file", form.errors)

    def test_source_urls_require_http_without_credentials(self):
        for url in ("https://secret:password@brand.example.test/logo.png", "file:///tmp/logo.png", "javascript:alert(1)"):
            form = LogoCandidateForm(data={**self.form_data(), "source_url": url})
            self.assertFalse(form.is_valid())
            self.assertIn("source_url", form.errors)
        form = DirectoryEntryForm(data={"name": self.entry.name, "website": self.entry.website, "logo_source_url": "https://secret:password@brand.example.test/logo.png", "logo_source_page": self.entry.website}, files={"logo_upload": self.image()})
        self.assertFalse(form.is_valid())
        self.assertTrue(form.non_field_errors())
