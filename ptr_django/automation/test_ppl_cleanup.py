import json
from pathlib import Path

from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings

from matching.models import AdvertisingCandidate

from .bundles import import_bundle, read_bundle
from .cleanup import clean_candidates
from .collection import report_capabilities
from .models import BrandSuggestion, VideoSnapshot
from .ppl_policy import classify
from .services import review_brand
from .tests import FIRST, ResearchTests, bundle_bytes, legacy_research_job


@override_settings(ADVERTISER_RESEARCH_ENABLED=True)
class PPLCleanupTests(TestCase):
    def setUp(self):
        ResearchTests.setUp(self)

    def candidate(self, description="유료광고 포함", automatic=True):
        import_bundle(self.operator, read_bundle(bundle_bytes(description=description, brands=1)))
        row = BrandSuggestion.objects.get(pk=FIRST)
        VideoSnapshot.objects.filter(candidate=row.candidate).update(automatic_created=automatic)
        return row

    def test_actual_random_ten_shared_policy(self):
        for record in json.loads(Path(__file__).with_name("ppl_samples.json").read_text()):
            with self.subTest(video_id=record["video_id"]):
                self.assertIs(classify(record)["allowed"], record["expected"])

    def test_dry_run_apply_and_snapshot_removal(self):
        self.candidate("쿠팡파트너스 활동 수수료")
        report = clean_candidates(self.operator)
        self.assertEqual(report["removed"], 1)
        self.assertTrue(AdvertisingCandidate.objects.exists())
        with self.assertRaises(ValidationError):
            clean_candidates(self.operator, apply=True, expected_digest="wrong")
        clean_candidates(self.operator, apply=True, expected_digest=report["digest"])
        self.assertFalse(AdvertisingCandidate.objects.exists())
        self.assertFalse(VideoSnapshot.objects.exists())
        self.assertFalse(BrandSuggestion.objects.exists())

    def test_manual_and_human_reviewed_records_are_preserved(self):
        self.candidate("수수료 제공", automatic=False)
        report = clean_candidates(self.operator)
        self.assertEqual(report["protected"], 1)
        clean_candidates(self.operator, apply=True, expected_digest=report["digest"])
        self.assertTrue(AdvertisingCandidate.objects.exists())
        VideoSnapshot.objects.update(automatic_created=True)
        review_brand(self.operator, FIRST, {"status": "IGNORED", "review_note": "사람이 제외함"})
        self.assertEqual(clean_candidates(self.operator)["protected"], 1)

    def test_review_after_preview_invalidates_apply_digest(self):
        self.candidate("수수료 제공")
        preview = clean_candidates(self.operator)
        review_brand(self.operator, FIRST, {"status": "NEEDS_VIDEO", "review_note": "직접 검수 중"})
        with self.assertRaises(ValidationError):
            clean_candidates(self.operator, apply=True, expected_digest=preview["digest"])
        self.assertEqual(BrandSuggestion.objects.get(pk=FIRST).review_note, "직접 검수 중")

    def test_paid_candidate_normalization_preserves_id(self):
        row = self.candidate("#유료광고")
        row.kind = "UNKNOWN"
        row.proposed = {"evidence": {"excerpt": ""}}
        row.save()
        preview = clean_candidates(self.operator)
        self.assertEqual(preview["kept_paid"], 1)
        clean_candidates(self.operator, apply=True, expected_digest=preview["digest"])
        row.refresh_from_db()
        self.assertEqual(str(row.pk), FIRST)
        self.assertEqual(row.kind, "PAID")
        self.assertEqual(row.proposed["evidence"]["source_field"], "description")

    def test_empty_unknown_origin_is_never_deleted(self):
        self.candidate("#광고", automatic=False)
        report = clean_candidates(self.operator)
        self.assertEqual(report["protected"], 1)

    def test_legacy_source_requires_receipts_actor_window_and_routes(self):
        import hashlib
        import uuid
        from datetime import timedelta

        from .models import CollectionBatch, CollectionJob

        row = self.candidate("쿠팡파트너스 수수료", automatic=False)
        job = CollectionJob.objects.create(
            requested_by=self.operator, kind="research", status="PARTIAL", active_key=None
        )
        CollectionJob.objects.filter(pk=job.pk).update(
            created_at=row.candidate.created_at - timedelta(seconds=1)
        )
        CollectionBatch.objects.create(
            job=job, key=uuid.uuid4(), digest=hashlib.sha256(b"synthetic").hexdigest()
        )
        snapshot = row.candidate.research_snapshot
        snapshot.payload.update(candidate_exported=True, discovery_details=[{"stage": "search"}])
        snapshot.save()
        from matching.models import OperationLog

        OperationLog.objects.filter(
            actor=self.operator, action__startswith="광고주 조사 묶음 가져오기"
        ).update(action="광고주 수집 결과 자동 등록: 1건")
        preview = clean_candidates(self.operator, legacy_job=job.pk)
        self.assertEqual(preview["removed"], 1)
        snapshot.payload["discovery_details"] = [123]
        snapshot.save()
        self.assertEqual(clean_candidates(self.operator, legacy_job=job.pk)["protected"], 1)

    def test_fresh_auto_batch_reuses_id_after_legacy_normalization(self):
        row = self.candidate("브랜드A의 유료광고 포함")
        report_capabilities({"policy_version": 2, "extraction_approved": True})
        job = legacy_research_job(self.operator)
        data = read_bundle(bundle_bytes(brands=1, strict=True))
        import uuid

        data["suggestions"][0]["id"] = str(uuid.uuid4())
        import_bundle(self.operator, data, automatic=True, collection_job=job)
        self.assertEqual(BrandSuggestion.objects.count(), 1)
        self.assertTrue(BrandSuggestion.objects.filter(pk=row.pk).exists())

    def test_refresh_removes_unreviewed_weak_auto_but_preserves_reviewed(self):
        row = self.candidate("브랜드A의 유료광고 포함")
        report_capabilities({"policy_version": 2, "extraction_approved": True})
        job = legacy_research_job(self.operator)
        data = read_bundle(bundle_bytes(description="광고 아님", brands=1))
        data["candidates"][0]["refresh_only"] = True
        data["suggestions"] = []
        review_brand(self.operator, row.pk, {"status": "NEEDS_COMPANY", "review_note": "사람의 값"})
        import_bundle(self.operator, data, automatic=True, collection_job=job)
        row.refresh_from_db()
        self.assertEqual(row.review_note, "사람의 값")
        self.assertTrue(AdvertisingCandidate.objects.exists())

    def test_old_weak_refresh_does_not_delete_newer_paid_candidate(self):
        from datetime import timedelta

        from django.utils import timezone

        row = self.candidate("브랜드A의 유료광고 포함")
        report_capabilities({"policy_version": 2, "extraction_approved": True})
        job = legacy_research_job(self.operator)
        data = read_bundle(
            bundle_bytes(
                description="수수료 제공", brands=1, fetched=timezone.now() - timedelta(minutes=1)
            )
        )
        data["candidates"][0]["refresh_only"] = True
        data["suggestions"] = []
        counts = import_bundle(self.operator, data, automatic=True, collection_job=job)
        self.assertEqual(counts["preserved"], 1)
        self.assertTrue(AdvertisingCandidate.objects.filter(pk=row.candidate_id).exists())
        self.assertEqual(
            VideoSnapshot.objects.get(candidate=row.candidate).payload["description"],
            "브랜드A의 유료광고 포함",
        )

    def test_manual_video_title_is_protected_from_cleanup_and_recollection(self):
        row = self.candidate("브랜드A의 유료광고 포함")
        candidate = row.candidate
        candidate.title = "수동으로 확인한 제목"
        candidate.save(update_fields=["title"])
        self.assertEqual(clean_candidates(self.operator)["protected"], 1)
        report_capabilities({"policy_version": 2, "extraction_approved": True})
        job = legacy_research_job(self.operator)
        import_bundle(
            self.operator,
            read_bundle(bundle_bytes(brands=1, strict=True)),
            automatic=True,
            collection_job=job,
        )
        candidate.refresh_from_db()
        self.assertEqual(candidate.title, "수동으로 확인한 제목")
