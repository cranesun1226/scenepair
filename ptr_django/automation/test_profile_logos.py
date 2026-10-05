"""Synthetic local fixtures only; no real asset, permission, or production intake."""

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
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.utils import timezone

from matching.advertisers import advertiser_data, visible_advertisers
from matching.directory_services import transition_entries
from matching.logo_candidates import transition_logo_candidates
from matching.models import CompanyDirectoryEntry, CompanyDirectoryLogo, CompanyLogoCandidate

from .models import OfficialSourceCandidate, OfficialSourceReview
from .official_sources import (
    hold_reasons,
    register_draft,
    review_candidate,
    save_candidate,
    validate_payload,
)
from .test_official_sources import example, image
from .test_text_profiles import profile


def profile_logo(use_review="CONTEXTUAL_ASSESSMENT"):
    payload = profile()
    payload["publication_mode"] = "WITH_LOGO"
    payload["logo"] = example()["logo"]
    payload["logo"].update(
        source_basis="격리 합성 공식 페이지에 동일 브랜드 원본 이미지가 연결됨",
        use_context="FACTUAL_DIRECTORY_IDENTIFICATION",
        use_review=use_review,
        rights_basis="격리 합성 검토: 사실 목록 식별 목적과 비참여 표시 범위; 실제 법률 판단이나 허락 아님",
    )
    return payload


@override_settings(
    ADVERTISER_RESEARCH_ENABLED=False,
    YOUTUBE_DERIVED_TERMS_ACCEPTED=False,
    YOUTUBE_ADVERTISER_DERIVATION_APPROVED=False,
    YOUTUBE_PAID_SHARING_APPROVED=False,
)
class ProfileLogoTests(TestCase):
    def setUp(self):
        self.actor = get_user_model().objects.create_superuser(
            "profile-logo-reviewer", password="isolated-test-only"
        )

    def ready(self, payload=None):
        candidate, _ = save_candidate(
            self.actor, payload or profile_logo(), expected_revision=0, upload=image()
        )
        return review_candidate(
            self.actor,
            candidate.pk,
            expected_revision=candidate.revision,
            approve=True,
            reason="격리 합성 원본·사용 범위·픽셀 검토; 실제 권리 허락 아님",
        )

    def apply(self, entry):
        query = CompanyLogoCandidate.objects.filter(
            pk__in=list(
                CompanyLogoCandidate.objects.filter(entry=entry, status="PENDING").values_list(
                    "pk", flat=True
                )
            )
        )
        transition_logo_candidates(self.actor, query, "approve")
        transition_logo_candidates(self.actor, query, "apply")

    def test_source_and_usage_context_review_are_required_even_with_url_and_image(self):
        for key in (
            "source_basis",
            "use_context",
            "use_review",
            "rights_basis",
            "quality_review",
            "usage_conditions",
        ):
            payload = profile_logo()
            payload["brand"] += key
            payload["logo"][key] = None
            with self.subTest(key=key):
                self.assertIn(f"logo.{key}", hold_reasons(payload, logo=b"synthetic"))
                candidate, _ = save_candidate(
                    self.actor, payload, expected_revision=0, upload=image()
                )
                with self.assertRaises(ValidationError):
                    review_candidate(
                        self.actor,
                        candidate.pk,
                        expected_revision=candidate.revision,
                        approve=True,
                        reason="URL만으로 승인 불가",
                    )
                self.assertIsNone(candidate.approved_review_id)
        self.assertFalse(CompanyDirectoryEntry.objects.exists())

    def test_unknown_rights_stale_image_check_and_missing_pixels_still_hold(self):
        payload = profile_logo()
        payload["logo"]["rights_status"] = "UNKNOWN"
        self.assertIn("logo.rights_unreviewed", hold_reasons(payload, logo=b"synthetic"))
        payload["logo"]["checked_on"] = (timezone.localdate() - timedelta(days=31)).isoformat()
        self.assertIn("logo.stale_check", hold_reasons(payload, logo=b"synthetic"))
        self.assertIn("logo.file_and_pixels_unverified", hold_reasons(profile_logo()))

    def test_only_identification_context_and_explicit_review_kind_are_allowed(self):
        for change in [
            {"logo": {"use_context": "PAID_CAMPAIGN"}},
            {"logo": {"use_review": "OFFICIAL_URL_MEANS_PERMISSION"}},
            {"campaign": {"intent": "CURRENT_RECRUITMENT"}},
            {"campaign": {"published_on": "2026-01-01"}},
            {"campaign": {"active_until": "2026-01-01"}},
        ]:
            payload = profile_logo()
            for section, values in change.items():
                payload[section].update(values)
            with self.subTest(change=change), self.assertRaises(ValidationError):
                validate_payload(payload)

    def test_factual_logo_needs_separate_approval_application_and_publication(self):
        for review_kind in ("CONTEXTUAL_ASSESSMENT", "PERMISSION_EVIDENCE"):
            payload = profile_logo(review_kind)
            payload["brand"] += review_kind
            candidate = self.ready(payload)
            entry, _ = register_draft(
                self.actor, candidate.pk, expected_revision=candidate.revision
            )
            entries = CompanyDirectoryEntry.objects.filter(pk=entry.pk)
            self.assertFalse(CompanyDirectoryLogo.objects.filter(entry=entry).exists())
            logos = CompanyLogoCandidate.objects.filter(entry=entry)
            with self.assertRaises(ValidationError):
                transition_entries(self.actor, entries, "publish")
            transition_logo_candidates(self.actor, logos, "approve")
            with self.assertRaises(ValidationError):
                transition_entries(self.actor, entries, "publish")
            transition_logo_candidates(self.actor, logos, "apply")
            transition_entries(self.actor, entries, "publish")
            data = advertiser_data(visible_advertisers(summary=True).get(pk=entry.pk))
            self.assertTrue(data["logo_url"])
            self.assertFalse(data["account_linked"])
            self.assertFalse(data["delivery_available"])
            self.assertIsNone(data["evidence"][0]["published_on"])
            self.assertEqual(
                data["evidence"][0]["source_label"], "공식 기업 정보 · 협업 의사 미확인"
            )
            self.assertEqual(candidate.approved_review.payload["logo"]["use_review"], review_kind)

    def test_existing_text_research_upgrade_preserves_identity_snapshot_and_requires_logo_reapproval(
        self,
    ):
        payload = profile()
        candidate, _ = save_candidate(self.actor, payload, expected_revision=0)
        candidate = review_candidate(
            self.actor,
            candidate.pk,
            expected_revision=candidate.revision,
            approve=True,
            reason="합성 사실 검수",
        )
        old_review = candidate.approved_review
        entry, _ = register_draft(self.actor, candidate.pk, expected_revision=candidate.revision)
        with self.assertRaises(ValidationError):
            transition_entries(
                self.actor, CompanyDirectoryEntry.objects.filter(pk=entry.pk), "publish"
            )
        updated = copy.deepcopy(payload)
        updated.update(publication_mode="WITH_LOGO", logo=profile_logo()["logo"])
        with self.assertRaises(ValidationError):
            save_candidate(self.actor, updated, expected_revision=0, upload=image())
        candidate, _ = save_candidate(
            self.actor, updated, expected_revision=candidate.revision, upload=image()
        )
        entry.refresh_from_db()
        self.assertEqual(entry.status, "DRAFT")
        self.assertIsNone(candidate.approved_review_id)
        self.assertEqual(OfficialSourceReview.objects.get(pk=old_review.pk).payload, payload)
        with self.assertRaises(ValidationError):
            transition_entries(
                self.actor, CompanyDirectoryEntry.objects.filter(pk=entry.pk), "publish"
            )
        candidate = review_candidate(
            self.actor,
            candidate.pk,
            expected_revision=candidate.revision,
            approve=True,
            reason="합성 로고 사용·원본 검수",
        )
        same, created = register_draft(
            self.actor, candidate.pk, expected_revision=candidate.revision
        )
        self.assertFalse(created)
        self.assertEqual(same.pk, entry.pk)
        self.assertEqual(CompanyDirectoryEntry.objects.count(), 1)
        self.apply(entry)
        transition_entries(self.actor, CompanyDirectoryEntry.objects.filter(pk=entry.pk), "publish")
        again, created = register_draft(
            self.actor, candidate.pk, expected_revision=candidate.revision
        )
        self.assertFalse(created)
        self.assertEqual(again.pk, entry.pk)
        self.assertEqual(CompanyLogoCandidate.objects.count(), 1)

    def test_changed_use_review_invalidates_immutable_approval(self):
        candidate = self.ready()
        entry, _ = register_draft(self.actor, candidate.pk, expected_revision=candidate.revision)
        self.apply(entry)
        transition_entries(self.actor, CompanyDirectoryEntry.objects.filter(pk=entry.pk), "publish")
        old_review = candidate.approved_review
        changed = copy.deepcopy(candidate.payload)
        changed["logo"]["use_review"] = "PERMISSION_EVIDENCE"
        candidate, _ = save_candidate(self.actor, changed, expected_revision=candidate.revision)
        entry.refresh_from_db()
        self.assertEqual(entry.status, "DRAFT")
        self.assertIsNone(candidate.approved_review_id)
        self.assertEqual(
            OfficialSourceReview.objects.get(pk=old_review.pk).payload["logo"]["use_review"],
            "CONTEXTUAL_ASSESSMENT",
        )
        with self.assertRaises(ValidationError):
            transition_entries(
                self.actor, CompanyDirectoryEntry.objects.filter(pk=entry.pk), "publish"
            )

    def test_reapproved_usage_cannot_reuse_prior_applied_logo_review(self):
        for field, value in (
            ("use_review", "PERMISSION_EVIDENCE"),
            ("source_basis", "공식 원본과 브랜드 관계를 새로 확인한 합성 근거"),
            (None, None),
        ):
            payload = profile_logo()
            payload["brand"] += field or "same-value-rereview"
            candidate = self.ready(payload)
            entry, _ = register_draft(
                self.actor, candidate.pk, expected_revision=candidate.revision
            )
            self.apply(entry)
            entries = CompanyDirectoryEntry.objects.filter(pk=entry.pk)
            transition_entries(self.actor, entries, "publish")
            old_logo = CompanyDirectoryLogo.objects.get(entry=entry)
            old_version = old_logo.version
            old_review = candidate.approved_review
            changed = copy.deepcopy(candidate.payload)
            if field is not None:
                changed["logo"][field] = value
            candidate, _ = save_candidate(self.actor, changed, expected_revision=candidate.revision)
            candidate = review_candidate(
                self.actor,
                candidate.pk,
                expected_revision=candidate.revision,
                approve=True,
                reason="동일 이미지의 새 사용 맥락 검토",
            )
            register_draft(self.actor, candidate.pk, expected_revision=candidate.revision)
            pending = CompanyLogoCandidate.objects.get(entry=entry, status="PENDING")
            self.assertIn(str(candidate.approved_review_id), pending.rights_basis)
            self.assertNotIn(str(old_review.pk), pending.rights_basis)
            self.assertEqual(CompanyDirectoryLogo.objects.get(entry=entry).version, old_version)
            with self.assertRaises(ValidationError):
                transition_entries(self.actor, entries, "publish")
            # Merely approving the new logo review still cannot reuse old applied bytes.
            selected = CompanyLogoCandidate.objects.filter(pk=pending.pk)
            transition_logo_candidates(self.actor, selected, "approve")
            with self.assertRaises(ValidationError):
                transition_entries(self.actor, entries, "publish")
            transition_logo_candidates(self.actor, selected, "apply")
            transition_entries(self.actor, entries, "publish")
            self.assertNotEqual(CompanyDirectoryLogo.objects.get(entry=entry).version, old_version)

    def test_review_reference_never_truncates_use_judgment(self):
        payload = profile_logo()
        payload["logo"]["rights_basis"] = "검토" * 1000
        self.assertIn("logo.review_basis_too_long", hold_reasons(payload, logo=b"synthetic"))
        candidate, _ = save_candidate(self.actor, payload, expected_revision=0, upload=image())
        with self.assertRaises(ValidationError):
            review_candidate(
                self.actor,
                candidate.pk,
                expected_revision=candidate.revision,
                approve=True,
                reason="검토 근거는 줄여 명확히 기록하고 잘라내지 않음",
            )

    def test_duplicate_preserves_existing_logo_without_registration(self):
        existing = CompanyDirectoryEntry.objects.create(
            name=profile_logo()["brand"], website="https://existing.example.com"
        )
        from matching.test_factories import synthetic_logo_content

        original = synthetic_logo_content()
        logo = CompanyDirectoryLogo.objects.create(entry=existing, content=original)
        candidate, _ = save_candidate(
            self.actor, profile_logo(), expected_revision=0, upload=image()
        )
        with self.assertRaises(ValidationError):
            review_candidate(
                self.actor,
                candidate.pk,
                expected_revision=candidate.revision,
                approve=True,
                reason="중복은 덮어쓰지 않음",
            )
        logo.refresh_from_db()
        self.assertEqual(bytes(logo.content), original)
        self.assertEqual(CompanyDirectoryEntry.objects.count(), 1)
        self.assertFalse(CompanyLogoCandidate.objects.exists())

    def test_asset_edit_cannot_republish_against_original_approval(self):
        candidate = self.ready()
        entry, _ = register_draft(self.actor, candidate.pk, expected_revision=candidate.revision)
        self.apply(entry)
        with self.assertRaises(IntegrityError), transaction.atomic():
            CompanyDirectoryLogo.objects.filter(entry=entry).update(
                content=b"unreviewed-replacement"
            )
        from matching.test_factories import synthetic_logo_content

        logo = CompanyDirectoryLogo.objects.get(entry=entry)
        logo.content = synthetic_logo_content()
        logo.save()
        with self.assertRaises(ValidationError):
            transition_entries(
                self.actor, CompanyDirectoryEntry.objects.filter(pk=entry.pk), "publish"
            )

    def test_registration_requires_logo_permission_in_addition_to_text_permissions(self):
        actor = get_user_model().objects.create_user("text-only-manager", is_staff=True)
        actor.user_permissions.add(
            *Permission.objects.filter(
                codename__in=[
                    "change_companydirectoryentry",
                    "add_companydirectoryentry",
                    "add_companyadvertisingevidence",
                    "change_officialsourcecandidate",
                    "add_officialsourcecandidate",
                ]
            )
        )
        candidate = self.ready()
        with self.assertRaises(PermissionDenied):
            register_draft(actor, candidate.pk, expected_revision=candidate.revision)
        self.assertFalse(CompanyDirectoryEntry.objects.exists())

    def test_text_batch_cannot_approve_or_publish_logo_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "profile.jsonl"
            path.write_text(json.dumps(profile_logo()))
            with self.assertRaises(CommandError):
                call_command(
                    "official_source_pilot",
                    str(path),
                    publish_reviewed_text=True,
                    actor_id=self.actor.pk,
                    review_reason="로고 공개는 별도 절차",
                    stdout=io.StringIO(),
                )
        self.assertFalse(OfficialSourceCandidate.objects.exists())

    def test_provenance_access_and_unused_logo_claims_cannot_be_relabeled(self):
        for changes in ({"api_seeded": True}, {"access": "DENIED"}):
            payload = profile_logo()
            payload["provenance"].update(changes)
            with self.assertRaises(ValidationError):
                validate_payload(payload)
        payload = profile()
        payload["logo"]["use_review"] = "CONTEXTUAL_ASSESSMENT"
        with self.assertRaises(ValidationError):
            validate_payload(payload)
