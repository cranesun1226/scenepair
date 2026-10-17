"""목적 승인 검사 제거 후 출처 보존과 기존 공개 호환을 검사한다."""

import json
from datetime import timedelta

from django.test import TestCase, override_settings
from django.utils import timezone

from automation import tests as research_fixtures
from automation.bundles import import_bundle, read_bundle
from automation.collection import (
    report_capabilities,
)
from automation.models import (
    BrandSuggestion,
    CollectionJob,
)
from automation.tests import FIRST, bundle_bytes
from automation.youtube_advertiser_contract import VERSION
from matching.directory_services import ensure_business_advertiser, transition_entries
from matching.models import (
    BusinessAccount,
    CompanyAdvertisingEvidence,
    CompanyDirectoryEntry,
)
from matching.test_factories import business_logo, directory_logo

TOKEN = "synthetic-purpose-gate-token-0123456789"
CAPABILITIES = {
    "policy_version": 2,
    "automatic_ready": True,
    "advertiser_identity_version": VERSION,
    "refresh_feed_version": 1,
    "paid_discovery_version": 1,
}


@override_settings(
    ADVERTISER_RESEARCH_ENABLED=True,
    ADVERTISER_RESEARCH_TOKEN=TOKEN,
    ADVERTISER_AUTOMATIC_ENABLED=True,
    ADVERTISER_AUTOMATIC_ACTOR_ID=0,
)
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
        report_capabilities(CAPABILITIES)

    def post(self, operation, body):
        return self.client.post(
            f"/internal/advertiser-research/v1/{operation}/",
            json.dumps(body),
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer " + TOKEN,
        )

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
        directory_logo(entry)
        transition_entries(
            self.operator, CompanyDirectoryEntry.objects.filter(pk=entry.pk), "publish"
        )
        entry.refresh_from_db()
        self.assertEqual(entry.status, "PUBLISHED")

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

    def test_automatic_collection_needs_no_purpose_approval_record(self):
        from automation.collection import claim, collector_readiness
        from compliance.models import ReleaseApproval

        self.assertFalse(ReleaseApproval.objects.filter(kind="YOUTUBE").exists())
        self.assertTrue(collector_readiness()[0])
        job = CollectionJob.objects.create(
            requested_by=self.operator, kind="automatic", options={"version": VERSION}
        )
        self.assertEqual(claim(CAPABILITIES)["id"], str(job.pk))
        self.assertFalse(ReleaseApproval.objects.filter(kind="YOUTUBE").exists())

    def test_existing_manual_publication_needs_no_purpose_approval_record(self):
        from compliance.models import ReleaseApproval

        entry = CompanyDirectoryEntry.objects.get(pk=self.historical[0])
        entry.status = "DRAFT"
        entry.save()
        self.assertEqual(
            transition_entries(
                self.operator, CompanyDirectoryEntry.objects.filter(pk=entry.pk), "publish"
            ),
            1,
        )
        self.assertFalse(ReleaseApproval.objects.filter(kind="YOUTUBE").exists())

    def test_removed_approval_endpoint_is_unavailable(self):
        self.assertEqual(self.post("approval", {}).status_code, 404)
