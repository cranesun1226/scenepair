"""승인 없는 직접 호출·구형 경로와 기존 읽기/정리의 호환 경계를 검사한다."""

import base64
import hashlib
import io
import json
import uuid
from datetime import timedelta
from types import SimpleNamespace

from django.contrib import admin
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from automation import tests as research_fixtures
from automation.admin import BrandSuggestionAdmin
from automation.bundles import import_bundle, read_bundle
from automation.collection import (
    claim,
    collector_readiness,
    report_capabilities,
    start_job,
)
from automation.models import (
    BrandSuggestion,
    CollectionBatch,
    CollectionJob,
    VideoSnapshot,
)
from automation.services import review_brand
from automation.tests import FIRST, bundle_bytes
from config.admin_test_utils import force_admin_login
from matching.candidate_import import import_rows, preview_csv
from matching.directory_services import ensure_business_advertiser, transition_entries
from matching.models import (
    AdvertisingCandidate,
    BusinessAccount,
    CompanyAdvertisingEvidence,
    CompanyDirectoryEntry,
)
from matching.operations_admin import AdvertisingCandidateAdmin
from matching.test_factories import business_logo, directory_logo

from .advertiser_policy import ADVERTISER_SCOPE, advertiser_derivation_allowed
from .content import POLICY_HASH
from .models import ReleaseApproval

TOKEN = "synthetic-purpose-gate-token-0123456789"


@override_settings(ADVERTISER_RESEARCH_ENABLED=True, ADVERTISER_RESEARCH_TOKEN=TOKEN)
class AdvertiserPolicyTests(TestCase):
    def setUp(self):
        research_fixtures.ResearchTests.setUp(self)
        import_bundle(self.operator, read_bundle(bundle_bytes(brands=1)))
        self.suggestion = BrandSuggestion.objects.get(pk=FIRST)
        self.candidate = self.suggestion.candidate
        self.evidence = CompanyAdvertisingEvidence.objects.create(
            entry=self.entry, source="YOUTUBE", candidate=self.candidate, url=self.candidate.url
        )
        self.historical = []
        for index in range(7):
            entry = CompanyDirectoryEntry.objects.create(
                name=f"기존 합성 기업 {index}", website=f"https://brand{index}.example.test"
            )
            CompanyAdvertisingEvidence.objects.create(
                entry=entry, source="YOUTUBE", url=self.candidate.url
            )
            directory_logo(entry)
            transition_entries(
                self.operator, CompanyDirectoryEntry.objects.filter(pk=entry.pk), "publish"
            )
            self.historical.append(entry.pk)
        report_capabilities({"policy_version": 2, "extraction_approved": True})
        self.enterContext(override_settings(YOUTUBE_ADVERTISER_DERIVATION_APPROVED=False))

    def post(self, operation, body):
        return self.client.post(
            f"/internal/advertiser-research/v1/{operation}/",
            json.dumps(body),
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer " + TOKEN,
        )

    def test_deployment_capability_does_not_activate_approval(self):
        from .advertiser_policy import PURPOSE_GUARD_CAPABILITY

        result = io.StringIO()
        call_command("advertiser_collection_check", "--purpose-guard", stdout=result)
        self.assertEqual(result.getvalue().strip(), PURPOSE_GUARD_CAPABILITY)
        self.assertFalse(advertiser_derivation_allowed())

    def test_flags_terms_and_generic_approval_cannot_enable_use(self):
        self.assertFalse(advertiser_derivation_allowed())
        with override_settings(YOUTUBE_ADVERTISER_DERIVATION_APPROVED=True):
            self.assertTrue(advertiser_derivation_allowed())
            with override_settings(YOUTUBE_DERIVED_TERMS_ACCEPTED=False):
                self.assertFalse(advertiser_derivation_allowed())
            for scope in (
                "유료 지표 공유 승인",
                "prefix " + ADVERTISER_SCOPE,
                ADVERTISER_SCOPE + " extra",
            ):
                ReleaseApproval.objects.filter(kind="YOUTUBE").update(scope=scope)
                self.assertFalse(advertiser_derivation_allowed())
            ReleaseApproval.objects.filter(kind="YOUTUBE").update(
                scope="검토 근거\n " + ADVERTISER_SCOPE + " \n허용 범위"
            )
            self.assertTrue(advertiser_derivation_allowed())

    def test_revoked_expired_stale_unreviewed_or_missing_evidence_deny(self):
        with override_settings(YOUTUBE_ADVERTISER_DERIVATION_APPROVED=True):
            for changes in (
                {"revoked_at": timezone.now()},
                {"expires_at": timezone.now()},
                {"policy_hash": "old"},
                {"reviewed_by": None},
                {"evidence_reference": " "},
                {"decision": "PENDING"},
                {"approved_at": timezone.now() + timedelta(days=1)},
            ):
                row = ReleaseApproval.objects.get(kind="YOUTUBE")
                for field, value in changes.items():
                    setattr(row, field, value)
                row.save()
                self.assertFalse(advertiser_derivation_allowed(), changes)
                ReleaseApproval.objects.filter(kind="YOUTUBE").update(
                    revoked_at=None,
                    expires_at=None,
                    policy_hash=POLICY_HASH,
                    reviewed_by=self.operator,
                    evidence_reference="synthetic-only",
                    decision="SATISFIED",
                    approved_at=timezone.now(),
                )

    def test_direct_manual_imports_and_review_are_atomic_holds(self):
        baseline = AdvertisingCandidate.objects.count()
        for operation in (
            lambda: import_bundle(self.operator, read_bundle(bundle_bytes())),
            lambda: import_rows(self.operator, preview_csv(b"videoId\nZYXWVUTSRQP\n")),
            lambda: review_brand(self.operator, FIRST, {"brand": "새 파생 브랜드"}),
        ):
            with self.assertRaises(ValidationError):
                operation()
        self.assertEqual(AdvertisingCandidate.objects.count(), baseline)
        self.suggestion.refresh_from_db()
        self.assertEqual(self.suggestion.revision, 0)

    def test_legacy_admin_and_manual_brand_creation_cannot_bypass(self):
        request = SimpleNamespace(user=self.operator)
        draft = CompanyDirectoryEntry(
            name="생기면 안 되는 기업", website="https://held.example.test"
        )
        with self.assertRaises(ValidationError):
            AdvertisingCandidateAdmin(AdvertisingCandidate, admin.site).save_model(
                request,
                self.candidate,
                SimpleNamespace(cleaned_data={"new_entry": draft}),
                True,
            )
        self.assertFalse(CompanyDirectoryEntry.objects.filter(name=draft.name).exists())
        with self.assertRaises(ValidationError):
            BrandSuggestionAdmin(BrandSuggestion, admin.site).save_model(
                request,
                BrandSuggestion(candidate=self.candidate),
                SimpleNamespace(cleaned_data={}),
                False,
            )

    def test_worker_self_report_start_claim_and_batch_receipt_are_held(self):
        self.assertFalse(collector_readiness()[0])
        with self.assertRaises(ValidationError):
            start_job(self.operator, suggestion=self.suggestion)
        self.assertFalse(CollectionJob.objects.exists())
        job = CollectionJob.objects.create(
            requested_by=self.operator,
            options={"policy_version": 2},
            status="RUNNING",
            lease_token=uuid.uuid4(),
            lease_until=timezone.now() + timedelta(minutes=5),
        )
        self.assertIsNone(claim())
        raw = bundle_bytes(brands=1, strict=True)
        response = self.post(
            "batches",
            {
                "job_id": str(job.pk),
                "lease_token": str(job.lease_token),
                "policy_version": 2,
                "key": str(uuid.uuid4()),
                "bundle": base64.b64encode(raw).decode(),
                "digest": hashlib.sha256(raw).hexdigest(),
            },
        )
        self.assertEqual(response.status_code, 409)
        self.assertFalse(CollectionBatch.objects.exists())
        self.assertEqual(self.post("ready", {}).json(), {"ready": True})
        self.assertIs(self.post("approval", {}).json()["advertiser_derivation"]["approved"], False)

    def test_new_publication_and_relabelled_evidence_are_held(self):
        for source, url, candidate in (
            ("YOUTUBE", self.candidate.url, None),
            ("OTHER", self.candidate.url, None),
            ("OTHER", "https://www.youtube.com./watch?v=example", None),
            ("OTHER", "https://brand.example.test/facts", self.candidate),
        ):
            with self.assertRaises(ValidationError):
                CompanyAdvertisingEvidence.objects.create(
                    entry=self.entry, source=source, url=url, candidate=candidate
                )
        self.evidence.source, self.evidence.url, self.evidence.candidate = (
            "OTHER",
            "https://brand.example.test/facts",
            None,
        )
        with self.assertRaises(ValidationError):
            self.evidence.save()
        query = CompanyDirectoryEntry.objects.filter(pk=self.entry.pk)
        with self.assertRaises(ValidationError):
            transition_entries(self.operator, query, "publish")
        self.entry.status = "PUBLISHED"
        with self.assertRaises(ValidationError):
            self.entry.save()

    def test_linked_business_does_not_bypass_api_origin_gate(self):
        business = BusinessAccount.objects.create(
            user=self.viewer, name="가입 기업", status="REVIEW_APPROVED"
        )
        business_logo(business)
        self.entry.linked_business = business
        self.entry.save()
        with self.assertRaises(ValidationError):
            transition_entries(
                self.operator, CompanyDirectoryEntry.objects.filter(pk=self.entry.pk), "publish"
            )

    def test_removing_evidence_cannot_erase_known_derivation_origin(self):
        from matching.models import OperationLog

        self.evidence.delete()
        OperationLog.objects.create(
            actor=self.operator, directory_entry=self.entry, action="수집 영상 검수"
        )
        self.entry.linked_business = BusinessAccount.objects.create(
            user=self.viewer, name="가입 기업", status="REVIEW_APPROVED"
        )
        business_logo(self.entry.linked_business)
        self.entry.save()
        with self.assertRaises(ValidationError):
            transition_entries(
                self.operator, CompanyDirectoryEntry.objects.filter(pk=self.entry.pk), "publish"
            )

    def test_deleted_direct_inline_evidence_preserves_origin_without_research_history(self):
        from matching.models import OperationLog

        from .advertiser_policy import YOUTUBE_ORIGIN_ACTION

        for linked in (False, True):
            with self.subTest(linked=linked):
                entry = CompanyDirectoryEntry.objects.create(
                    name=f"직접 입력 합성 기업 {linked}",
                    website="https://direct.example.test",
                )
                # 이전 버전의 직접 inline 저장을 재현한다. 새 save 감사는 없는 fixture다.
                CompanyAdvertisingEvidence.objects.bulk_create(
                    [
                        CompanyAdvertisingEvidence(
                            entry=entry, source="YOUTUBE", url=self.candidate.url
                        ),
                    ]
                )
                self.assertFalse(BrandSuggestion.objects.filter(company=entry).exists())
                self.assertFalse(OperationLog.objects.filter(directory_entry=entry).exists())
                CompanyAdvertisingEvidence.objects.filter(entry=entry).delete()
                marker = OperationLog.objects.get(directory_entry=entry)
                self.assertEqual(marker.action, YOUTUBE_ORIGIN_ACTION)
                self.assertEqual(marker.reason, "")
                self.assertIsNone(marker.actor_id)
                if linked:
                    entry.linked_business = BusinessAccount.objects.create(
                        user=self.viewer,
                        name=entry.name,
                        website=entry.website,
                        status="REVIEW_APPROVED",
                    )
                    entry.save()
                else:
                    CompanyAdvertisingEvidence.objects.create(
                        entry=entry,
                        source="OTHER",
                        url=entry.website + "/campaign",
                    )
                directory_logo(entry)
                if entry.linked_business_id:
                    business_logo(entry.linked_business)
                with self.assertRaises(ValidationError):
                    transition_entries(
                        self.operator, CompanyDirectoryEntry.objects.filter(pk=entry.pk), "publish"
                    )
                entry.status = "PUBLISHED"
                with self.assertRaises(ValidationError):
                    entry.save()
                entry.refresh_from_db()
                self.assertEqual(entry.status, "DRAFT")

    def test_normal_audit_expiry_preserves_only_non_content_origin_for_extant_entry(self):
        from matching.models import OperationLog
        from matching.services import housekeeping

        from .advertiser_policy import YOUTUBE_ORIGIN_ACTION, api_derived_entry

        entry = CompanyDirectoryEntry.objects.create(
            name="오래된 직접 근거", website="https://expiry.example.test"
        )
        CompanyAdvertisingEvidence.objects.bulk_create(
            [
                CompanyAdvertisingEvidence(entry=entry, source="YOUTUBE", url=self.candidate.url),
            ]
        )
        CompanyAdvertisingEvidence.objects.filter(entry=entry).delete()
        marker = OperationLog.objects.get(directory_entry=entry)
        personal = OperationLog.objects.create(
            directory_entry=entry,
            actor=self.operator,
            action=YOUTUBE_ORIGIN_ACTION,
            reason="일반 감사 사유",
        )
        ordinary = OperationLog.objects.create(
            directory_entry=entry, actor=self.operator, action="광고주 기업 수정"
        )
        detached = OperationLog.objects.create(action=YOUTUBE_ORIGIN_ACTION)
        OperationLog.objects.filter(
            pk__in=[marker.pk, personal.pk, ordinary.pk, detached.pk]
        ).update(
            created_at=timezone.now() - timedelta(days=365 * 3 + 1),
        )
        entry.linked_business = BusinessAccount.objects.create(
            user=self.viewer,
            name=entry.name,
            website=entry.website,
            status="REVIEW_APPROVED",
        )
        business_logo(entry.linked_business)
        entry.save()
        housekeeping()
        self.assertEqual(
            list(
                OperationLog.objects.filter(
                    pk__in=[marker.pk, personal.pk, ordinary.pk, detached.pk]
                ).values_list("pk", flat=True)
            ),
            [marker.pk],
        )
        self.assertTrue(api_derived_entry(entry))
        self.assertFalse(BrandSuggestion.objects.filter(company=entry).exists())
        self.assertFalse(entry.evidence.exists())
        with self.assertRaises(ValidationError):
            directory_logo(entry)
            transition_entries(
                self.operator, CompanyDirectoryEntry.objects.filter(pk=entry.pk), "publish"
            )
        entry.status = "PUBLISHED"
        with self.assertRaises(ValidationError):
            entry.save()

    def test_expiring_known_source_audit_keeps_only_static_origin_without_personal_content(self):
        from matching.models import OperationLog
        from matching.services import housekeeping

        from .advertiser_policy import YOUTUBE_ORIGIN_ACTION, api_derived_entry

        entry = CompanyDirectoryEntry.objects.create(
            name="정리 대상 출처 감사", website="https://audit-expiry.example.test"
        )
        CompanyAdvertisingEvidence.objects.create(entry=entry, source="OTHER", url=entry.website)
        audit = OperationLog.objects.create(
            actor=self.operator,
            directory_entry=entry,
            action="수집 영상 검수",
            reason="보존하면 안 되는 일반 감사 내용",
        )
        OperationLog.objects.filter(pk=audit.pk).update(
            created_at=timezone.now() - timedelta(days=365 * 3 + 1)
        )
        self.assertTrue(api_derived_entry(entry))
        housekeeping()
        self.assertFalse(OperationLog.objects.filter(pk=audit.pk).exists())
        marker = OperationLog.objects.get(directory_entry=entry)
        self.assertEqual(marker.action, YOUTUBE_ORIGIN_ACTION)
        self.assertEqual(marker.reason, "")
        self.assertIsNone(marker.actor_id)
        self.assertIsNone(marker.business_id)
        self.assertIsNone(marker.offer_id)
        self.assertTrue(api_derived_entry(entry))
        entry.status = "PUBLISHED"
        with self.assertRaises(ValidationError):
            entry.save()

    def test_existing_seven_and_independent_company_facts_are_preserved(self):
        query = CompanyDirectoryEntry.objects.filter(pk__in=self.historical)
        self.assertEqual(transition_entries(self.operator, query, "publish"), 0)
        self.assertEqual(query.filter(status="PUBLISHED").count(), 7)
        from matching.advertisers import advertiser_data, visible_advertisers

        public_rows = list(visible_advertisers().filter(pk__in=self.historical))
        self.assertEqual(len(public_rows), 7)
        self.assertTrue(all(advertiser_data(row)["evidence"] for row in public_rows))
        self.entry.description = "공식 회사 사이트의 독립 정보"
        self.entry.save()
        independent = CompanyDirectoryEntry.objects.create(
            name="독립 기업", website="https://independent.example.test"
        )
        CompanyAdvertisingEvidence.objects.create(
            entry=independent, source="OTHER", url=independent.website + "/campaign"
        )
        directory_logo(independent)
        self.assertEqual(
            transition_entries(
                self.operator, CompanyDirectoryEntry.objects.filter(pk=independent.pk), "publish"
            ),
            1,
        )
        business = BusinessAccount.objects.create(
            user=self.viewer,
            name="가입 프로필",
            website="https://member.example.test",
            status="REVIEW_APPROVED",
        )
        business_logo(business)
        self.assertEqual(ensure_business_advertiser(business).status, "PUBLISHED")

    def test_existing_admin_reads_add_and_export_are_distinguished(self):
        force_admin_login(self.client, self.operator)
        url = reverse("admin:advertiser_discovery") + "?candidate=" + str(FIRST)
        self.assertEqual(self.client.get(url).status_code, 200)
        response = self.client.post(url, {"action": "add_brand", "new_brand": "보류 브랜드"})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(BrandSuggestion.objects.filter(brand="보류 브랜드").exists())
        response = self.client.post(
            reverse("admin:advertiser_research_brandsuggestion_changelist"),
            {
                "action": "export_enrichment",
                "_selected_action": [str(FIRST)],
            },
        )
        self.assertNotIn("Content-Disposition", response.headers)

    def test_expiration_and_exclusion_still_work_without_new_derivation(self):
        with self.assertRaises(ValidationError):
            review_brand(
                self.operator,
                FIRST,
                {"status": "IGNORED", "review_note": "제외", "brand": "새 파생 브랜드"},
            )
        review_brand(self.operator, FIRST, {"status": "IGNORED", "review_note": "운영자 제외"})
        VideoSnapshot.objects.filter(candidate=self.candidate).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )
        call_command("expire_advertiser_research", verbosity=0)
        self.candidate.refresh_from_db()
        self.assertEqual(self.candidate.title, "")
        self.assertEqual(
            CompanyDirectoryEntry.objects.filter(
                pk__in=self.historical, status="PUBLISHED"
            ).count(),
            7,
        )
