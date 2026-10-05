import copy
import io
import json
import tempfile
from datetime import timedelta
from pathlib import Path

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.utils import timezone

from compliance.test_factories import advertiser_derivation
from matching.advertisers import advertiser_data
from matching.directory_services import transition_entries
from matching.models import (
    CompanyAdvertisingEvidence,
    CompanyDirectoryEntry,
    CompanyDirectoryLogo,
    CompanyLogoCandidate,
    OperationLog,
)

from .models import OfficialSourceCandidate, OfficialSourceReview
from .official_sources import (
    hold_reasons,
    register_draft,
    review_candidate,
    save_candidate,
    validate_payload,
)
from .test_official_sources import example, image


def profile(brand="사실 검증 브랜드", operator="검증 법인", website="https://facts.example.com"):
    payload = example(brand, operator, website)
    payload["publication_mode"] = "TEXT_ONLY"
    payload["campaign"].update(
        kind="BUSINESS_PROFILE",
        intent="FACTUAL_PROFILE",
        source_url=website,
        published_on=None,
        active_until=None,
        summary="공식 사이트의 기업 및 제품 정보",
        relationship_basis="격리 합성 공식 기업 정보 대조",
    )
    payload["logo"] = {key: None for key in payload["logo"]}
    payload["logo"]["rights_status"] = "UNKNOWN"
    return payload


@override_settings(
    ADVERTISER_RESEARCH_ENABLED=False,
    YOUTUBE_DERIVED_TERMS_ACCEPTED=False,
    YOUTUBE_ADVERTISER_DERIVATION_APPROVED=False,
    YOUTUBE_PAID_SHARING_APPROVED=False,
)
class TextProfileTests(TestCase):
    def setUp(self):
        self.actor = get_user_model().objects.create_superuser(
            "text-reviewer", password="isolated-test-only"
        )

    def publish(self, payload=None):
        candidate, _ = save_candidate(self.actor, payload or profile(), expected_revision=0)
        candidate = review_candidate(
            self.actor,
            candidate.pk,
            expected_revision=candidate.revision,
            approve=True,
            reason="합성 기업 사실 검수; 이미지 및 참여 주장 없음",
        )
        entry, _ = register_draft(self.actor, candidate.pk, expected_revision=candidate.revision)
        self.assertEqual(entry.status, "DRAFT")
        with self.assertRaises(ValidationError):
            transition_entries(
                self.actor, CompanyDirectoryEntry.objects.filter(pk=entry.pk), "publish"
            )
        return candidate, entry

    def batch(self, rows, **options):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "profiles.jsonl"
            path.write_text("\n".join(json.dumps(row) for row in rows))
            output = io.StringIO()
            call_command("official_source_pilot", str(path), stdout=output, **options)
            return json.loads(output.getvalue())

    def test_strict_profile_mode_does_not_invent_campaign_dates_or_rights(self):
        for change in [
            {"publication_mode": "OTHER"},
            {"campaign": {"intent": "CURRENT_RECRUITMENT"}},
            {"campaign": {"published_on": "2026-01-01"}},
            {"campaign": {"active_until": "2026-12-01"}},
            {"logo": {"rights_status": "REVIEWED"}},
            {"logo": {"rights_basis": "허락을 추정"}},
        ]:
            payload = profile()
            for key, value in change.items():
                if isinstance(value, dict):
                    payload[key].update(value)
                else:
                    payload[key] = value
            with self.subTest(change=change), self.assertRaises(ValidationError):
                validate_payload(payload)
        payload = profile()
        payload["campaign"]["kind"] = "CAMPAIGN"
        with self.assertRaises(ValidationError):
            validate_payload(payload)
        for key in ["published_on", "active_until"]:
            payload = profile()
            del payload["campaign"][key]
            with self.assertRaises(ValidationError):
                validate_payload(payload)

    def test_legacy_logo_and_text_campaign_dates_still_required(self):
        self.assertIn("logo.file_and_pixels_unverified", hold_reasons(example()))
        payload = example()
        payload.update(publication_mode="TEXT_ONLY")
        payload["logo"] = profile()["logo"]
        payload["campaign"]["published_on"] = None
        self.assertIn("campaign.published_on", hold_reasons(payload))

    def test_operator_fact_storage_and_freshness_are_not_optional(self):
        for field in ["legal_name", "website", "description", "products"]:
            payload = profile()
            payload["fields"][field]["value"] = None
            self.assertIn(f"{field}.value", hold_reasons(payload))
        payload = profile()
        payload["provenance"]["storage_basis"] = None
        self.assertIn("provenance.storage_basis", hold_reasons(payload))
        payload["campaign"]["checked_on"] = (timezone.localdate() - timedelta(days=31)).isoformat()
        self.assertIn("campaign.stale_check", hold_reasons(payload))

    def test_no_image_research_draft_keeps_factual_label_and_cannot_register_public(self):
        candidate, entry = self.publish()
        self.assertFalse(CompanyDirectoryLogo.objects.exists())
        self.assertFalse(CompanyLogoCandidate.objects.exists())
        self.assertIsNone(candidate.logo)
        evidence = entry.evidence.get()
        self.assertIsNone(evidence.published_on)
        self.assertIsNone(evidence.candidate_id)
        self.assertEqual(evidence.source, "OTHER")
        data = advertiser_data(entry)
        self.assertIsNone(data["logo_url"])
        self.assertFalse(data["account_linked"])
        self.assertFalse(data["delivery_available"])
        self.assertEqual(data["evidence"][0]["source_label"], "공식 기업 정보 · 협업 의사 미확인")
        self.assertIsNone(data["evidence"][0]["published_on"])

    def test_upload_or_retained_candidate_image_cannot_enter_text_mode(self):
        with self.assertRaises(ValidationError):
            save_candidate(self.actor, profile(), expected_revision=0, upload=image())
        self.assertFalse(OfficialSourceCandidate.objects.exists())
        candidate, _ = save_candidate(self.actor, example(), expected_revision=0, upload=image())
        changed = profile()
        changed["candidate_id"] = str(candidate.pk)
        with self.assertRaises(ValidationError):
            save_candidate(self.actor, changed, expected_revision=candidate.revision)
        candidate.refresh_from_db()
        self.assertEqual(candidate.revision, 1)
        self.assertTrue(candidate.logo)

    def test_evidence_title_or_live_image_mutation_demotes_and_cannot_republish(self):
        for mutation in ["title", "image"]:
            candidate, entry = self.publish(
                profile(brand=mutation, website=f"https://{mutation}.example.com")
            )
            if mutation == "title":
                evidence = entry.evidence.get()
                evidence.title = "광고 제휴에 참여했다는 허위 주장"
                evidence.save()
            else:
                from matching.test_factories import synthetic_logo_content

                CompanyDirectoryLogo.objects.create(entry=entry, content=synthetic_logo_content())
            entry.refresh_from_db()
            self.assertEqual(entry.status, "DRAFT")
            with self.assertRaises(ValidationError):
                transition_entries(
                    self.actor, CompanyDirectoryEntry.objects.filter(pk=entry.pk), "publish"
                )

    def test_batch_holds_logo_required_and_missing_facts_and_replays_without_writes(self):
        good = profile()
        missing = profile("추가 확인 브랜드", "별도 법인", "https://missing.example.com")
        missing["fields"]["legal_name"]["value"] = None
        options = {
            "publish_reviewed_text": True,
            "actor_id": self.actor.pk,
            "review_reason": "실제 합성 원문 대조; 이미지 미사용",
        }
        result = self.batch([good, missing], **options)
        self.assertEqual([row["decision"] for row in result["rows"]], ["HELD", "HELD"])
        self.assertEqual(CompanyDirectoryEntry.objects.filter(status="PUBLISHED").count(), 0)
        before = (
            OfficialSourceReview.objects.count(),
            OperationLog.objects.count(),
            CompanyDirectoryEntry.objects.count(),
        )
        again = self.batch([good, missing], **options)
        self.assertEqual([row["decision"] for row in again["rows"]], ["HELD", "HELD"])
        self.assertEqual(
            before,
            (
                OfficialSourceReview.objects.count(),
                OperationLog.objects.count(),
                CompanyDirectoryEntry.objects.count(),
            ),
        )

    def test_changed_uuid_or_invalid_late_row_rolls_back_whole_batch(self):
        existing = profile()
        self.batch([existing], import_held=True, actor_id=self.actor.pk)
        changed = copy.deepcopy(existing)
        changed["fields"]["description"]["value"] = "검수하지 않은 교체"
        new = profile("새 브랜드", "새 법인", "https://new.example.com")
        with self.assertRaises(CommandError):
            self.batch(
                [new, changed],
                publish_reviewed_text=True,
                actor_id=self.actor.pk,
                review_reason="합성 검수",
            )
        self.assertEqual(OfficialSourceCandidate.objects.count(), 1)
        self.assertFalse(CompanyDirectoryEntry.objects.exists())
        invalid = profile()
        invalid["provenance"]["api_seeded"] = True
        with self.assertRaises(CommandError):
            self.batch(
                [new, invalid],
                publish_reviewed_text=True,
                actor_id=self.actor.pk,
                review_reason="합성 검수",
            )
        self.assertEqual(OfficialSourceCandidate.objects.count(), 1)

    def test_publish_flag_requires_authorized_actor_reason_and_text_only(self):
        viewer = get_user_model().objects.create_user("text-viewer", is_staff=True)
        with self.assertRaises(PermissionDenied):
            self.batch(
                [profile()], publish_reviewed_text=True, actor_id=viewer.pk, review_reason="조회자"
            )
        for options in [
            {"actor_id": self.actor.pk},
            {"actor_id": self.actor.pk, "review_reason": ""},
        ]:
            with self.assertRaises(CommandError):
                self.batch([profile()], publish_reviewed_text=True, **options)
        with self.assertRaises(CommandError):
            self.batch(
                [example()],
                publish_reviewed_text=True,
                actor_id=self.actor.pk,
                review_reason="검수",
            )
        self.assertFalse(OfficialSourceCandidate.objects.exists())

    def test_replay_cannot_report_success_after_checks_expire(self):
        payload = profile()
        self.batch(
            [payload], publish_reviewed_text=True, actor_id=self.actor.pk, review_reason="합성 대조"
        )
        from unittest.mock import patch

        with patch(
            "automation.official_sources.timezone.localdate",
            return_value=timezone.localdate() + timedelta(days=31),
        ):
            result = self.batch(
                [payload],
                publish_reviewed_text=True,
                actor_id=self.actor.pk,
                review_reason="오래된 원문은 재확인",
            )
        self.assertEqual(result["rows"][0]["decision"], "HELD")
        self.assertFalse(CompanyDirectoryEntry.objects.exists())

    def test_duplicate_identity_is_audited_while_distinct_logo_missing_candidate_is_held(self):
        first = profile()
        duplicate = profile()
        distinct = profile("별도 공개 브랜드", "별도 운영 법인", "https://distinct.example.com")
        options = {
            "publish_reviewed_text": True,
            "actor_id": self.actor.pk,
            "review_reason": "합성 사실과 중복 대조",
        }
        result = self.batch([first, duplicate, distinct], **options)
        self.assertEqual([row["decision"] for row in result["rows"]], ["HELD", "HELD", "HELD"])
        self.assertEqual(OfficialSourceCandidate.objects.count(), 1)
        self.assertEqual(OperationLog.objects.filter(action="공식 자료 중복 접수 보류").count(), 2)
        before = OperationLog.objects.count()
        self.batch([first, duplicate, distinct], **options)
        self.assertEqual(before, OperationLog.objects.count())
        other_uuid = copy.deepcopy(distinct)
        other_uuid["candidate_id"] = first["candidate_id"]
        result = self.batch([other_uuid], **options)
        self.assertEqual(result["rows"][0]["decision"], "HELD")
        self.assertFalse(result["rows"][0]["saved"])
        self.assertEqual(OfficialSourceCandidate.objects.count(), 1)

    def test_missing_logo_never_reaches_publication_or_approval(self):
        from unittest.mock import patch

        good = profile()
        late = profile("후속 브랜드", "다른 법인", "https://late.example.com")
        with patch(
            "automation.management.commands.official_source_pilot.validate_publication"
        ) as publish:
            result = self.batch(
                [good, late],
                publish_reviewed_text=True,
                actor_id=self.actor.pk,
                review_reason="합성 사실 검수",
            )
        publish.assert_not_called()
        self.assertEqual([row["decision"] for row in result["rows"]], ["HELD", "HELD"])
        self.assertFalse(CompanyDirectoryEntry.objects.exists())
        self.assertEqual(OfficialSourceCandidate.objects.count(), 2)
        self.assertTrue(
            all("registration.logo_required" in row["research_only"] for row in result["rows"])
        )
        self.assertTrue(
            all(
                "registration.logo_required" in review.holds
                for review in OfficialSourceReview.objects.filter(action="HOLD")
            )
        )

    def test_text_profile_does_not_need_logo_permission_but_keeps_manager_permissions(self):
        actor = get_user_model().objects.create_user("limited-text-manager", is_staff=True)
        required = [
            "change_companydirectoryentry",
            "add_companydirectoryentry",
            "add_companyadvertisingevidence",
            "change_officialsourcecandidate",
            "add_officialsourcecandidate",
        ]
        actor.user_permissions.set(Permission.objects.filter(codename__in=required))
        self.assertFalse(actor.has_perm("matching.add_companylogocandidate"))
        self.actor = actor
        self.publish()
        self.assertFalse(CompanyLogoCandidate.objects.exists())

    def test_mixed_origin_cannot_use_text_profile_to_bypass_revoked_purpose(self):
        payload = profile()
        candidate, entry = self.publish(payload)
        advertiser_derivation(self)
        evidence = CompanyAdvertisingEvidence.objects.create(
            entry=entry, source="YOUTUBE", url="https://youtu.be/ABCDEFGHIJK"
        )
        evidence.delete()
        with (
            override_settings(YOUTUBE_ADVERTISER_DERIVATION_APPROVED=False),
            self.assertRaises(CommandError),
        ):
            self.batch(
                [payload],
                publish_reviewed_text=True,
                actor_id=self.actor.pk,
                review_reason="목적 OFF 재공개 차단",
            )

    def test_corrupted_review_or_empty_retained_logo_cannot_republish(self):
        candidate, entry = self.publish()
        # Simulate storage corruption, never an exposed operational mutation path.
        OfficialSourceReview.objects.filter(pk=candidate.approved_review_id).update(logo=b"")
        entry.status = "DRAFT"
        entry.save()
        with self.assertRaises(ValidationError):
            transition_entries(
                self.actor, CompanyDirectoryEntry.objects.filter(pk=entry.pk), "publish"
            )
        self.assertIn("logo.text_only_has_image", hold_reasons(profile(), logo=b""))
