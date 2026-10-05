"""후보 수집은 공개 반영과 구분하며 출처·검수·적용 경계를 검증한다."""

import io
import time
from importlib import import_module
from unittest.mock import patch

import pyotp
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from accounts.admin_security import decrypt_secret, revoke_sessions
from accounts.models import AdminAuditEvent, AdminCredential
from accounts.operator_roles import OPERATIONS_MANAGER, OPERATIONS_VIEWER
from compliance.test_factories import member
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
        self.password = "synthetic-logo-workflow-password-987"
        self.manager = User.objects.create_user(
            username="logo-review-manager", is_staff=True, password=self.password
        )
        self.manager.groups.add(Group.objects.get(name=OPERATIONS_MANAGER))
        self.viewer = User.objects.create_user(username="logo-review-viewer", is_staff=True)
        self.viewer.groups.add(Group.objects.get(name=OPERATIONS_VIEWER))
        self.entry = CompanyDirectoryEntry.objects.create(
            name="후보 테스트 기업", website="https://brand.example.test"
        )
        self.admin = Client()
        force_admin_login(self.admin, self.manager)
        self.viewer_client = Client()
        force_admin_login(self.viewer_client, self.viewer)
        self.changelist = reverse("admin:matching_companylogocandidate_changelist")
        self.apply_url = reverse("admin:matching_companylogocandidate_apply_confirm")
        creator = User.objects.create_user(username="logo-review-creator")
        member(creator)
        CreatorProfile.objects.create(user=creator, consented_at=timezone.now())
        make_channel(creator, "logo-review-channel", "로고 검수 채널")
        self.creator = Client(HTTP_HOST="localhost:3100")
        self.creator.force_login(creator)

    def image(self, color=(0, 0, 0, 255)):
        output = io.BytesIO()
        Image.new("RGBA", (601, 68), color).save(output, format="PNG")
        return SimpleUploadedFile("wordmark.png", output.getvalue(), content_type="image/png")

    def candidate(self, **kwargs):
        return CompanyLogoCandidate.objects.create(
            entry=self.entry,
            content=normalize_logo(self.image()),
            source_url="https://brand.example.test/logo.png",
            source_page_url=self.entry.website,
            created_by=self.manager,
            **kwargs,
        )

    def reviewed(self):
        return self.candidate(
            rights_status="REVIEWED",
            rights_basis="테스트용 기업 식별 표시 사용 범위와 제한을 검토한 기록",
        )

    def transition(self, candidate, action, actor=None):
        return transition_logo_candidates(
            actor or self.manager, CompanyLogoCandidate.objects.filter(pk=candidate.pk), action
        )

    def form_data(self, candidate=None):
        return {
            "entry": str(self.entry.pk),
            "source_url": "https://brand.example.test/logo.png",
            "source_page_url": self.entry.website,
            "rights_status": candidate.rights_status if candidate else "UNKNOWN",
            "rights_basis": candidate.rights_basis if candidate else "",
            "usage_conditions": "공개 재사용 허락 미확인",
        }

    def application(self, candidate):
        response = self.admin.post(
            self.changelist, {"action": "apply_candidates", "_selected_action": str(candidate.pk)}
        )
        self.assertContains(response, "검수 후보를 로고에 적용")
        return {
            "action": "apply_candidates",
            "confirm_action": "apply_candidates",
            "_selected_action": str(candidate.pk),
            "application_token": response.context["application_token"],
            "operation_reason": "support",
        }

    def age_auth(self, field="reauth", seconds=None, client=None):
        browser = client or self.admin
        store = import_module(settings.SESSION_ENGINE).SessionStore(
            session_key=browser.cookies[settings.ADMIN_SESSION_COOKIE_NAME].value
        )
        marker = store["admin_auth"]
        marker[field] = time.time() - (seconds or settings.ADMIN_REAUTH_SECONDS + 1)
        store["admin_auth"] = marker
        store.save()

    def factor_data(self):
        credential = AdminCredential.objects.get(user=self.manager)
        return {
            "password": self.password,
            "token": pyotp.TOTP(decrypt_secret(credential.secret)).now(),
        }

    def test_url_only_intake_never_fetches_or_publishes(self):
        with patch("requests.get") as fetch:
            response = self.admin.post(
                reverse("admin:matching_companylogocandidate_add"), self.form_data()
            )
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
        response = self.admin.post(
            reverse("admin:matching_companylogocandidate_add"),
            {**self.form_data(), "image_file": self.image()},
        )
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
        # Candidate intake must stay a private research draft until actual application.
        self.assertEqual(self.entry.status, "DRAFT")
        public = self.creator.get(public_url)
        self.assertEqual(public.status_code, 404)
        self.assertEqual(public.json()["error"], "NOT_FOUND")

    def test_unconfirmed_and_restricted_rights_cannot_be_approved(self):
        for rights in ("UNKNOWN", "RESTRICTED"):
            with self.subTest(rights=rights):
                candidate = self.candidate(
                    rights_status=rights, usage_conditions="사용 조건·승낙 검토 대기"
                )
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
        for update in (
            {"rights_status": "RESTRICTED"},
            {"rights_status": "REVIEWED", "content": b"invalid"},
        ):
            CompanyLogoCandidate.objects.filter(pk=candidate.pk).update(**update)
            with self.assertRaises(ValidationError):
                self.transition(candidate, "apply")
        self.assertFalse(CompanyDirectoryLogo.objects.exists())

    def test_viewer_cannot_mutate_or_approve(self):
        candidate = self.reviewed()
        with self.assertRaises(PermissionDenied):
            self.transition(candidate, "approve", self.viewer)
        self.assertEqual(
            self.viewer_client.post(
                reverse("admin:matching_companylogocandidate_add"), self.form_data()
            ).status_code,
            403,
        )
        self.assertEqual(
            self.viewer_client.post(
                reverse("admin:matching_companylogocandidate_change", args=[candidate.pk]),
                self.form_data(candidate),
            ).status_code,
            403,
        )
        self.assertNotContains(self.viewer_client.get(self.changelist), 'value="apply_candidates"')

    def test_edit_invalidates_previous_approval(self):
        candidate = self.reviewed()
        self.transition(candidate, "approve")
        response = self.admin.post(
            reverse("admin:matching_companylogocandidate_change", args=[candidate.pk]),
            self.form_data(candidate),
        )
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
        original = (
            bytes(first.content),
            first.source_url,
            first.source_page_url,
            first.usage_conditions,
            first.rights_basis,
            first.reviewed_by_id,
            first.reviewed_at,
        )
        data = {
            **self.form_data(candidate),
            "source_url": "https://brand.example.test/new.png",
            "rights_basis": "변경 파일의 별도 검토 근거",
            "image_file": self.image((0, 0, 255, 255)),
        }
        self.assertEqual(
            self.admin.post(
                reverse("admin:matching_companylogocandidate_change", args=[candidate.pk]), data
            ).status_code,
            302,
        )
        candidate.refresh_from_db()
        self.assertIsNone(candidate.approved_review)
        with self.assertRaises(ValidationError):
            self.transition(candidate, "apply")
        self.transition(candidate, "approve")
        first.refresh_from_db()
        self.assertEqual(
            (
                bytes(first.content),
                first.source_url,
                first.source_page_url,
                first.usage_conditions,
                first.rights_basis,
                first.reviewed_by_id,
                first.reviewed_at,
            ),
            original,
        )
        self.assertEqual(candidate.reviews.count(), 2)
        second = candidate.reviews.exclude(pk=first.pk).get()
        self.assertNotEqual(bytes(second.content), original[0])
        self.assertEqual(second.source_url, data["source_url"])
        candidate.refresh_from_db()
        self.assertEqual(candidate.approved_review, second.pk)
        with self.assertRaises(ValidationError):
            first.save()
        self.assertEqual(
            self.admin.post(
                reverse("admin:matching_companylogoreview_change", args=[first.pk]),
                {"rights_basis": "변조"},
            ).status_code,
            403,
        )
        preview = reverse("admin:matching_companylogoreview_preview", args=[first.pk])
        self.assertEqual(Client().get(preview).status_code, 302)
        self.assertEqual(bytes(self.viewer_client.get(preview).content), original[0])

    def test_changed_provenance_cannot_apply_against_an_old_review(self):
        candidate = self.reviewed()
        self.transition(candidate, "approve")
        CompanyLogoCandidate.objects.filter(pk=candidate.pk).update(
            source_url="https://brand.example.test/replaced.png"
        )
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
        response = self.admin.get(
            reverse("admin:matching_companydirectorylogo_change", args=[logo.pk])
        )
        self.assertContains(
            response, reverse("admin:matching_companylogocandidate_change", args=[second.pk])
        )
        self.assertNotContains(
            response, reverse("admin:matching_companylogocandidate_change", args=[first.pk])
        )

    def test_applied_record_cannot_be_edited_rejected_or_deleted(self):
        candidate = self.reviewed()
        self.transition(candidate, "approve")
        self.transition(candidate, "apply")
        for action in ("approve", "apply", "reject"):
            with self.assertRaises(ValidationError):
                self.transition(candidate, action)
        for suffix in ("change", "delete"):
            self.assertEqual(
                self.admin.post(
                    reverse(f"admin:matching_companylogocandidate_{suffix}", args=[candidate.pk]),
                    self.form_data(candidate),
                ).status_code,
                403,
            )
        self.assertTrue(CompanyDirectoryLogo.objects.exists())

    def test_admin_apply_has_confirmation_and_operation_reason(self):
        candidate = self.reviewed()
        data = {"action": "approve_candidates", "_selected_action": str(candidate.pk)}
        self.assertContains(self.admin.post(self.changelist, data), "사용 범위 검토 후 적용 승인")
        self.assertEqual(
            self.admin.post(
                self.changelist, {**data, "confirm_action": "approve_candidates"}
            ).status_code,
            302,
        )
        data["action"] = "apply_candidates"
        self.assertContains(self.admin.post(self.changelist, data), "검수 후보를 로고에 적용")
        data = self.application(candidate)
        response = self.admin.post(self.apply_url, {**data, "operation_reason": ""})
        self.assertContains(response, "처리 사유를 선택해 주세요.")
        self.assertFalse(CompanyDirectoryLogo.objects.exists())
        response = self.admin.post(self.apply_url, data)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(CompanyDirectoryLogo.objects.exists())

    def test_recent_login_applies_exact_selection_without_another_factor(self):
        candidate = self.reviewed()
        self.transition(candidate, "approve")
        # 실제 HTTP 비밀번호·MFA 로그인으로 최근 인증이 로고 적용에 인정되는지 확인한다.
        self.admin.post(reverse("admin:logout"))
        self.admin.post(
            reverse("admin:login"), {"username": self.manager.username, "password": self.password}
        )
        self.assertEqual(
            self.admin.post(
                reverse("admin:security_mfa"), {"token": self.factor_data()["token"]}
            ).status_code,
            302,
        )
        response = self.admin.post(self.apply_url, self.application(candidate))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(AdminAuditEvent.objects.filter(event="reauth_succeeded").count(), 0)
        self.assertEqual(
            AdminAuditEvent.objects.filter(event="sensitive_action", reason="support").count(), 1
        )

    def test_old_mfa_session_applies_exact_selection_without_new_factor(self):
        first, second = self.reviewed(), self.reviewed()
        for candidate in (first, second):
            self.transition(candidate, "approve")
        data = self.application(first)
        self.age_auth()
        self.assertEqual(self.admin.post(self.apply_url, data).status_code, 302)
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual((first.status, second.status), ("APPLIED", "APPROVED"))
        self.assertFalse(AdminAuditEvent.objects.filter(event__startswith="reauth_").exists())
        self.assertEqual(
            AdminAuditEvent.objects.filter(event="sensitive_action", reason="support").count(), 1
        )
        self.assertEqual(OperationLog.objects.filter(action="검수 로고 적용").count(), 1)

    def test_replay_and_duplicate_submit_do_not_apply_or_audit_again(self):
        candidate = self.reviewed()
        self.transition(candidate, "approve")
        data = self.application(candidate)
        self.assertEqual(self.admin.post(self.apply_url, data).status_code, 302)
        original = CompanyDirectoryLogo.objects.get().version
        for _ in range(2):
            self.assertEqual(self.admin.post(self.apply_url, data).status_code, 403)
        self.assertEqual(CompanyDirectoryLogo.objects.get().version, original)
        self.assertEqual(OperationLog.objects.filter(action="검수 로고 적용").count(), 1)
        self.assertEqual(AdminAuditEvent.objects.filter(event="sensitive_action").count(), 1)

    def test_signed_intent_rejects_target_reason_action_and_signature_tampering(self):
        first, second = self.reviewed(), self.reviewed()
        for candidate in (first, second):
            self.transition(candidate, "approve")
        data = self.application(first)
        self.age_auth()
        from .logo_application import sign_application
        from .logo_candidates import application_snapshot

        request = self.admin.get(self.changelist).wsgi_request
        data["application_token"] = sign_application(
            request,
            application_snapshot(CompanyLogoCandidate.objects.filter(pk=first.pk)),
            "support",
        )
        for update in (
            {"_selected_action": str(second.pk)},
            {"select_across": "1"},
            {"operation_reason": "incident"},
            {"action": "withdraw_member"},
            {"application_token": data["application_token"] + "broken"},
        ):
            with self.subTest(update=list(update)):
                self.assertEqual(
                    self.admin.post(self.apply_url, {**data, **update}).status_code, 403
                )
        self.assertFalse(CompanyDirectoryLogo.objects.exists())
        self.assertFalse(AdminAuditEvent.objects.filter(event="reauth_succeeded").exists())

    def test_changed_candidate_review_or_hash_cannot_use_the_old_confirmation(self):
        for field, value in (
            ("source_url", "https://brand.example.test/new.png"),
            ("content", b"changed"),
            ("approved_review", None),
        ):
            with self.subTest(field=field):
                candidate = self.reviewed()
                self.transition(candidate, "approve")
                data = self.application(candidate)
                CompanyLogoCandidate.objects.filter(pk=candidate.pk).update(**{field: value})
                self.assertEqual(self.admin.post(self.apply_url, data).status_code, 403)
        candidate = self.reviewed()
        self.transition(candidate, "approve")
        data = self.application(candidate)
        candidate.reviews.update(content_sha256="0" * 64)
        self.assertEqual(self.admin.post(self.apply_url, data).status_code, 403)
        self.assertFalse(CompanyDirectoryLogo.objects.exists())

    def test_candidate_change_before_lock_is_rechecked_under_application_lock(self):
        candidate = self.reviewed()
        self.transition(candidate, "approve")
        data = self.application(candidate)

        def change_then_apply(*args, **kwargs):
            CompanyLogoCandidate.objects.filter(pk=candidate.pk).update(
                source_page_url="https://changed.example.test"
            )
            return transition_logo_candidates(*args, **kwargs)

        with patch(
            "matching.directory_admin.transition_logo_candidates", side_effect=change_then_apply
        ):
            self.assertEqual(self.admin.post(self.apply_url, data).status_code, 403)
        self.assertFalse(CompanyDirectoryLogo.objects.exists())
        self.assertFalse(AdminAuditEvent.objects.filter(event="sensitive_action").exists())

    def test_confirmation_is_bound_to_operator_and_that_login_session(self):
        candidate = self.reviewed()
        self.transition(candidate, "approve")
        data = self.application(candidate)
        other = get_user_model().objects.create_user(username="another-logo-manager", is_staff=True)
        other.groups.add(Group.objects.get(name=OPERATIONS_MANAGER))
        browser = Client()
        force_admin_login(browser, other)
        self.assertEqual(browser.post(self.apply_url, data).status_code, 403)
        force_admin_login(browser, self.manager)
        self.assertEqual(browser.post(self.apply_url, data).status_code, 403)
        self.assertFalse(CompanyDirectoryLogo.objects.exists())

    def test_expired_idle_absolute_or_revoked_session_cannot_apply(self):
        candidate = self.reviewed()
        self.transition(candidate, "approve")
        for field, seconds in (
            ("seen", settings.ADMIN_IDLE_SECONDS + 1),
            ("started", settings.ADMIN_ABSOLUTE_SECONDS + 1),
        ):
            force_admin_login(self.admin, self.manager)
            data = self.application(candidate)
            self.age_auth(field, seconds)
            self.assertEqual(self.admin.post(self.apply_url, data).status_code, 302)
            self.assertFalse(CompanyDirectoryLogo.objects.exists())
        force_admin_login(self.admin, self.manager)
        data = self.application(candidate)
        revoke_sessions(self.manager, reason="incident")
        self.assertEqual(self.admin.post(self.apply_url, data).status_code, 302)
        self.assertFalse(CompanyDirectoryLogo.objects.exists())

    def test_expired_confirmation_returns_after_password_and_mfa_to_safe_selection(self):
        candidate = self.reviewed()
        self.transition(candidate, "approve")
        data = self.application(candidate)
        self.age_auth("seen", settings.ADMIN_IDLE_SECONDS + 1)
        expired = self.admin.post(self.apply_url, data)
        self.assertEqual(expired.status_code, 302)
        self.assertContains(self.admin.get(expired.url), "운영 센터 로그인")
        self.admin.post(
            reverse("admin:login"),
            {
                "username": self.manager.username,
                "password": self.password,
                "next": self.apply_url,
            },
        )
        resumed = self.admin.post(
            reverse("admin:security_mfa"), {"token": self.factor_data()["token"]}, follow=True
        )
        self.assertEqual(resumed.redirect_chain, [(self.apply_url, 302), (self.changelist, 302)])
        self.assertContains(resumed, "이전 요청은 자동으로 적용되지 않습니다.")
        candidate.refresh_from_db()
        self.assertEqual(candidate.status, "APPROVED")
        self.assertFalse(CompanyDirectoryLogo.objects.exists())
        self.assertFalse(AdminAuditEvent.objects.filter(event="sensitive_action").exists())
        # 재로그인으로 세션이 바뀌었으므로 이전 서명은 다시 사용하지 못한다.
        self.assertEqual(self.admin.post(self.apply_url, data).status_code, 403)
        self.assertEqual(
            self.admin.post(self.apply_url, self.application(candidate)).status_code, 302
        )

    def test_invalid_confirmation_has_safe_navigation_without_post_or_candidate_details(self):
        candidate = self.reviewed()
        self.transition(candidate, "approve")
        data = self.application(candidate)
        for update in (
            {"application_token": data["application_token"] + "broken"},
            {"action": "other"},
        ):
            with self.subTest(update=list(update)):
                response = self.admin.post(self.apply_url, {**data, **update})
                self.assertContains(
                    response, "이 요청으로 적용된 로고는 없습니다.", status_code=403
                )
                self.assertContains(response, f'href="{self.changelist}"', status_code=403)
                self.assertContains(response, "로고 후보 목록으로 돌아가기", status_code=403)
                self.assertNotContains(response, '<form method="post"', status_code=403)
                self.assertNotContains(response, data["application_token"], status_code=403)
                self.assertContains(self.admin.get(self.changelist), self.entry.name)
        CompanyLogoCandidate.objects.filter(pk=candidate.pk).update(
            source_url="https://changed.example.test/logo.png"
        )
        stale = self.admin.post(self.apply_url, data)
        self.assertContains(stale, "로고 후보 목록으로 돌아가기", status_code=403)
        self.assertFalse(CompanyDirectoryLogo.objects.exists())
        self.assertFalse(AdminAuditEvent.objects.filter(event="sensitive_action").exists())

    def test_confirmation_older_than_five_minutes_works_but_removed_permission_does_not(self):
        candidate = self.reviewed()
        self.transition(candidate, "approve")
        issued = time.time()
        data = self.application(candidate)
        with patch("time.time", return_value=issued + settings.ADMIN_REAUTH_SECONDS + 1):
            response = self.admin.post(
                self.changelist,
                {"action": "apply_candidates", "_selected_action": str(candidate.pk)},
            )
            self.assertNotContains(response, 'name="password"')
            self.assertNotContains(response, "인증 코드")
            self.assertNotContains(response, "5분")
            self.assertEqual(self.admin.post(self.apply_url, data).status_code, 302)
        force_admin_login(self.admin, self.manager)
        another = self.reviewed()
        self.transition(another, "approve")
        data = self.application(another)
        self.manager.groups.clear()
        self.assertEqual(self.admin.post(self.apply_url, data).status_code, 403)
        another.refresh_from_db()
        self.assertEqual(another.status, "APPROVED")

    def test_unconfirmed_mfa_credential_cannot_apply(self):
        candidate = self.reviewed()
        self.transition(candidate, "approve")
        data = self.application(candidate)
        AdminCredential.objects.filter(user=self.manager).update(confirmed_at=None)
        self.assertEqual(self.admin.post(self.apply_url, data).status_code, 302)
        self.assertFalse(CompanyDirectoryLogo.objects.exists())

    def test_revocation_after_snapshot_prevents_final_application(self):
        from .logo_candidates import application_snapshot

        candidate = self.reviewed()
        self.transition(candidate, "approve")
        data = self.application(candidate)

        def snapshot_then_revoke(queryset):
            result = application_snapshot(queryset)
            revoke_sessions(self.manager, reason="incident")
            return result

        with patch(
            "matching.directory_admin.application_snapshot", side_effect=snapshot_then_revoke
        ):
            self.assertIn(self.admin.post(self.apply_url, data).status_code, (400, 403))
        self.assertFalse(CompanyDirectoryLogo.objects.exists())

    def test_lock_wait_crossing_session_expiry_cannot_replace_logo(self):
        from django.db.models.query import QuerySet

        candidate = self.reviewed()
        self.transition(candidate, "approve")
        current = CompanyDirectoryLogo.objects.create(
            entry=self.entry, content=normalize_logo(self.image())
        )
        original_version = current.version
        original_fetch = QuerySet._fetch_all
        for locked_model in (
            AdminCredential,
            CompanyDirectoryEntry,
            CompanyLogoCandidate,
            CompanyDirectoryLogo,
        ):
            with self.subTest(lock=locked_model.__name__):
                force_admin_login(self.admin, self.manager)
                issued = time.time()
                with patch("time.time", return_value=issued):
                    data = self.application(candidate)
                clock = [issued + settings.ADMIN_ABSOLUTE_SECONDS - 0.1]
                waited = []

                def fetch_after_wait(queryset):
                    result = original_fetch(queryset)
                    if (
                        queryset.model is locked_model
                        and queryset.query.select_for_update
                        and not waited
                    ):
                        waited.append(True)
                        clock[0] = issued + settings.ADMIN_ABSOLUTE_SECONDS + 0.4
                    return result

                with patch("time.time", side_effect=lambda: clock[0]):
                    self.age_auth("started", settings.ADMIN_ABSOLUTE_SECONDS - 0.1)
                    self.age_auth("seen", 1)
                    with patch.object(QuerySet, "_fetch_all", fetch_after_wait):
                        response = self.admin.post(self.apply_url, data)
                self.assertTrue(waited)
                self.assertEqual(response.status_code, 403)
                current.refresh_from_db()
                self.assertEqual(current.version, original_version)
        self.assertFalse(AdminAuditEvent.objects.filter(event="sensitive_action").exists())
        self.assertFalse(OperationLog.objects.filter(action="검수 로고 적용").exists())

    def test_absent_logo_insert_crossing_session_expiry_rolls_back_tentative_write(self):
        candidate = self.reviewed()
        self.transition(candidate, "approve")
        issued = time.time()
        with patch("time.time", return_value=issued):
            data = self.application(candidate)
        clock = [issued + settings.ADMIN_ABSOLUTE_SECONDS - 0.1]
        original_write = CompanyDirectoryLogo.objects.update_or_create
        writes = []

        def insert_then_delay(*args, **kwargs):
            self.assertFalse(CompanyDirectoryLogo.objects.exists())
            result = original_write(*args, **kwargs)
            self.assertTrue(result[1])
            self.assertTrue(CompanyDirectoryLogo.objects.exists())
            writes.append(result[0].pk)
            clock[0] = issued + settings.ADMIN_ABSOLUTE_SECONDS + 0.4
            return result

        with patch("time.time", side_effect=lambda: clock[0]):
            self.age_auth("started", settings.ADMIN_ABSOLUTE_SECONDS - 0.1)
            self.age_auth("seen", 1)
            with patch.object(
                CompanyDirectoryLogo.objects, "update_or_create", side_effect=insert_then_delay
            ):
                response = self.admin.post(self.apply_url, data)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(len(writes), 1)
        self.assertFalse(CompanyDirectoryLogo.objects.exists())
        candidate.refresh_from_db()
        self.assertEqual(candidate.status, "APPROVED")
        self.assertIsNone(candidate.applied_at)
        self.assertIsNone(candidate.applied_version)
        self.assertFalse(AdminAuditEvent.objects.filter(event="sensitive_action").exists())
        self.assertFalse(OperationLog.objects.filter(action="검수 로고 적용").exists())

    def test_postwrite_idle_expiry_or_operator_access_change_rolls_back(self):
        for change in ("idle", "disabled", "permissions"):
            with self.subTest(change=change):
                force_admin_login(self.admin, self.manager)
                candidate = self.reviewed()
                self.transition(candidate, "approve")
                data = self.application(candidate)
                clock = [time.time()]
                original_write = CompanyDirectoryLogo.objects.update_or_create

                def write_then_change(*args, **kwargs):
                    result = original_write(*args, **kwargs)
                    if change == "idle":
                        clock[0] += settings.ADMIN_IDLE_SECONDS + 0.1
                    elif change == "disabled":
                        get_user_model().objects.filter(pk=self.manager.pk).update(is_active=False)
                    else:
                        self.manager.groups.clear()
                    return result

                with (
                    patch("time.time", side_effect=lambda: clock[0]),
                    patch.object(
                        CompanyDirectoryLogo.objects,
                        "update_or_create",
                        side_effect=write_then_change,
                    ),
                ):
                    self.assertEqual(self.admin.post(self.apply_url, data).status_code, 403)
                self.assertFalse(CompanyDirectoryLogo.objects.exists())
                candidate.refresh_from_db()
                self.assertEqual(candidate.status, "APPROVED")
                self.assertFalse(AdminAuditEvent.objects.filter(event="sensitive_action").exists())
                self.assertFalse(OperationLog.objects.filter(action="검수 로고 적용").exists())

    def test_logo_mutation_requires_post_and_csrf_but_get_recovers_navigation(self):
        candidate = self.reviewed()
        self.transition(candidate, "approve")
        browser = Client(enforce_csrf_checks=True)
        force_admin_login(browser, self.manager)
        browser.get(self.changelist)
        csrf = browser.cookies[settings.ADMIN_CSRF_COOKIE_NAME].value
        response = browser.post(
            self.changelist,
            {
                "action": "apply_candidates",
                "_selected_action": str(candidate.pk),
                "csrfmiddlewaretoken": csrf,
            },
        )
        data = {
            "action": "apply_candidates",
            "confirm_action": "apply_candidates",
            "_selected_action": str(candidate.pk),
            "operation_reason": "support",
            "application_token": response.context["application_token"],
        }
        self.assertRedirects(browser.get(self.apply_url), self.changelist)
        self.assertRedirects(browser.get(self.apply_url, data), self.changelist)
        self.assertEqual(browser.put(self.apply_url, data, HTTP_X_CSRFTOKEN=csrf).status_code, 405)
        self.assertEqual(self.viewer_client.get(self.apply_url).status_code, 403)
        self.assertEqual(browser.post(self.apply_url, data).status_code, 403)
        self.assertFalse(CompanyDirectoryLogo.objects.exists())
        self.assertEqual(
            browser.post(self.apply_url, {**data, "csrfmiddlewaretoken": csrf}).status_code, 302
        )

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
            transition_logo_candidates(
                self.manager,
                CompanyLogoCandidate.objects.filter(pk__in=[first.pk, second.pk]),
                "approve",
            )
        self.assertFalse(CompanyLogoCandidate.objects.exclude(status="PENDING").exists())
        self.assertFalse(OperationLog.objects.exists())
        self.assertFalse(CompanyLogoReview.objects.exists())

    def test_rejected_candidate_preserves_source_and_existing_logo(self):
        logo = CompanyDirectoryLogo.objects.create(
            entry=self.entry, content=normalize_logo(self.image())
        )
        candidate = self.candidate(rights_status="RESTRICTED")
        self.transition(candidate, "reject")
        candidate.refresh_from_db()
        logo.refresh_from_db()
        self.assertEqual(candidate.status, "REJECTED")
        self.assertEqual(candidate.source_url, "https://brand.example.test/logo.png")
        self.assertIsNotNone(logo.content)

    def test_form_rejects_untrusted_file_formats_and_sizes(self):
        for upload in (
            SimpleUploadedFile("logo.svg", b"<svg/>", content_type="image/svg+xml"),
            SimpleUploadedFile("logo.png", b"x" * (2 * 1024 * 1024 + 1)),
        ):
            form = LogoCandidateForm(data=self.form_data(), files={"image_file": upload})
            self.assertFalse(form.is_valid())
            self.assertIn("image_file", form.errors)

    def test_source_urls_require_http_without_credentials(self):
        for url in (
            "https://secret:password@brand.example.test/logo.png",
            "file:///tmp/logo.png",
            "javascript:alert(1)",
        ):
            form = LogoCandidateForm(data={**self.form_data(), "source_url": url})
            self.assertFalse(form.is_valid())
            self.assertIn("source_url", form.errors)
        form = DirectoryEntryForm(
            data={
                "name": self.entry.name,
                "website": self.entry.website,
                "logo_source_url": "https://secret:password@brand.example.test/logo.png",
                "logo_source_page": self.entry.website,
            },
            files={"logo_upload": self.image()},
        )
        self.assertFalse(form.is_valid())
        self.assertTrue(form.non_field_errors())


class LogoApplicationConcurrencyTests(TransactionTestCase):
    def test_absent_logo_postgres_insert_wait_crossing_session_expiry_rolls_back(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event

        from django.db import close_old_connections, connection

        if connection.vendor != "postgresql":
            self.skipTest("실제 INSERT 잠금 대기는 PostgreSQL에서 검증한다.")
        manager = get_user_model().objects.create_superuser(
            "insert-wait-logo-manager", "", "synthetic-password"
        )
        entry = CompanyDirectoryEntry.objects.create(
            name="생성 대기 기업", website="https://brand.example.test"
        )
        candidate = CompanyLogoCandidate.objects.create(
            entry=entry,
            content=normalize_logo(LogoCandidateTests.image(self)),
            source_url="https://brand.example.test/logo.png",
            source_page_url=entry.website,
            created_by=manager,
            rights_status="REVIEWED",
            rights_basis="테스트 검수 근거",
        )
        transition_logo_candidates(
            manager, CompanyLogoCandidate.objects.filter(pk=candidate.pk), "approve"
        )
        browser = Client()
        force_admin_login(browser, manager)
        issued = time.time()
        with patch("time.time", return_value=issued):
            response = browser.post(
                reverse("admin:matching_companylogocandidate_changelist"),
                {"action": "apply_candidates", "_selected_action": str(candidate.pk)},
            )
        data = {
            "action": "apply_candidates",
            "confirm_action": "apply_candidates",
            "_selected_action": str(candidate.pk),
            "operation_reason": "support",
            "application_token": response.context["application_token"],
        }
        store = import_module(settings.SESSION_ENGINE).SessionStore(
            session_key=browser.cookies[settings.ADMIN_SESSION_COOKIE_NAME].value
        )
        marker = store["admin_auth"]
        marker["started"] = issued
        marker["seen"] = issued + settings.ADMIN_ABSOLUTE_SECONDS - 0.1
        store["admin_auth"] = marker
        store.save()
        clock = [issued + settings.ADMIN_ABSOLUTE_SECONDS - 0.1]
        worker_ready = Event()
        worker_pid = []
        lock_key = 327497201

        def submit():
            close_old_connections()
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT pg_backend_pid()")
                    worker_pid.append(cursor.fetchone()[0])
                worker_ready.set()
                client = Client()
                client.cookies = browser.cookies.copy()
                return client.post(
                    reverse("admin:matching_companylogocandidate_apply_confirm"), data
                ).status_code
            finally:
                close_old_connections()

        # 테스트 DB의 BEFORE INSERT 훅으로 사전 기한 검사 후 실제 DB 대기를 만든다.
        with connection.cursor() as cursor:
            cursor.execute("""CREATE FUNCTION test_logo_insert_wait() RETURNS trigger LANGUAGE plpgsql AS $$
                BEGIN PERFORM pg_advisory_xact_lock(327497201); RETURN NEW; END; $$""")
            cursor.execute(
                "CREATE TRIGGER test_logo_insert_wait BEFORE INSERT ON matching_companydirectorylogo FOR EACH ROW EXECUTE FUNCTION test_logo_insert_wait()"
            )
            cursor.execute("SELECT pg_advisory_lock(%s)", [lock_key])
        waited = False
        try:
            with (
                patch("time.time", side_effect=lambda: clock[0]),
                ThreadPoolExecutor(max_workers=1) as pool,
            ):
                future = pool.submit(submit)
                try:
                    self.assertTrue(worker_ready.wait(timeout=5))
                    wait_until = time.monotonic() + 5
                    while time.monotonic() < wait_until:
                        with connection.cursor() as cursor:
                            cursor.execute(
                                "SELECT wait_event_type, wait_event FROM pg_stat_activity WHERE pid = %s",
                                [worker_pid[0]],
                            )
                            waited = cursor.fetchone() == ("Lock", "advisory")
                        if waited:
                            break
                        time.sleep(0.01)
                    self.assertFalse(CompanyDirectoryLogo.objects.exists())
                    clock[0] = issued + settings.ADMIN_ABSOLUTE_SECONDS + 0.4
                finally:
                    with connection.cursor() as cursor:
                        cursor.execute("SELECT pg_advisory_unlock(%s)", [lock_key])
                result = future.result(timeout=10)
        finally:
            with connection.cursor() as cursor:
                cursor.execute(
                    "DROP TRIGGER test_logo_insert_wait ON matching_companydirectorylogo"
                )
                cursor.execute("DROP FUNCTION test_logo_insert_wait()")
        self.assertTrue(waited, "INSERT 안에서 실제 PostgreSQL 잠금 대기를 관찰해야 한다.")
        self.assertEqual(result, 403)
        self.assertFalse(CompanyDirectoryLogo.objects.exists())
        candidate.refresh_from_db()
        self.assertEqual(candidate.status, "APPROVED")
        self.assertIsNone(candidate.applied_at)
        self.assertIsNone(candidate.applied_version)
        self.assertFalse(AdminAuditEvent.objects.filter(event="sensitive_action").exists())
        self.assertFalse(OperationLog.objects.filter(action="검수 로고 적용").exists())

    def test_simultaneous_final_posts_apply_and_audit_exactly_once(self):
        self.concurrent_application(stale=False)

    def test_simultaneous_old_mfa_session_posts_apply_once(self):
        self.concurrent_application(stale=True)

    def concurrent_application(self, *, stale):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        from django.db import close_old_connections

        manager = get_user_model().objects.create_superuser(
            "parallel-logo-manager", "", "synthetic-password"
        )
        entry = CompanyDirectoryEntry.objects.create(
            name="동시 적용 기업", website="https://brand.example.test"
        )
        candidate = CompanyLogoCandidate.objects.create(
            entry=entry,
            content=normalize_logo(LogoCandidateTests.image(self)),
            source_url="https://brand.example.test/logo.png",
            source_page_url=entry.website,
            created_by=manager,
            rights_status="REVIEWED",
            rights_basis="테스트 검수 근거",
        )
        transition_logo_candidates(
            manager, CompanyLogoCandidate.objects.filter(pk=candidate.pk), "approve"
        )
        browser = Client()
        force_admin_login(browser, manager)
        response = browser.post(
            reverse("admin:matching_companylogocandidate_changelist"),
            {"action": "apply_candidates", "_selected_action": str(candidate.pk)},
        )
        data = {
            "action": "apply_candidates",
            "confirm_action": "apply_candidates",
            "_selected_action": str(candidate.pk),
            "operation_reason": "support",
            "application_token": response.context["application_token"],
        }
        if stale:
            store = import_module(settings.SESSION_ENGINE).SessionStore(
                session_key=browser.cookies[settings.ADMIN_SESSION_COOKIE_NAME].value
            )
            marker = store["admin_auth"]
            marker["reauth"] -= settings.ADMIN_REAUTH_SECONDS + 1
            store["admin_auth"] = marker
            store.save()
        barrier = Barrier(2)

        def submit():
            close_old_connections()
            try:
                client = Client()
                client.cookies = browser.cookies.copy()
                barrier.wait(timeout=10)
                return client.post(
                    reverse("admin:matching_companylogocandidate_apply_confirm"), data
                ).status_code
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: submit(), range(2)))
        self.assertEqual(sorted(results), [302, 403])
        self.assertFalse(AdminAuditEvent.objects.filter(event__startswith="reauth_").exists())
        self.assertEqual(CompanyDirectoryLogo.objects.count(), 1)
        self.assertEqual(OperationLog.objects.filter(action="검수 로고 적용").count(), 1)
        self.assertEqual(AdminAuditEvent.objects.filter(event="sensitive_action").count(), 1)
