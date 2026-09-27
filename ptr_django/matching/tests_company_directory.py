"""운영 입력, 공개 전이, 통합 목록과 가입 계정 연결을 검증한다."""

import io
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Event
from unittest import skipUnless

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, close_old_connections, connection, transaction
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from accounts.operator_roles import OPERATIONS_MANAGER, OPERATIONS_VIEWER
from accounts.services import withdraw_user
from creators.models import CreatorProfile

from .directory_services import transition_entries
from .models import (
    Campaign,
    CompanyAdvertisingEvidence,
    CompanyDirectoryEntry,
    CompanyDirectoryLogo,
    OperationLog,
)
from .tests_discovery import PITCH_CAMPAIGN, make_business, make_channel


@override_settings(MATCHING_EMAIL_ENABLED=False)
class CompanyDirectoryTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.manager = User.objects.create_user(username="directory-manager", is_staff=True)
        self.manager.groups.add(Group.objects.get(name=OPERATIONS_MANAGER))
        self.viewer = User.objects.create_user(username="directory-viewer", is_staff=True)
        self.viewer.groups.add(Group.objects.get(name=OPERATIONS_VIEWER))
        creator = User.objects.create_user(username="directory-creator")
        CreatorProfile.objects.create(user=creator, consented_at=timezone.now())
        self.channel = make_channel(creator, "directory-test-channel", "테스트 채널")
        self.creator = Client(HTTP_HOST="localhost:3100")
        self.creator.force_login(creator)
        self.admin = Client()
        self.admin.force_login(self.manager)
        business_user = User.objects.create_user(username="directory-business")
        self.business = make_business(business_user, "가입 기업")
        self.entry = CompanyDirectoryEntry.objects.create(
            name="조사 기업",
            website="https://external.example.test",
            internal_note="외부 공개 금지 메모",
            created_by=self.manager,
            updated_by=self.manager,
        )
        self.evidence = CompanyAdvertisingEvidence.objects.create(
            entry=self.entry,
            source="YOUTUBE",
            url="https://www.youtube.com/watch?v=example",
            internal_note="근거 내부 메모",
        )

    def query(self):
        return CompanyDirectoryEntry.objects.filter(pk=self.entry.pk)

    def publish(self):
        transition_entries(self.manager, self.query(), "publish")
        self.entry.refresh_from_db()

    def url(self, action):
        return reverse("admin:matching_companydirectoryentry_operate", args=[self.entry.pk, action])

    def form_data(self, delete=False):
        return {
            "name": self.entry.name,
            "website": self.entry.website,
            "description": "기업 소개",
            "internal_note": "내부 메모",
            "evidence-TOTAL_FORMS": "1",
            "evidence-INITIAL_FORMS": "1",
            "evidence-MIN_NUM_FORMS": "0",
            "evidence-MAX_NUM_FORMS": "1000",
            "evidence-0-id": str(self.evidence.pk),
            "evidence-0-entry": str(self.entry.pk),
            "evidence-0-source": "YOUTUBE",
            "evidence-0-url": self.evidence.url,
            "evidence-0-checked_on": str(timezone.localdate()),
            **({"evidence-0-DELETE": "on"} if delete else {}),
        }

    def test_draft_publish_hide_and_private_fields(self):
        path = "/api/matching/company-directory/"
        self.assertEqual(self.creator.get(path).json()["total"], 1)
        self.publish()
        payload = self.creator.get(path).json()
        self.assertEqual(payload["total"], 2)
        item = next(item for item in payload["items"] if item["kind"] == "external")
        self.assertEqual(item["company"]["id"], str(self.entry.pk))
        self.assertEqual(item["company"]["last_checked_on"], str(timezone.localdate()))
        self.assertNotIn("공개 금지", str(payload))
        self.assertNotIn("근거 내부 메모", str(payload))
        self.assertNotIn("reputation", item["company"])
        self.assertNotIn("budget_min", item["company"])
        self.assertEqual(self.creator.get("/api/matching/companies/").json()["total"], 1)
        transition_entries(self.manager, self.query(), "hide", "기업 요청")
        self.assertEqual(self.creator.get(path).json()["total"], 1)
        self.assertEqual(OperationLog.objects.filter(directory_entry=self.entry).count(), 2)

    def test_bulk_publish_is_atomic_and_idempotent(self):
        missing = CompanyDirectoryEntry.objects.create(
            name="근거 없는 기업", website="https://missing.example.test"
        )
        with self.assertRaises(ValidationError):
            transition_entries(
                self.manager,
                CompanyDirectoryEntry.objects.filter(pk__in=[self.entry.pk, missing.pk]),
                "publish",
            )
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.status, "DRAFT")
        self.publish()
        published_at = self.entry.published_at
        self.assertEqual(transition_entries(self.manager, self.query(), "publish"), 0)
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.published_at, published_at)

    def test_duplicate_normalization_and_database_constraint(self):
        duplicate = CompanyDirectoryEntry(
            name="  조사 기업  ", website="https://EXTERNAL.example.test:443/#about"
        )
        with self.assertRaisesMessage(ValidationError, "이미 등록"):
            duplicate.full_clean()
        with self.assertRaises(IntegrityError), transaction.atomic():
            duplicate.save()
        # 도메인이 같아도 다른 브랜드는 허용한다.
        CompanyDirectoryEntry.objects.create(name="다른 브랜드", website=self.entry.website)

    def test_invalid_urls_and_future_evidence(self):
        for url in [
            "javascript:alert(1)",
            "https://secret@example.test",
            "https://example.test\\evil",
        ]:
            with self.subTest(url=url), self.assertRaises(ValidationError):
                CompanyDirectoryEntry(name="주소 검증", website=url).full_clean()
        self.evidence.checked_on = timezone.localdate() + timedelta(days=1)
        with self.assertRaises(ValidationError):
            self.evidence.full_clean()

    def test_registration_filters_budget_unknown_and_pagination(self):
        self.publish()
        Campaign.objects.create(
            business=self.business,
            status="RECEIVED",
            mode="DIRECT",
            published_at=timezone.now() - timedelta(days=1),
            desired_ppl_type="SHORTS",
            **PITCH_CAMPAIGN,
        )
        path = "/api/matching/company-directory/"
        self.assertEqual(self.creator.get(path, {"registration": "external"}).json()["total"], 1)
        self.assertEqual(self.creator.get(path, {"registration": "registered"}).json()["total"], 1)
        for filters in [{"budget_min": "1"}, {"ppl_type": "SHORTS"}]:
            payload = self.creator.get(path, filters).json()
            self.assertEqual([item["kind"] for item in payload["items"]], ["registered"])
        self.assertEqual(
            self.creator.get(path, {"ordering": "budget_desc"}).json()["items"][0]["kind"],
            "registered",
        )
        first = self.creator.get(path, {"limit": 1}).json()
        second = self.creator.get(path, {"limit": 1, "offset": 1}).json()
        self.assertEqual(first["total"], 2)
        self.assertNotEqual(first["items"][0], second["items"][0])
        self.assertEqual(first["items"][0]["kind"], "external")
        self.assertEqual(self.creator.get(path, {"keyword": "external.example"}).json()["total"], 1)
        self.assertEqual(self.creator.get(path, {"hide_contacted": "1"}).json()["total"], 2)
        self.assertEqual(self.creator.get(path, {"registration": "wrong"}).status_code, 400)
        self.assertEqual(Client(HTTP_HOST="localhost:3100").get(path).status_code, 401)

    def test_link_unlink_and_withdrawal_never_republish_external(self):
        self.publish()
        transition_entries(
            self.manager, self.query(), "link", "기업명·사이트 확인", self.business.pk
        )
        self.assertEqual(self.creator.get("/api/matching/company-directory/").json()["total"], 1)
        with self.assertRaises(ValidationError):
            transition_entries(self.manager, self.query(), "publish")
        other = CompanyDirectoryEntry.objects.create(name="다른 기업")
        with self.assertRaises(ValidationError):
            transition_entries(
                self.manager,
                CompanyDirectoryEntry.objects.filter(pk=other.pk),
                "link",
                "중복",
                self.business.pk,
            )
        self.business.status = "NEEDS_INFO"
        self.business.save()
        self.assertEqual(self.creator.get("/api/matching/company-directory/").json()["total"], 1)
        withdraw_user(self.business.user_id)
        self.assertEqual(self.creator.get("/api/matching/company-directory/").json()["total"], 0)
        transition_entries(self.manager, self.query(), "unlink", "잘못된 연결 정정")
        self.entry.refresh_from_db()
        self.assertIsNone(self.entry.linked_business_id)
        self.assertEqual(self.entry.status, "HIDDEN")

    def test_admin_confirmation_permission_and_csrf(self):
        response = self.admin.get(self.url("publish"))
        self.assertContains(response, "저장된 정보 미리보기")
        self.assertEqual(self.entry.status, "DRAFT")
        self.admin.post(self.url("publish"), {})
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.status, "DRAFT")
        self.assertEqual(
            self.admin.post(
                self.url("publish"), {"confirm_action": "directory_publish"}
            ).status_code,
            302,
        )
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.status, "PUBLISHED")
        self.admin.post(self.url("hide"), {"confirm_action": "directory_hide"})
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.status, "PUBLISHED")
        self.admin.force_login(self.viewer)
        for action in ["publish", "hide", "link", "unlink"]:
            self.assertEqual(
                self.admin.post(
                    self.url(action),
                    {"confirm_action": f"directory_{action}", "reason": "권한 우회"},
                ).status_code,
                403,
            )
        self.assertEqual(
            self.admin.get(
                reverse("admin:matching_companydirectoryentry_change", args=[self.entry.pk])
            ).status_code,
            200,
        )
        self.assertEqual(
            self.admin.get(
                reverse("admin:matching_companydirectoryentry_preview", args=[self.entry.pk])
            ).status_code,
            200,
        )
        with self.assertRaises(PermissionDenied):
            transition_entries(self.viewer, self.query(), "hide", "직접 호출")
        csrf = Client(enforce_csrf_checks=True)
        csrf.force_login(self.manager)
        self.assertEqual(
            csrf.post(
                self.url("hide"), {"confirm_action": "directory_hide", "reason": "CSRF 우회"}
            ).status_code,
            403,
        )

    def test_admin_inline_cannot_remove_last_public_evidence(self):
        self.publish()
        url = reverse("admin:matching_companydirectoryentry_change", args=[self.entry.pk])
        response = self.admin.post(url, self.form_data(delete=True))
        self.assertContains(response, "먼저 비공개")
        self.assertTrue(self.entry.evidence.exists())
        data = self.form_data()
        data["website"] = ""
        response = self.admin.post(url, data)
        self.assertContains(response, "공개 기업은 공식 사이트")
        self.entry.refresh_from_db()
        self.assertTrue(self.entry.website)

    def test_admin_bulk_action_uses_confirmation_and_locks_without_aggregate(self):
        url = reverse("admin:matching_companydirectoryentry_changelist")
        data = {"action": "publish_entries", "_selected_action": str(self.entry.pk)}
        self.assertContains(self.admin.post(url, data), "기업 공개")
        data["confirm_action"] = "directory_publish"
        self.assertEqual(self.admin.post(url, data).status_code, 302)
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.status, "PUBLISHED")

    def test_admin_logo_upload_and_nonpublic_logo_access(self):
        output = io.BytesIO()
        Image.new("RGB", (8, 8), "red").save(output, format="PNG")
        data = self.form_data()
        data["logo_upload"] = SimpleUploadedFile(
            "logo.png", output.getvalue(), content_type="image/png"
        )
        response = self.admin.post(
            reverse("admin:matching_companydirectoryentry_change", args=[self.entry.pk]), data
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(CompanyDirectoryLogo.objects.filter(entry=self.entry).exists())
        admin_logo = reverse("admin:matching_companydirectoryentry_logo", args=[self.entry.pk])
        self.assertEqual(self.admin.get(admin_logo).status_code, 200)
        public_logo = f"/api/matching/company-directory/{self.entry.pk}/logo/"
        self.assertEqual(self.creator.get(public_logo).status_code, 404)
        self.publish()
        response = self.creator.get(public_logo)
        self.assertEqual(response["Content-Type"], "image/webp")
        self.assertEqual(
            self.creator.get(public_logo, HTTP_IF_NONE_MATCH=response["ETag"]).status_code, 304
        )
        transition_entries(self.manager, self.query(), "hide", "숨김")
        self.assertEqual(
            self.creator.get(public_logo, HTTP_IF_NONE_MATCH=response["ETag"]).status_code, 404
        )

    def test_admin_add_saves_draft_and_includes_dashboard_search(self):
        data = {
            "name": "새 조사 기업",
            "website": "https://new.example.test",
            "evidence-TOTAL_FORMS": "0",
            "evidence-INITIAL_FORMS": "0",
            "evidence-MIN_NUM_FORMS": "0",
            "evidence-MAX_NUM_FORMS": "1000",
            "status": "PUBLISHED",
        }
        response = self.admin.post(reverse("admin:matching_companydirectoryentry_add"), data)
        self.assertEqual(response.status_code, 302)
        entry = CompanyDirectoryEntry.objects.get(name="새 조사 기업")
        self.assertEqual(entry.status, "DRAFT")
        self.assertEqual(entry.created_by, self.manager)
        self.assertContains(self.admin.get(reverse("admin:index")), "미가입 기업 초안")
        self.assertContains(
            self.admin.get(reverse("admin:operations_search"), {"q": "새 조사"}), "새 조사 기업"
        )

    def test_old_slot_can_insert_operation_log_without_new_columns(self):
        with connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO matching_operationlog (action, created_at) VALUES (%s, %s) RETURNING id",
                ["구버전 운영 기록", timezone.now()],
            )
            pk = cursor.fetchone()[0]
        self.assertEqual(OperationLog.objects.get(pk=pk).reason, "")


@skipUnless(connection.vendor == "postgresql", "PostgreSQL 행 잠금 검증")
class DirectoryLinkConcurrencyTests(TransactionTestCase):
    def test_link_can_finish_while_business_user_row_is_locked(self):
        User = get_user_model()
        manager = User.objects.create_superuser(
            username="directory-lock-manager", password="test-password"
        )
        user = User.objects.create_user(username="directory-lock-business")
        business = make_business(user, "동시 처리 기업")
        entry = CompanyDirectoryEntry.objects.create(name="동시 처리 조사 기업")
        locked, release = Event(), Event()

        def hold_user():
            close_old_connections()
            try:
                with transaction.atomic():
                    User.objects.select_for_update().get(pk=user.pk)
                    locked.set()
                    release.wait(10)
            finally:
                close_old_connections()

        def link():
            close_old_connections()
            try:
                return transition_entries(
                    User.objects.get(pk=manager.pk),
                    CompanyDirectoryEntry.objects.filter(pk=entry.pk),
                    "link",
                    "기업 정보 확인",
                    business.pk,
                )
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            holder = pool.submit(hold_user)
            try:
                self.assertTrue(locked.wait(5))
                pending = pool.submit(link)
                # 탈퇴가 먼저 회원 행을 잠가도 연결 작업이 광고주 행만 잠그면 완료할 수 있다.
                self.assertEqual(pending.result(timeout=3), 1)
                self.assertFalse(release.is_set())
            finally:
                release.set()
                holder.result(timeout=5)
