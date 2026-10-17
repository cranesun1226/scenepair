import base64
import hashlib
import json
import uuid
from datetime import timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from config.admin_test_utils import force_admin_login
from matching.models import AdvertisingCandidate, CompanyAdvertisingEvidence, CompanyDirectoryEntry

from .bundles import import_bundle, read_bundle
from .collection import claim, control_job, report_capabilities, start_job
from .models import BrandSuggestion, CollectionBatch, CollectionJob
from .services import review_brand
from .tests import FIRST, ResearchTests, bundle_bytes, legacy_research_job
from .youtube_advertiser_contract import VERSION

TOKEN = "synthetic-research-token-0123456789abcdef"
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
    ADVERTISER_AUTOMATIC_PUBLISH_ENABLED=False,
    ADVERTISER_AUTOMATIC_ACTOR_ID=0,
)
class CollectionTests(TestCase):
    def setUp(self):
        ResearchTests.setUp(self)
        report_capabilities(CAPABILITIES)
        self.machine = Client(enforce_csrf_checks=True)
        self.admin = Client(enforce_csrf_checks=True)
        force_admin_login(self.admin, self.operator)

    def post(self, operation, body=None, token=TOKEN):
        body = body or {}
        if operation in {"claim", "heartbeat"}:
            body = {**CAPABILITIES, **body}
        return self.machine.post(
            "/internal/advertiser-research/v1/" + operation + "/",
            json.dumps(body or {}),
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer " + token,
        )

    def active(self):
        job = CollectionJob.objects.create(
            requested_by=self.operator,
            kind="automatic",
            options={"version": VERSION, "min_views": 10000},
        )
        response = self.post("claim")
        self.assertEqual(response.status_code, 200, response.content)
        owned = response.json()
        return job, {"job_id": owned["id"], "lease_token": owned["lease_token"]}

    def legacy_receipt(self, raw, key):
        # 전환 전에 실제로 접수된 데이터·영수증·유효 점유를 재현한다.
        # 현재 claim/start 경로로 이전 작업이나 신규 ZIP 접수를 되살리지 않는다.
        counts = import_bundle(self.operator, read_bundle(raw))
        job = legacy_research_job(self.operator)
        job.status, job.lease_token = "RUNNING", uuid.uuid4()
        job.lease_until = timezone.now() + timedelta(minutes=10)
        job.save()
        CollectionBatch.objects.create(
            job=job, key=key, digest=hashlib.sha256(raw).hexdigest(), counts=counts
        )
        return job, {"job_id": str(job.pk), "lease_token": str(job.lease_token)}, counts

    def batch(self, credentials, raw=None, key=None):
        raw = raw or bundle_bytes(brands=1, strict=True)
        return self.post(
            "batches",
            {
                **credentials,
                "policy_version": 2,
                "key": str(key or uuid.uuid4()),
                "digest": hashlib.sha256(raw).hexdigest(),
                "bundle": base64.b64encode(raw).decode(),
            },
        )

    def confirm_values(self):
        return {
            "status": "CONFIRMED",
            "kind": "PAID",
            "brand": "브랜드A",
            "company": self.entry,
            "evidence_excerpt": "브랜드A의 유료광고라고 영상에서 명시",
            "company_verified_source": "https://brand.example/about",
            "company_verified_excerpt": "브랜드의 공식 사업자 정보를 확인",
            "expected_revision": BrandSuggestion.objects.get(pk=FIRST).revision,
        }

    def test_automatic_lease_and_existing_zip_manual_confirmation(self):
        job, credentials = self.active()
        self.assertEqual(self.batch(credentials).status_code, 409)
        self.assertFalse(AdvertisingCandidate.objects.exists())
        self.assertFalse(CollectionBatch.objects.exists())
        import_bundle(self.operator, read_bundle(bundle_bytes(brands=1, strict=True)))
        self.assertEqual(CollectionJob.objects.get(pk=job.pk).status, "RUNNING")
        self.assertEqual(AdvertisingCandidate.objects.count(), 1)
        self.assertFalse(CompanyAdvertisingEvidence.objects.exists())
        review_brand(self.operator, FIRST, self.confirm_values())
        self.assertEqual(CompanyAdvertisingEvidence.objects.count(), 1)
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.status, "DRAFT")
        self.assertEqual(
            self.post("finish", {**credentials, "status": "COMPLETE"}).status_code, 200
        )
        self.assertIsNone(CollectionJob.objects.get(pk=job.pk).active_key)

    def test_batch_retry_has_one_receipt_and_preserves_review(self):
        raw, key = bundle_bytes(brands=1, strict=True), uuid.uuid4()
        job, credentials, counts = self.legacy_receipt(raw, key)
        review_brand(self.operator, FIRST, self.confirm_values())
        response = self.batch(credentials, raw, key)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), counts)
        self.assertEqual(CollectionBatch.objects.count(), 1)
        self.assertEqual(BrandSuggestion.objects.get(pk=FIRST).status, "CONFIRMED")
        self.assertEqual(
            self.batch(
                credentials, bundle_bytes(description="원문 변경", brands=1, strict=True), key
            ).status_code,
            409,
        )
        self.assertEqual(self.batch(credentials, raw).status_code, 409)
        CollectionJob.objects.filter(pk=job.pk).update(
            lease_until=timezone.now() - timedelta(seconds=1)
        )
        self.assertEqual(self.batch(credentials, raw, key).status_code, 409)
        self.assertEqual(self.post("claim").status_code, 204)
        job.refresh_from_db()
        self.assertEqual(
            (job.status, job.reason, job.active_key), ("STOPPED", "retired_workflow", None)
        )
        self.assertEqual(CollectionBatch.objects.count(), 1)
        self.assertEqual(BrandSuggestion.objects.get(pk=FIRST).status, "CONFIRMED")

    def test_machine_cannot_supply_confirmed_or_cross_video_suggestion(self):
        import io
        import zipfile

        _, credentials = self.active()
        raw = bundle_bytes(brands=1, strict=True)
        for changes in [{"status": "CONFIRMED"}, {"video_id": "LMNOPQRSTUV"}]:
            with self.subTest(changes=changes):
                content = read_bundle(raw)
                content["suggestions"][0].update(changes)
                with zipfile.ZipFile(io.BytesIO(raw)) as z:
                    bodies = {name: z.read(name) for name in z.namelist()}
                bodies["suggestions.jsonl"] = (
                    json.dumps(content["suggestions"][0]) + "\n"
                ).encode()
                manifest = json.loads(bodies["manifest.json"])
                manifest["files"]["suggestions.jsonl"] = hashlib.sha256(
                    bodies["suggestions.jsonl"]
                ).hexdigest()
                bodies["manifest.json"] = json.dumps(manifest).encode()
                output = io.BytesIO()
                with zipfile.ZipFile(output, "w") as z:
                    for name, body in bodies.items():
                        z.writestr(name, body)
                with self.assertRaises(ValidationError):
                    read_bundle(output.getvalue())
        self.assertFalse(CompanyAdvertisingEvidence.objects.exists())
        self.assertEqual(self.post("confirm", credentials).status_code, 404)

    def test_expired_worker_cannot_write_after_reclaim(self):
        job, old = self.active()
        CollectionJob.objects.filter(pk=job.pk).update(
            lease_until=timezone.now() - timedelta(seconds=1)
        )
        current = self.post("claim").json()
        self.assertNotEqual(current["lease_token"], old["lease_token"])
        self.assertEqual(self.batch(old).status_code, 409)
        self.assertEqual(self.post("finish", {**old, "status": "COMPLETE"}).status_code, 409)
        self.assertFalse(AdvertisingCandidate.objects.exists())

    def test_one_job_stop_partial_resume_and_permission_revocation(self):
        job, owned = self.active()
        with self.assertRaisesMessage(ValidationError, "수동 수집은 종료"):
            start_job(self.operator)
        control_job(self.operator, job.pk, "stop")
        self.assertTrue(self.post("heartbeat", owned).json()["stop"])
        self.assertEqual(
            self.post("finish", {**owned, "status": "COMPLETE"}).json()["status"], "STOPPED"
        )
        control_job(self.operator, job.pk, "resume")
        current = claim(CAPABILITIES)
        self.assertEqual(current["id"], str(job.pk))
        self.assertNotEqual(current["lease_token"], owned["lease_token"])
        self.operator.is_active = False
        self.operator.save()
        self.assertEqual(
            self.post(
                "heartbeat", {"job_id": current["id"], "lease_token": current["lease_token"]}
            ).status_code,
            403,
        )

    def test_authentication_feature_and_csrf_boundaries(self):
        self.assertEqual(self.post("claim", token="wrong").status_code, 403)
        with override_settings(ADVERTISER_RESEARCH_ENABLED=False):
            self.assertEqual(self.post("claim").status_code, 404)
            with self.assertRaises(ValidationError):
                start_job(self.operator)
        with self.assertRaises(PermissionDenied):
            start_job(self.viewer)
        url = reverse("admin:advertiser_discovery")
        self.assertEqual(
            self.admin.post(url, {"action": "start", "days": 30, "terms": ["식품"]}).status_code,
            403,
        )
        response = self.admin.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "광고주 발굴·검수")
        self.assertContains(response, "확정 광고주 기업")
        # 업종 키워드 수동 수집 시작은 없고 자동 수집 상태만 보인다.
        self.assertNotContains(response, 'value="start"')
        self.assertNotContains(response, "업종")
        self.assertContains(response, "자동 수집")

    def test_paid_company_requirements_and_stale_review(self):
        import_bundle(self.operator, read_bundle(bundle_bytes()))
        for invalid in [
            {"kind": "PRODUCT_GIFT"},
            {"kind": "AFFILIATE"},
            {"kind": "UNKNOWN"},
            {"company_verified_source": ""},
            {"company_verified_excerpt": ""},
            {"evidence_excerpt": ""},
        ]:
            with self.subTest(invalid=invalid), self.assertRaises(ValidationError):
                review_brand(self.operator, FIRST, {**self.confirm_values(), **invalid})
        stale = self.confirm_values()
        review_brand(self.operator, FIRST, {**stale, "status": "NEEDS_COMPANY"})
        with self.assertRaises(ValidationError):
            review_brand(self.operator, FIRST, stale)
        self.assertFalse(CompanyAdvertisingEvidence.objects.exists())

    def test_display_grouping_does_not_confirm_other_video_or_merge_companies(self):
        import_bundle(self.operator, read_bundle(bundle_bytes()))
        first = BrandSuggestion.objects.get(pk=FIRST)
        other = CompanyDirectoryEntry.objects.create(
            name="서로 다른 법인", website="https://other.example"
        )
        BrandSuggestion.objects.create(
            candidate=first.candidate,
            brand=first.brand,
            company=other,
            status="NEEDS_COMPANY",
            fetched_at=timezone.now(),
        )
        url = reverse("admin:advertiser_discovery") + "?candidate=" + str(FIRST)
        response = self.admin.get(url)
        self.assertEqual(response.status_code, 200)
        review_brand(self.operator, FIRST, self.confirm_values())
        self.assertEqual(BrandSuggestion.objects.filter(status="CONFIRMED").count(), 1)
        self.assertEqual(CompanyAdvertisingEvidence.objects.count(), 1)

    def test_workspace_form_confirms_one_video_and_rejects_stale_submission(self):
        import_bundle(self.operator, read_bundle(bundle_bytes()))
        url = reverse("admin:advertiser_discovery") + "?candidate=" + FIRST
        page = self.admin.get(url)
        self.assertContains(page, 'name="expected_revision"')
        from django.conf import settings

        token = self.admin.cookies[settings.ADMIN_CSRF_COOKIE_NAME].value
        values = {
            "action": "confirm",
            "csrfmiddlewaretoken": token,
            "brand": "브랜드A",
            "kind": "PAID",
            "company": str(self.entry.pk),
            "evidence_excerpt": "브랜드A의 유료광고를 확인",
            "company_verified_source": "https://brand.example/about",
            "company_verified_excerpt": "공식 법인 정보 확인",
            "expected_revision": 0,
        }
        response = self.admin.post(url, values)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(BrandSuggestion.objects.get(pk=FIRST).status, "CONFIRMED")
        self.assertEqual(CompanyAdvertisingEvidence.objects.count(), 1)
        stale = self.admin.post(
            url, {**values, "action": "ignore", "review_note": "다른 화면의 오래된 검수"}
        )
        self.assertEqual(stale.status_code, 200)
        self.assertContains(stale, "다른 검수 결과가 저장되었습니다")
        self.assertEqual(BrandSuggestion.objects.get(pk=FIRST).status, "CONFIRMED")

    def test_retired_enrichment_post_preserves_existing_review_and_creates_no_job(self):
        import_bundle(self.operator, read_bundle(bundle_bytes(brands=1)))
        row = BrandSuggestion.objects.get(pk=FIRST)
        url = reverse("admin:advertiser_discovery") + "?candidate=" + FIRST
        self.admin.get(url)
        from django.conf import settings

        token = self.admin.cookies[settings.ADMIN_CSRF_COOKIE_NAME].value
        response = self.admin.post(
            url,
            {"action": "enrich", "csrfmiddlewaretoken": token, "brand": "변경되면 안 되는 이름"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "검수할 후보와 동작을 확인해 주세요")
        row.refresh_from_db()
        self.assertEqual((row.brand, row.revision, row.reviewed_at), ("브랜드A", 0, None))
        self.assertFalse(CollectionJob.objects.exists())

    def test_legacy_manual_admin_can_add_new_brand_with_revision_guard(self):
        import_bundle(self.operator, read_bundle(bundle_bytes()))
        url = reverse("admin:advertiser_research_brandsuggestion_add")
        self.admin.get(url)
        from django.conf import settings

        token = self.admin.cookies[settings.ADMIN_CSRF_COOKIE_NAME].value
        response = self.admin.post(
            url,
            {
                "csrfmiddlewaretoken": token,
                "candidate": str(BrandSuggestion.objects.get(pk=FIRST).candidate_id),
                "brand": "수동 입력 광고주",
                "status": "NEEDS_COMPANY",
                "kind": "UNKNOWN",
            },
        )
        self.assertEqual(response.status_code, 302)
        row = BrandSuggestion.objects.get(brand="수동 입력 광고주")
        self.assertEqual(row.revision, 1)
        self.assertIsNotNone(row.reviewed_at)

    def test_malformed_internal_payload_is_rejected_without_error_details(self):
        _, owned = self.active()
        response = self.post("heartbeat", {**owned, "checkpoint": {"run_id": 123}})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json(), {"error": "invalid_or_expired"})

    def test_stale_or_old_worker_blocks_start_and_resume(self):
        from .collection import collector_readiness
        from .models import CollectorState

        for values in (
            {"policy_version": 1},
            {"seen_at": timezone.now() - timedelta(seconds=241)},
        ):
            CollectorState.objects.filter(pk=1).update(
                policy_version=2,
                automatic_ready=True,
                seen_at=timezone.now(),
                **{
                    key: value
                    for key, value in values.items()
                    if key not in {"policy_version", "automatic_ready", "seen_at"}
                },
            )
            CollectorState.objects.filter(pk=1).update(**values)
            self.assertFalse(collector_readiness()[0])
            with self.assertRaises(ValidationError):
                start_job(self.operator)
        old = CollectionJob.objects.create(
            requested_by=self.operator,
            active_key=None,
            status="PARTIAL",
            options={"days": 30, "terms": ["식품"]},
        )
        with self.assertRaisesMessage(ValidationError, "수동 수집은 종료"):
            control_job(self.operator, old.pk, "resume")

    def test_rejects_old_batch_or_affiliate_even_with_paid_proposal(self):
        _, credentials = self.active()
        self.assertEqual(
            self.post("batches", {**credentials, "policy_version": 1}).status_code, 409
        )
        raw = bundle_bytes(description="쿠팡파트너스 수수료", brands=1, strict=True)
        self.assertEqual(self.batch(credentials, raw).status_code, 409)
        self.assertFalse(AdvertisingCandidate.objects.exists())

    def test_mismatched_disclosure_location_is_rejected(self):
        job = legacy_research_job(self.operator)
        data = read_bundle(bundle_bytes(brands=1, strict=True))
        data["suggestions"][0]["evidence"]["source_field"] = "title"
        with self.assertRaises(ValidationError):
            import_bundle(self.operator, data, automatic=True, collection_job=job)
        self.assertFalse(AdvertisingCandidate.objects.exists())

    def test_readiness_claim_without_current_capabilities_rejected(self):
        response = self.machine.post(
            "/internal/advertiser-research/v1/claim/",
            "{}",
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer " + TOKEN,
        )
        self.assertEqual(response.status_code, 409)

    def test_workspace_shows_title_channel_and_disclosure(self):
        import_bundle(self.operator, read_bundle(bundle_bytes(brands=1, strict=True)))
        page = self.admin.get(reverse("admin:advertiser_discovery"))
        self.assertContains(page, "게임 리뷰")
        self.assertContains(page, "크리에이터")
        self.assertContains(page, "브랜드A의 유료광고 포함")


class SupplyStatsTests(TestCase):
    def test_extended_cost_stats_and_old_fields_remain_valid_without_private_values(self):
        from .collection import clean_stats

        counts = {
            name: 1
            for name in (
                "llm_initial_calls",
                "llm_repair_calls",
                "llm_cache_hits",
                "analysis_limited",
                "llm_cached_tokens",
                "llm_cache_write_tokens",
                "llm_reasoning_tokens",
                "llm_usage_unknown",
                "discovery_steps",
                "uploads_candidates",
                "uploads_detail_cache_hits",
                "uploads_pages",
                "uploads_channels",
                "uploads_backfill_completed",
                "uploads_backfill_pending",
                "llm_calls",
                "completed",
            )
        }
        self.assertEqual(clean_stats(counts), counts)
        for invalid in ({"prompt": "private"}, {"llm_calls": None}, {"llm_usage_unknown": True}):
            with self.assertRaises(ValidationError):
                clean_stats(invalid)


@override_settings(
    ADVERTISER_RESEARCH_ENABLED=True,
    ADVERTISER_RESEARCH_TOKEN=TOKEN,
    ADVERTISER_AUTOMATIC_ENABLED=True,
    ADVERTISER_AUTOMATIC_PUBLISH_ENABLED=False,
    ADVERTISER_AUTOMATIC_ACTOR_ID=0,
)
class AnalysisControlTests(TestCase):
    setUp = CollectionTests.setUp
    post = CollectionTests.post
    active = CollectionTests.active

    def test_pause_analysis_keeps_lease_and_source_collection(self):
        job, credentials = self.active()
        control_job(self.operator, job.pk, "pause_analysis")
        response = self.post(
            "heartbeat",
            {
                **credentials,
                "stats": {
                    "analysis_concurrency": 8,
                    "analysis_peak_inflight": 8,
                    "batch_pending": 10,
                },
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["analysis_paused"])
        self.assertFalse(response.json()["stop"])
        revision = response.json()["analysis_control_id"]
        control_job(self.operator, job.pk, "resume_analysis")
        resumed = self.post("heartbeat", credentials).json()
        self.assertFalse(resumed["analysis_paused"])
        self.assertNotEqual(resumed["analysis_control_id"], revision)
        job.refresh_from_db()
        self.assertEqual(job.status, "RUNNING")
        self.assertIsNotNone(job.lease_until)
