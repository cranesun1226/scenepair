import copy
import io
import json
import tempfile
import uuid
from datetime import timedelta
from pathlib import Path

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import RequestFactory, TestCase, override_settings
from django.utils import timezone
from PIL import Image

from accounts.operator_roles import OPERATIONS_MANAGER, OPERATIONS_VIEWER, sync_operator_roles
from compliance.test_factories import advertiser_derivation
from config.admin_test_utils import force_admin_login
from matching.advertisers import advertiser_data, visible_advertisers
from matching.directory_admin import CompanyDirectoryAdmin
from matching.directory_services import transition_entries
from matching.logo_candidates import transition_logo_candidates
from matching.models import (
    AdvertisingCandidate,
    CompanyAdvertisingEvidence,
    CompanyDirectoryEntry,
    CompanyLogoCandidate,
)

from .models import OfficialSourceCandidate, OfficialSourceReview, VideoSnapshot
from .official_sources import (
    campaign_label,
    hold_reasons,
    register_draft,
    review_candidate,
    save_candidate,
    validate_payload,
)


def example(brand="검증용 브랜드", operator="검증용 법인", website="https://brand.example.com"):
    today = timezone.localdate().isoformat()
    fields = {}
    for key, value in {
        "legal_name": operator,
        "website": website,
        "description": "식품을 제조·판매하는 브랜드입니다.",
        "products": "음료, 과자",
    }.items():
        fields[key] = {
            "value": value,
            "source_url": website,
            "checked_on": today,
            "basis": "격리 테스트용 공식 관계 확인",
        }
    return {
        "version": 1,
        "candidate_id": str(uuid.uuid4()),
        "brand": brand,
        "provenance": {
            "origin": "BRAND_OWNED",
            "api_seeded": False,
            "independently_discovered": True,
            "discovery_url": website + "/campaign",
            "checked_on": today,
            "access": "MANUAL_PUBLIC",
            "ownership_basis": "공식 운영 사이트 확인",
            "storage_basis": "테스트용 사실 요약",
        },
        "fields": fields,
        "campaign": {
            "kind": "CAMPAIGN",
            "intent": "HISTORICAL",
            "source_url": website + "/campaign",
            "checked_on": today,
            "published_on": "2026-01-01",
            "summary": "과거 공식 캠페인 발표",
            "relationship_basis": "브랜드 자체 캠페인 공지",
        },
        "logo": {
            "source_url": website + "/logo.png",
            "source_page_url": website + "/brand",
            "checked_on": today,
            "rights_status": "REVIEWED",
            "usage_conditions": "격리 테스트용 이미지 사용",
            "rights_basis": "테스트 이미지 제작자 승인",
            "quality_review": "비율·소형·밝고 어두운 배경 확인",
        },
    }


def image():
    out = io.BytesIO()
    Image.new("RGB", (160, 80), "white").save(out, "PNG")
    return SimpleUploadedFile("logo.png", out.getvalue(), content_type="image/png")


class OfficialSourceTests(TestCase):
    def setUp(self):
        self.actor = get_user_model().objects.create_superuser(
            "official-tester", password="isolated-only"
        )

    def ready(self, payload=None):
        candidate, _ = save_candidate(
            self.actor, payload or example(), expected_revision=0, upload=image()
        )
        return review_candidate(
            self.actor,
            candidate.pk,
            expected_revision=1,
            approve=True,
            reason="항목별 출처 및 로고 픽셀 확인",
        )

    def applied(self):
        candidate = self.ready()
        entry, _ = register_draft(self.actor, candidate.pk, expected_revision=candidate.revision)
        query = CompanyLogoCandidate.objects.filter(entry=entry)
        transition_logo_candidates(self.actor, query, "approve")
        transition_logo_candidates(self.actor, query, "apply")
        return candidate, entry

    def test_independent_draft_uses_no_video_snapshot_and_is_idempotent(self):
        candidate = self.ready()
        entry, created = register_draft(
            self.actor, candidate.pk, expected_revision=candidate.revision
        )
        self.assertTrue(created)
        self.assertEqual(entry.status, "DRAFT")
        self.assertIsNone(entry.linked_business_id)
        self.assertFalse(AdvertisingCandidate.objects.exists())
        self.assertFalse(VideoSnapshot.objects.exists())
        again, created = register_draft(
            self.actor, candidate.pk, expected_revision=candidate.revision
        )
        self.assertEqual(entry.pk, again.pk)
        self.assertFalse(created)
        self.assertEqual(CompanyAdvertisingEvidence.objects.count(), 1)
        self.assertEqual(CompanyLogoCandidate.objects.count(), 1)

    def test_missing_rights_or_image_remains_held(self):
        payload = example()
        payload["logo"]["rights_status"] = "UNKNOWN"
        payload["fields"]["legal_name"]["value"] = None
        candidate, _ = save_candidate(self.actor, payload, expected_revision=0)
        self.assertIn("legal_name.value", hold_reasons(payload))
        with self.assertRaises(ValidationError):
            review_candidate(
                self.actor, candidate.pk, expected_revision=1, approve=True, reason="승인 시도"
            )
        with self.assertRaises(ValidationError):
            register_draft(self.actor, candidate.pk, expected_revision=1)
        self.assertFalse(CompanyDirectoryEntry.objects.exists())

    def test_edit_invalidates_approval_preserves_snapshot_and_blocks_stale_save(self):
        candidate = self.ready()
        original = candidate.approved_review
        payload = copy.deepcopy(candidate.payload)
        payload["fields"]["website"]["value"] = "https://changed.example.com"
        changed, _ = save_candidate(self.actor, payload, expected_revision=candidate.revision)
        self.assertEqual(changed.status, "HELD")
        self.assertIsNone(changed.approved_review_id)
        original.refresh_from_db()
        self.assertNotEqual(
            original.payload["fields"]["website"]["value"], payload["fields"]["website"]["value"]
        )
        with self.assertRaises(ValidationError):
            save_candidate(self.actor, payload, expected_revision=1)
        with self.assertRaises(ValidationError):
            original.save()

    def test_same_operator_distinct_brands_allowed_same_brand_domain_change_conflicts(self):
        self.ready(example("브랜드 하나"))
        self.ready(example("브랜드 둘"))
        with self.assertRaises(ValidationError):
            save_candidate(
                self.actor,
                example("브랜드 하나", website="https://moved.example.com"),
                expected_revision=0,
            )
        self.assertEqual(OfficialSourceCandidate.objects.count(), 2)

    def test_official_publish_requires_separate_logo_review_apply(self):
        candidate = self.ready()
        entry, _ = register_draft(self.actor, candidate.pk, expected_revision=candidate.revision)
        query = CompanyDirectoryEntry.objects.filter(pk=entry.pk)
        with self.assertRaises(ValidationError):
            transition_entries(self.actor, query, "publish")
        logo = CompanyLogoCandidate.objects.filter(entry=entry)
        transition_logo_candidates(self.actor, logo, "approve")
        with self.assertRaises(ValidationError):
            transition_entries(self.actor, query, "publish")
        transition_logo_candidates(self.actor, logo, "apply")
        self.assertEqual(transition_entries(self.actor, query, "publish"), 1)
        self.assertEqual(transition_entries(self.actor, query, "publish"), 0)

    def test_entry_or_evidence_tamper_cannot_publish_and_mixed_source_is_preserved(self):
        candidate, entry = self.applied()
        advertiser_derivation(self)
        video = AdvertisingCandidate.objects.create(
            video_id="ABCDEFGHIJK", url="https://www.youtube.com/watch?v=ABCDEFGHIJK"
        )
        mixed = CompanyAdvertisingEvidence.objects.create(
            entry=entry, source="YOUTUBE", url=video.url, candidate=video
        )
        entry.description = "승인되지 않은 설명"
        entry.save()
        with self.assertRaises(ValidationError):
            transition_entries(
                self.actor, CompanyDirectoryEntry.objects.filter(pk=entry.pk), "publish"
            )
        mixed.refresh_from_db()
        self.assertEqual(mixed.candidate_id, video.pk)
        self.assertTrue(AdvertisingCandidate.objects.filter(pk=video.pk).exists())
        entry.description = candidate.payload["fields"]["description"]["value"]
        entry.save()
        entry.evidence.filter(source="OTHER").delete()
        with self.assertRaises(ValidationError):
            transition_entries(
                self.actor, CompanyDirectoryEntry.objects.filter(pk=entry.pk), "publish"
            )

    def test_api_origin_or_access_denial_never_imports(self):
        for changes in [
            {"api_seeded": True},
            {"access": "DENIED"},
            {"discovery_url": "https://www.youtube.com/watch?v=ABCDEFGHIJK"},
        ]:
            payload = example()
            payload["provenance"].update(changes)
            with self.assertRaises(ValidationError):
                validate_payload(payload)
        self.assertFalse(OfficialSourceCandidate.objects.exists())

    def test_labels_current_recruitment_expire_and_do_not_imply_paid_ppl(self):
        payload = example()
        self.assertEqual(campaign_label(payload), "브랜드 공식 캠페인 · 과거 사례")
        payload["campaign"].update(
            kind="CREATOR_RECRUITMENT",
            intent="CURRENT_RECRUITMENT",
            active_until=timezone.localdate().isoformat(),
        )
        self.assertIn("모집 기간 확인", campaign_label(payload))
        self.assertIn(
            "과거 사례", campaign_label(payload, today=timezone.localdate() + timedelta(days=1))
        )
        payload["campaign"]["kind"] = "SPONSORSHIP"
        self.assertIn("campaign.current_recruitment_unverified", hold_reasons(payload))

    def test_permissions_and_default_pilot_are_read_only(self):
        viewer = get_user_model().objects.create_user("viewer", is_staff=True)
        with self.assertRaises(PermissionDenied):
            save_candidate(viewer, example(), expected_revision=0)
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "pilot.jsonl"
            source.write_text(json.dumps(example()))
            out = io.StringIO()
            call_command("official_source_pilot", str(source), stdout=out)
            self.assertFalse(json.loads(out.getvalue())["written"])
        self.assertFalse(OfficialSourceCandidate.objects.exists())
        self.assertFalse(OfficialSourceReview.objects.exists())

    def test_nested_origin_blobs_and_bad_source_slots_rejected(self):
        payload = example()
        payload["fields"]["description"]["youtube_api_payload"] = {"origin": "YOUTUBE_API"}
        with self.assertRaises(ValidationError):
            validate_payload(payload)
        for section, key in [
            ("provenance", "discovery_url"),
            ("campaign", "source_url"),
            ("logo", "source_page_url"),
        ]:
            payload = example()
            payload[section][key] = "https://www.youtube.com/watch?v=ABCDEFGHIJK"
            with self.assertRaises(ValidationError):
                validate_payload(payload)
        payload = example()
        payload["notes"] = {"origin": "YOUTUBE_API"}
        with self.assertRaises(ValidationError):
            validate_payload(payload)

    def test_published_admin_edit_evidence_delete_and_logo_delete_demote(self):
        from matching.models import CompanyDirectoryLogo

        for mutation in ("admin", "evidence", "logo"):
            candidate = self.ready(example(brand=mutation))
            entry, _ = register_draft(
                self.actor, candidate.pk, expected_revision=candidate.revision
            )
            logos = CompanyLogoCandidate.objects.filter(entry=entry)
            transition_logo_candidates(self.actor, logos, "approve")
            transition_logo_candidates(self.actor, logos, "apply")
            transition_entries(
                self.actor, CompanyDirectoryEntry.objects.filter(pk=entry.pk), "publish"
            )
            if mutation == "admin":
                request = RequestFactory().post("/")
                request.user = self.actor
                entry.refresh_from_db()
                entry.description = "승인되지 않은 소개"
                form = type("Form", (), {"cleaned_data": {}})()
                CompanyDirectoryAdmin(CompanyDirectoryEntry, admin.site).save_model(
                    request, entry, form, True
                )
            elif mutation == "evidence":
                entry.evidence.all().delete()
            else:
                CompanyDirectoryLogo.objects.filter(entry=entry).delete()
            entry.refresh_from_db()
            self.assertEqual(entry.status, "DRAFT")
            self.assertFalse(visible_advertisers().filter(pk=entry.pk).exists())

    def test_direct_publication_is_also_guarded(self):
        candidate = self.ready()
        entry, _ = register_draft(self.actor, candidate.pk, expected_revision=candidate.revision)
        entry.status = "PUBLISHED"
        with self.assertRaises(ValidationError):
            entry.save()
        entry.refresh_from_db()
        self.assertEqual(entry.status, "DRAFT")

    def test_registered_refresh_demotes_and_preserves_review_history(self):
        candidate, entry = self.applied()
        transition_entries(self.actor, CompanyDirectoryEntry.objects.filter(pk=entry.pk), "publish")
        original = candidate.approved_review
        payload = copy.deepcopy(candidate.payload)
        payload["fields"]["description"]["value"] = "공식 출처에서 갱신한 소개"
        candidate, _ = save_candidate(
            self.actor, payload, expected_revision=candidate.revision, reason="소개 항목만 재확인"
        )
        entry.refresh_from_db()
        self.assertEqual(entry.status, "DRAFT")
        self.assertIsNone(candidate.approved_review)
        original.refresh_from_db()
        self.assertNotEqual(original.payload, candidate.payload)
        candidate = review_candidate(
            self.actor,
            candidate.pk,
            expected_revision=candidate.revision,
            approve=True,
            reason="갱신 항목 출처 확인",
        )
        updated, created = register_draft(
            self.actor, candidate.pk, expected_revision=candidate.revision
        )
        self.assertFalse(created)
        self.assertEqual(updated.pk, entry.pk)
        self.assertEqual(updated.description, payload["fields"]["description"]["value"])
        self.assertEqual(updated.status, "DRAFT")

    def test_summary_preserves_official_label_and_regular_roles(self):
        sync_operator_roles()
        manager = get_user_model().objects.create_user("official-manager", is_staff=True)
        manager.groups.add(Group.objects.get(name=OPERATIONS_MANAGER))
        viewer = get_user_model().objects.create_user("official-viewer", is_staff=True)
        viewer.groups.add(Group.objects.get(name=OPERATIONS_VIEWER))
        candidate, _ = save_candidate(manager, example(), expected_revision=0, upload=image())
        candidate = review_candidate(
            manager,
            candidate.pk,
            expected_revision=candidate.revision,
            approve=True,
            reason="출처 확인",
        )
        entry, _ = register_draft(manager, candidate.pk, expected_revision=candidate.revision)
        logos = CompanyLogoCandidate.objects.filter(entry=entry)
        transition_logo_candidates(manager, logos, "approve")
        transition_logo_candidates(manager, logos, "apply")
        transition_entries(manager, CompanyDirectoryEntry.objects.filter(pk=entry.pk), "publish")
        CompanyAdvertisingEvidence.objects.create(
            entry=entry,
            source="OTHER",
            url="https://unrelated.example.com",
            published_on=timezone.localdate(),
        )
        data = advertiser_data(visible_advertisers(summary=True).get(pk=entry.pk))
        self.assertEqual(data["evidence"][0]["source_label"], "브랜드 공식 캠페인 · 과거 사례")
        self.assertFalse(data["account_linked"])
        self.assertFalse(data["delivery_available"])
        force_admin_login(self.client, viewer)
        url = (
            f"/vhxnfjsqnwkehlwk!/advertiser_research/officialsourcecandidate/{candidate.pk}/change/"
        )
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.post(url, {}).status_code, 403)
        with self.assertRaises(PermissionDenied):
            review_candidate(
                viewer,
                candidate.pk,
                expected_revision=candidate.revision,
                approve=True,
                reason="조회자 승인",
            )

    def test_pilot_import_replay_does_not_write_another_revision(self):
        payload = example()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "pilot.jsonl"
            path.write_text(json.dumps(payload))
            for _ in range(2):
                call_command(
                    "official_source_pilot",
                    str(path),
                    import_held=True,
                    actor_id=self.actor.pk,
                    stdout=io.StringIO(),
                )
        self.assertEqual(
            OfficialSourceCandidate.objects.get(pk=payload["candidate_id"]).revision, 1
        )
        self.assertEqual(OfficialSourceReview.objects.count(), 1)

    def test_mixed_origin_is_held_after_source_deletion(self):
        candidate, entry = self.applied()
        advertiser_derivation(self)
        evidence = CompanyAdvertisingEvidence.objects.create(
            entry=entry, source="OTHER", url="https://www.youtube-nocookie.com./embed/ABCDEFGHIJK"
        )
        self.enterContext(override_settings(YOUTUBE_ADVERTISER_DERIVATION_APPROVED=False))
        with self.assertRaises(ValidationError):
            transition_entries(
                self.actor, CompanyDirectoryEntry.objects.filter(pk=entry.pk), "publish"
            )
        evidence.delete()
        with self.assertRaises(ValidationError):
            transition_entries(
                self.actor, CompanyDirectoryEntry.objects.filter(pk=entry.pk), "publish"
            )
        self.assertTrue(entry.operation_logs.filter(action="YouTube 광고 근거 출처 보존").exists())

    def test_changed_logo_usage_conditions_do_not_satisfy_official_review(self):
        candidate = self.ready()
        entry, _ = register_draft(self.actor, candidate.pk, expected_revision=candidate.revision)
        logos = CompanyLogoCandidate.objects.filter(entry=entry)
        logos.update(usage_conditions="승인 묶음과 다른 제한")
        transition_logo_candidates(self.actor, logos, "approve")
        transition_logo_candidates(self.actor, logos, "apply")
        with self.assertRaises(ValidationError):
            transition_entries(
                self.actor, CompanyDirectoryEntry.objects.filter(pk=entry.pk), "publish"
            )

    def test_integrated_evidence_save_cannot_shadow_purpose_guard(self):
        candidate, entry = self.applied()
        with override_settings(
            YOUTUBE_DERIVED_TERMS_ACCEPTED=False, YOUTUBE_ADVERTISER_DERIVATION_APPROVED=False
        ):
            with self.assertRaises(ValidationError):
                CompanyAdvertisingEvidence.objects.create(
                    entry=entry, source="YOUTUBE", url="https://www.youtube.com/watch?v=ABCDEFGHIJK"
                )
        self.assertEqual(entry.evidence.count(), 1)
        self.assertEqual(entry.evidence.get().source, "OTHER")

    def test_linked_mixed_official_refresh_review_register_are_atomic_when_approval_off(self):
        candidate, entry = self.applied()
        advertiser_derivation(self)
        evidence = CompanyAdvertisingEvidence.objects.create(
            entry=entry, source="YOUTUBE", url="https://youtu.be/ABCDEFGHIJK"
        )
        evidence.delete()  # Durable origin survives deletion.
        candidate = review_candidate(
            self.actor,
            candidate.pk,
            expected_revision=candidate.revision,
            approve=True,
            reason="합성 승인 ON 상태에서 연결 후보 재검수",
        )
        before = OfficialSourceReview.objects.count()
        evidence_count, logo_count = (
            entry.evidence.count(),
            CompanyLogoCandidate.objects.filter(entry=entry).count(),
        )
        changed = copy.deepcopy(candidate.payload)
        changed["fields"]["description"]["value"] = "승인 OFF 중 혼합 내용 갱신"
        with override_settings(YOUTUBE_ADVERTISER_DERIVATION_APPROVED=False):
            for operation in (
                lambda: save_candidate(self.actor, changed, expected_revision=candidate.revision),
                lambda: review_candidate(
                    self.actor,
                    candidate.pk,
                    expected_revision=candidate.revision,
                    approve=True,
                    reason="혼합 후보 승인 시도",
                ),
                lambda: register_draft(
                    self.actor, candidate.pk, expected_revision=candidate.revision
                ),
            ):
                with self.subTest(operation=operation), self.assertRaises(ValidationError):
                    operation()
        candidate.refresh_from_db()
        entry.refresh_from_db()
        self.assertEqual(candidate.status, "READY")
        self.assertEqual(entry.evidence.count(), evidence_count)
        self.assertEqual(CompanyLogoCandidate.objects.filter(entry=entry).count(), logo_count)
        self.assertEqual(candidate.payload["fields"]["description"]["value"], entry.description)
        self.assertEqual(OfficialSourceReview.objects.count(), before)
        self.assertEqual(entry.status, "DRAFT")
