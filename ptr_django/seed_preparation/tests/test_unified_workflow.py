import tempfile
from unittest.mock import patch

from django.test import TestCase, override_settings

from creative_agent.services.pipeline import process_next_job
from creative_agent.tests.test_pipeline import FakeProvider
from seed_preparation.models import (
    SeedAssessment,
    SeedCohort,
    SeedPreparation,
    SeedReview,
    SeedWorkflowOperation,
)
from seed_preparation.services import (
    SeedServiceError,
    approve_revisions,
    create_preparation,
    start_analysis,
)
from seed_preparation.validity import validate_prepared

from .base import SeedApiMixin


class FakeSeedProvider(FakeProvider):
    def __init__(self, *, ready=True, risk=False, multiple_cohorts=False):
        super().__init__(ready=ready)
        self.risk = risk
        self.multiple_cohorts = multiple_cohorts

    def analyze_seed(self, *, sources, manual_input, asset_ids, cohorts):
        result = self.analyze(
            sources=sources,
            manual_input=manual_input,
            asset_ids=asset_ids,
        )
        source_id = sources[0]["source_id"]
        candidates = []
        if self.ready and cohorts:
            candidates = [
                {
                    "cohort_id": cohorts[0]["id"],
                    "reason": "고객과 해결 문제가 같습니다.",
                    "confidence": 0.96,
                }
            ]
            if self.multiple_cohorts and len(cohorts) > 1:
                candidates.append(
                    {
                        "cohort_id": cohorts[1]["id"],
                        "reason": "구매 맥락도 비슷합니다.",
                        "confidence": 0.94,
                    }
                )
        result.update(
            {
                "schema_version": 3,
                "provider_name": manual_input.get("provider_name"),
                "provider_name_source_ids": [source_id],
                "competitive_profile": {
                    "target_customer": "작은 팀 운영자",
                    "problem": "반복 업무 정리",
                    "purchase_context": "업무 관리 도구 선택",
                    "conversion_difficulty": "medium",
                },
                "cohort_candidates": candidates,
                "comparison_evidence": [
                    {
                        "cohort_id": item["cohort_id"],
                        "matched_fields": ["target_customer", "problem", "purchase_context"],
                        "mismatched_fields": [],
                        "source_ids": [source_id],
                    }
                    for item in candidates
                ],
                "policy_flags": (
                    [
                        {
                            "code": "UNSUPPORTED_CATEGORY_SUSPECTED",
                            "severity": "warning",
                            "reason": "운영 판단이 필요합니다.",
                            "source_ids": [source_id],
                        }
                    ]
                    if self.risk else []
                ),
                "support_evidence": [source_id],
            }
        )
        return result


@override_settings(
    SEED_PREPARATION_ENABLED=False,
    AI_CREATIVE_ENABLED=True,
    OPENAI_API_KEY="test-key",
)
class UnifiedSeedWorkflowTests(SeedApiMixin, TestCase):
    def setUp(self):
        self.asset_root = tempfile.TemporaryDirectory()
        self.addCleanup(self.asset_root.cleanup)
        storage_override = override_settings(CREATIVE_STORAGE_ROOT=self.asset_root.name)
        storage_override.enable()
        self.addCleanup(storage_override.disable)
        self.user, self.advertiser = self.create_advertiser("unified-owner", enabled=False)
        self.cohort = SeedCohort.objects.create(
            slug="unified-team",
            name="작은 팀의 반복 업무 정리",
            target_customer="작은 팀 운영자",
            problem="반복 업무 정리",
            purchase_context="업무 관리 도구 선택",
            conversion_difficulty="medium",
            include_examples="업무 관리 서비스",
            exclude_examples="의료, 금융",
            status=SeedCohort.Status.ACTIVE,
        )
        self.preparation = create_preparation(
            self.user, self.advertiser, self.seed_payload("unified")
        )

    def drain(self, provider):
        with patch(
            "creative_agent.services.pipeline.collect_page",
            return_value={
                "excerpt": "반복 업무를 한 화면에서 정리합니다.",
                "final_url": self.preparation.project.source_url,
                "title": "제품",
                "links": [],
                "images": [],
            },
        ):
            for _ in range(30):
                if not process_next_job(provider=provider):
                    return
        self.fail("작업 큐가 제한 횟수 안에 끝나지 않았습니다.")

    def test_automatic_pass_generates_and_user_approval_prepares_without_review(self):
        preparation, _run = start_analysis(self.preparation, 1)
        self.drain(FakeSeedProvider())

        preparation.refresh_from_db()
        self.assertEqual(preparation.status, SeedPreparation.Status.CREATIVE_EDITING)
        self.assertEqual(preparation.automation_state, SeedPreparation.AutomationState.FINISHED)
        self.assertEqual(SeedReview.objects.count(), 0)
        self.assertEqual(
            preparation.assessments.filter(
                stage=SeedAssessment.Stage.CREATIVE,
                outcome=SeedAssessment.Outcome.PASS,
            ).count(),
            3,
        )
        operation = preparation.workflow_operations.get()
        self.assertEqual(operation.status, SeedWorkflowOperation.Status.SUCCEEDED)
        revisions = [
            draft.current_revision
            for draft in preparation.project.drafts.order_by("slot")
        ]
        preparation, batch = approve_revisions(
            preparation,
            {
                "expected_input_version": 1,
                "revision_ids": [item.id for item in revisions[:2]],
                "product_assessment_id": preparation.current_product_assessment_id,
                "notice_version": "seed-preparation-2026-09.v2",
                "confirmations": {
                    "facts": True,
                    "rights": True,
                    "future_visibility_notice": True,
                    "preparation_only": True,
                },
            },
            self.user,
        )
        self.assertEqual(preparation.status, SeedPreparation.Status.PREPARED)
        self.assertEqual(batch.schema_version, 2)
        self.assertEqual(batch.items.count(), 2)
        self.assertFalse(batch.reviews.exists())
        validate_prepared(preparation)

    def test_risky_product_creates_one_exception_review_without_generation(self):
        start_analysis(self.preparation, 1)
        self.drain(FakeSeedProvider(risk=True))

        self.preparation.refresh_from_db()
        self.assertEqual(
            self.preparation.status, SeedPreparation.Status.PRODUCT_REVIEW_PENDING
        )
        self.assertEqual(self.preparation.project.drafts.count(), 0)
        review = SeedReview.objects.get()
        self.assertEqual(review.assessment.outcome, SeedAssessment.Outcome.REVIEW_REQUIRED)

    def test_insufficient_product_requests_input_without_operator_review(self):
        self.preparation.project.manual_input["product_name"] = ""
        self.preparation.project.save(update_fields=["manual_input", "updated_at"])
        start_analysis(self.preparation, 1)
        self.drain(FakeSeedProvider(ready=False))

        self.preparation.refresh_from_db()
        self.assertEqual(self.preparation.status, SeedPreparation.Status.INPUT_REQUIRED)
        self.assertEqual(SeedReview.objects.count(), 0)

    def test_unified_approval_rejects_legacy_notice_without_fallback(self):
        start_analysis(self.preparation, 1)
        self.drain(FakeSeedProvider())
        self.preparation.refresh_from_db()
        revision = self.preparation.project.drafts.get(slot=1).current_revision

        with self.assertRaisesMessage(SeedServiceError, "NOTICE_STALE"):
            approve_revisions(
                self.preparation,
                {
                    "expected_input_version": 1,
                    "revision_ids": [revision.id],
                    "product_assessment_id": self.preparation.current_product_assessment_id,
                    "notice_version": "seed-preparation-2026-09.v1",
                    "confirmations": {
                        "facts": True,
                        "rights": True,
                        "future_visibility_notice": True,
                        "preparation_only": True,
                    },
                },
                self.user,
            )

    def test_work_items_are_unified_and_filter_counts_do_not_change_active_count(self):
        from creative_agent.models import CreativeProject
        from growth.models import Product

        legacy = Product.objects.create(
            advertiser=self.advertiser,
            name="이전 제품",
            url="https://example.com/old",
        )
        CreativeProject.objects.create(
            advertiser=self.advertiser,
            product=legacy,
            source_url=legacy.url,
            manual_input={"product_name": legacy.name, "provider_name": "이전 제공자"},
            destination_config={"mode": "direct_product", "url": legacy.url},
            created_by=self.user,
        )
        self.csrf = self.login(self.user)

        all_items = self.client.get("/api/advertiser/work-items/?filter=all")
        mine = self.client.get("/api/advertiser/work-items/?filter=mine")

        self.assertEqual(all_items.status_code, 200)
        self.assertEqual(
            {(item["kind"], item["id"]) for item in all_items.data["items"]},
            {("preparation", str(self.preparation.id)), ("legacy_product", str(legacy.id))},
        )
        self.assertEqual(all_items.data["active_count"], 2)
        self.assertEqual(mine.data["active_count"], 2)
        self.assertEqual(all_items.data["counts"]["all"], 2)
        self.assertEqual(all_items.data["creation_limit"], 5)

    def test_work_items_cursor_is_stable_and_bound_to_filter(self):
        from growth.models import Product

        Product.objects.bulk_create(
            [
                Product(
                    advertiser=self.advertiser,
                    name=f"이전 제품 {index}",
                    url=f"https://example.com/legacy-{index}",
                )
                for index in range(25)
            ]
        )
        self.csrf = self.login(self.user)

        first = self.client.get("/api/advertiser/work-items/?filter=all")
        second = self.client.get(
            "/api/advertiser/work-items/",
            {"filter": "all", "cursor": first.data["next_cursor"]},
        )
        mismatched = self.client.get(
            "/api/advertiser/work-items/",
            {"filter": "mine", "cursor": first.data["next_cursor"]},
        )

        first_keys = {(item["kind"], item["id"]) for item in first.data["items"]}
        second_keys = {(item["kind"], item["id"]) for item in second.data["items"]}
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(len(first_keys), 20)
        self.assertEqual(len(first_keys & second_keys), 0)
        self.assertEqual(len(first_keys | second_keys), 26)
        self.assertEqual(first.data["active_count"], second.data["active_count"])
        self.assertEqual(mismatched.status_code, 400)

    def test_work_item_resolution_checks_owner_and_accepts_legacy_kind(self):
        from growth.models import Product

        self.csrf = self.login(self.user)
        resolved = self.client.get(
            f"/api/advertiser/work-items/resolve/?kind=legacy_product&id={self.preparation.product_id}"
        )
        _other_user, other = self.create_advertiser("another-owner")
        other_product = Product.objects.create(
            advertiser=other,
            name="타인 제품",
            url="https://example.com/other",
        )
        hidden = self.client.get(
            f"/api/advertiser/work-items/resolve/?kind=product&id={other_product.id}"
        )

        self.assertEqual(resolved.status_code, 200)
        self.assertEqual(resolved.data["preparation_id"], str(self.preparation.id))
        self.assertEqual(hidden.status_code, 404)

    def test_new_creation_waits_for_unresolved_legacy_records(self):
        from growth.models import Product

        Product.objects.create(
            advertiser=self.advertiser,
            name="연결 전 제품",
            url="https://example.com/unresolved",
        )

        with self.assertRaisesMessage(SeedServiceError, "MIGRATION_IN_PROGRESS"):
            create_preparation(
                self.user,
                self.advertiser,
                self.seed_payload("blocked-by-migration"),
            )
