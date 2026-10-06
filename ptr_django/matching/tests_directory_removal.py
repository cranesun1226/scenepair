import copy
import threading
import time
from importlib import import_module
from unittest.mock import patch

from django.conf import settings
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, close_old_connections, connection, transaction
from django.test import RequestFactory, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import AdminCredential
from automation.models import OfficialSourceCandidate, OfficialSourceReview
from automation.official_sources import fingerprint as source_fingerprint
from automation.official_sources import register_draft, save_candidate
from automation.test_text_profiles import profile
from config.admin_test_utils import force_admin_login

from .directory_removal import read_removal, removal_snapshot, remove_confirmed, sign_removal
from .models import (
    CompanyAdvertisingEvidence,
    CompanyDirectoryDeletion,
    CompanyDirectoryEntry,
    CompanyLogoCandidate,
    OperationLog,
)


class RemovalFixtures:
    def setUp(self):
        self.actor = get_user_model().objects.create_superuser(
            username="synthetic-removal-operator"
        )
        self.credential = AdminCredential.objects.create(
            user=self.actor, secret="synthetic", confirmed_at=timezone.now()
        )
        store = import_module(settings.SESSION_ENGINE).SessionStore()
        stamp = time.time()
        store["admin_auth"] = {
            "version": self.credential.version,
            "started": stamp,
            "seen": stamp,
            "reauth": stamp,
        }
        store.create()
        self.request = RequestFactory().post("/synthetic-removal/")
        self.request.user, self.request.session, self.request.admin_verified = (
            self.actor,
            store,
            True,
        )
        self.entry, self.candidate = self.bundle()

    def bundle(self, name="합성 사실 소개"):
        entry = CompanyDirectoryEntry.objects.create(
            name=name,
            website=f"https://synthetic-{CompanyDirectoryEntry.objects.count()}.example.com",
        )
        payload = profile(name, "합성 운영 법인", entry.website)
        candidate = OfficialSourceCandidate.objects.create(
            brand=name,
            company=entry,
            payload=payload,
            digest=source_fingerprint(payload, None),
            revision=1,
            status="REGISTERED",
        )
        review = OfficialSourceReview.objects.create(
            candidate=candidate,
            revision=1,
            action="APPROVE",
            payload=payload,
            digest=candidate.digest,
            reason="합성 검수",
            actor=self.actor,
        )
        candidate.approved_review = review
        candidate.save(update_fields=["approved_review"])
        CompanyAdvertisingEvidence.objects.create(
            entry=entry, source="OTHER", url=entry.website, title="합성 공식 정보"
        )
        for action in ("공식 자료 후보 검수", "기업 공개"):
            OperationLog.objects.create(
                directory_entry=entry, actor=self.actor, action=action, reason="합성 감사 원문"
            )
        return entry, candidate

    def token(self, ids=None):
        return sign_removal(self.request, removal_snapshot(ids or [self.entry.pk]))


class DirectoryRemovalTests(RemovalFixtures, TestCase):
    def test_delete_preserves_original_identity_evidence_reviews_and_audit(self):
        company_id = self.entry.pk
        audits = list(
            OperationLog.objects.filter(directory_entry=self.entry).values(
                "id", "action", "reason", "actor_id", "created_at"
            )
        )
        reviews = list(self.candidate.reviews.values())
        archive = remove_confirmed(self.request, self.token(), "승인된 합성 정리")[0]
        self.assertFalse(CompanyDirectoryEntry.objects.filter(pk=company_id).exists())
        self.assertEqual(str(archive.original_company_id), str(company_id))
        self.assertEqual(archive.snapshot["evidence"][0]["title"], "합성 공식 정보")
        self.assertEqual(
            list(
                OperationLog.objects.filter(pk__in=[row["id"] for row in audits]).values(
                    "id", "action", "reason", "actor_id", "created_at"
                )
            ),
            audits,
        )
        self.assertEqual(list(self.candidate.reviews.values()), reviews)
        self.candidate.refresh_from_db()
        self.assertEqual(self.candidate.status, "ARCHIVED")
        self.assertIsNone(self.candidate.company_id)
        self.assertEqual(self.candidate.deleted_company_id, archive.pk)
        self.assertEqual(archive.operation_logs.count(), 3)

    def test_exact_87_scope_preserves_261_existing_candidate_audit_records(self):
        ids = [self.entry.pk] + [self.bundle(f"합성 기업 {index}")[0].pk for index in range(86)]
        self.assertEqual(
            OfficialSourceCandidate.objects.count() + OperationLog.objects.count(), 261
        )
        self.assertEqual(
            len(remove_confirmed(self.request, self.token(ids), "합성 87개 정확 목록")), 87
        )
        self.assertEqual(OfficialSourceCandidate.objects.count(), 87)
        self.assertEqual(OfficialSourceReview.objects.count(), 87)
        self.assertEqual(
            OperationLog.objects.exclude(action="미가입 무로고 기업 삭제").count(), 174
        )
        self.assertEqual(CompanyDirectoryDeletion.objects.count(), 87)

    def test_replay_rejected_without_duplicate_audit(self):
        token = self.token()
        remove_confirmed(self.request, token, "합성 삭제")
        with self.assertRaises(ValidationError):
            remove_confirmed(self.request, token, "재전송")
        self.assertEqual(CompanyDirectoryDeletion.objects.count(), 1)
        self.assertEqual(OperationLog.objects.count(), 3)

    def test_changed_evidence_roster_and_revision_rejected_atomically(self):
        token = self.token()
        self.entry.evidence.update(title="변경된 근거")
        with self.assertRaises(ValidationError):
            remove_confirmed(self.request, token, "합성 삭제")
        self.assertTrue(CompanyDirectoryEntry.objects.filter(pk=self.entry.pk).exists())
        self.assertFalse(CompanyDirectoryDeletion.objects.exists())
        with self.assertRaises(ValidationError):
            removal_snapshot([self.entry.pk, self.entry.pk])

    def test_signup_logo_candidate_and_api_origin_rejected(self):
        self.entry.linked_at = timezone.now()
        self.entry.save()
        with self.assertRaises(ValidationError):
            removal_snapshot([self.entry.pk])
        self.entry.linked_at = None
        self.entry.save()
        logo = CompanyLogoCandidate.objects.create(
            entry=self.entry,
            content=b"synthetic-only",
            source_url="https://synthetic.example.com/logo.png",
            source_page_url="https://synthetic.example.com",
        )
        with self.assertRaises(ValidationError):
            removal_snapshot([self.entry.pk])
        logo.delete()
        OperationLog.objects.create(
            directory_entry=self.entry, action="YouTube 광고 근거 출처 보존"
        )
        with self.assertRaises(ValidationError):
            removal_snapshot([self.entry.pk])

    def test_signature_actor_session_version_and_old_mfa_session(self):
        token = self.token()
        with self.assertRaises(PermissionDenied):
            read_removal(self.request, token + "invalid")
        self.request.session["admin_auth"]["version"] += 1
        with self.assertRaises(PermissionDenied):
            read_removal(self.request, token)
        self.request.session["admin_auth"]["version"] -= 1
        self.request.session["admin_auth"]["reauth"] -= 301
        remove_confirmed(self.request, token, "합성 삭제")
        self.assertFalse(CompanyDirectoryEntry.objects.exists())

    def test_target_confirmation_signature_still_expires_after_five_minutes(self):
        token = self.token()
        with patch("django.core.signing.time.time", return_value=time.time() + 301):
            with self.assertRaises(PermissionDenied):
                remove_confirmed(self.request, token, "합성 삭제")
        self.assertTrue(CompanyDirectoryEntry.objects.exists())
        self.assertFalse(CompanyDirectoryDeletion.objects.exists())

    def test_late_session_expiry_rolls_back_all_deletion_and_handoff(self):
        token = self.token()
        from accounts.admin_security import require_admin_session

        calls = 0

        def expire_at_final_guard(request, credential=None):
            nonlocal calls
            calls += 1
            if calls == 6:
                request.session["admin_auth"]["seen"] -= settings.ADMIN_IDLE_SECONDS + 1
            require_admin_session(request, credential)

        with patch(
            "matching.directory_removal.require_application_session",
            side_effect=expire_at_final_guard,
        ):
            with self.assertRaises(PermissionDenied):
                remove_confirmed(self.request, token, "합성 삭제")
        self.candidate.refresh_from_db()
        self.assertEqual(self.candidate.company_id, self.entry.pk)
        self.assertEqual(OperationLog.objects.filter(directory_entry=self.entry).count(), 2)
        self.assertEqual(self.entry.evidence.count(), 1)
        self.assertFalse(CompanyDirectoryDeletion.objects.exists())

    def test_database_preserves_archive_candidate_and_audit_even_old_code_updates(self):
        archive = remove_confirmed(self.request, self.token(), "합성 삭제")[0]
        operations = [
            lambda: CompanyDirectoryDeletion.objects.filter(pk=archive.pk).update(reason="변조"),
            lambda: CompanyDirectoryDeletion.objects.filter(pk=archive.pk).delete(),
            lambda: OfficialSourceCandidate.objects.filter(pk=self.candidate.pk).update(
                status="READY"
            ),
            lambda: OfficialSourceCandidate.objects.filter(pk=self.candidate.pk).update(
                deleted_company=None
            ),
            lambda: archive.operation_logs.update(deleted_directory=None),
            lambda: archive.operation_logs.all().delete(),
            lambda: CompanyDirectoryEntry.objects.create(
                id=archive.original_company_id,
                name="삭제 UUID 재사용",
                website="https://synthetic-reuse.example.com",
            ),
        ]
        for operation in operations:
            with (
                self.subTest(operation=operation),
                self.assertRaises(IntegrityError),
                transaction.atomic(),
            ):
                operation()
        with self.assertRaises(ValidationError):
            register_draft(self.actor, self.candidate.pk, expected_revision=1)
        with self.assertRaises(ValidationError):
            save_candidate(self.actor, copy.deepcopy(self.candidate.payload), expected_revision=1)

    def test_admin_exact_preview_and_confirmation_only(self):
        force_admin_login(self.client, self.actor)
        session = import_module(settings.SESSION_ENGINE).SessionStore(
            self.client.cookies[settings.ADMIN_SESSION_COOKIE_NAME].value
        )
        session["admin_auth"]["started"] = time.time() - 301
        session["admin_auth"]["reauth"] = 0
        session.save()
        listing = reverse("admin:matching_companydirectoryentry_changelist")
        response = self.client.post(
            listing,
            {
                "action": "remove_logo_free_profiles",
                "_selected_action": str(self.entry.pk),
                "select_across": "0",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, str(self.entry.pk))
        self.assertContains(response, "앱 내 되돌리기 기능은 없습니다")
        token = response.context["token"]
        endpoint = reverse("admin:matching_companydirectoryentry_remove_confirm")
        self.assertEqual(self.client.get(endpoint).status_code, 405)
        body = {
            "removal_token": token,
            "_selected_action": str(self.entry.pk),
            "reason": "합성 제품 확인",
            "preserve_history": "yes",
            "confirmation": "영구 삭제",
        }
        self.assertEqual(self.client.post(endpoint, {**body, "confirmation": ""}).status_code, 403)
        self.assertEqual(
            self.client.post(
                endpoint, {**body, "_selected_action": "00000000-0000-0000-0000-000000000000"}
            ).status_code,
            403,
        )
        self.assertEqual(self.client.post(endpoint, body).status_code, 302)
        self.assertFalse(CompanyDirectoryEntry.objects.exists())
        self.assertFalse(
            admin.site._registry[CompanyDirectoryEntry].has_delete_permission(self.request)
        )

    def test_deferred_constraint_rejects_archive_without_completed_deletion(self):
        row = removal_snapshot([self.entry.pk])[0]
        with self.assertRaises(IntegrityError), transaction.atomic():
            CompanyDirectoryDeletion.objects.create(
                original_company_id=self.entry.pk,
                name=self.entry.name,
                snapshot=row,
                digest="a" * 64,
                actor=self.actor,
                reason="미완료 이전",
            )
            with connection.cursor() as cursor:
                cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        self.assertTrue(CompanyDirectoryEntry.objects.filter(pk=self.entry.pk).exists())
        self.assertFalse(CompanyDirectoryDeletion.objects.exists())


class DirectoryRemovalRaceTests(RemovalFixtures, TransactionTestCase):
    def race(self, mutation):
        token = self.token()
        errors = []
        started = threading.Event()

        def remove():
            close_old_connections()
            started.set()
            try:
                remove_confirmed(self.request, token, "합성 잠금 경합")
            except Exception as exc:
                errors.append(exc)
            finally:
                close_old_connections()

        with transaction.atomic():
            entry = CompanyDirectoryEntry.objects.select_for_update().get(pk=self.entry.pk)
            worker = threading.Thread(target=remove)
            worker.start()
            self.assertTrue(started.wait(2))
            blocked = False
            for _ in range(100):
                with connection.cursor() as cursor:
                    cursor.execute("SELECT pg_stat_clear_snapshot()")
                    cursor.execute(
                        "SELECT EXISTS(SELECT 1 FROM pg_stat_activity WHERE datname=current_database() AND wait_event_type='Lock' AND query LIKE '%matching_companydirectoryentry%')"
                    )
                    blocked = cursor.fetchone()[0]
                if blocked:
                    break
                time.sleep(0.02)
            self.assertTrue(blocked, f"삭제가 실제 기업 행 잠금에서 대기해야 합니다: {errors}")
            mutation(entry)
        worker.join(5)
        self.assertFalse(worker.is_alive())
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], ValidationError)
        self.assertTrue(CompanyDirectoryEntry.objects.filter(pk=self.entry.pk).exists())
        self.assertFalse(CompanyDirectoryDeletion.objects.exists())

    def test_new_logo_relation_after_preview_blocks_waiting_delete(self):
        self.race(
            lambda entry: CompanyLogoCandidate.objects.create(
                entry=entry,
                content=b"synthetic",
                source_url="https://synthetic.example.com/logo.png",
                source_page_url="https://synthetic.example.com",
            )
        )

    def test_signup_history_after_preview_blocks_waiting_delete(self):
        def mutation(entry):
            entry.linked_at = timezone.now()
            entry.save(update_fields=["linked_at"])

        self.race(mutation)

    def test_new_audit_after_preview_blocks_waiting_delete(self):
        self.race(
            lambda entry: OperationLog.objects.create(
                directory_entry=entry, actor=self.actor, action="합성 새 관계 감사"
            )
        )
