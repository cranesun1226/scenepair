import copy
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import timedelta
from pathlib import Path
from threading import Barrier, Event, Thread
from types import SimpleNamespace
from unittest.mock import patch

from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import close_old_connections, connection, connections
from django.test import Client, SimpleTestCase, TestCase, TransactionTestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from compliance.test_factories import member
from creators.models import Channel, CreatorProfile
from matching.tests_discovery import make_business

from . import media, pipeline, provider, worker
from .errors import ReviewError
from .models import ReviewUsage, VideoReview
from .storage import USAGE_KEY, directory

GUIDELINE = "제품을 3초 이상 노출하고 유료광고임을 명확히 표시하세요. 효과를 과장하지 마세요."
TRANSCRIPT = [{"start": 0, "end": 4, "text": "이 영상에는 유료광고가 포함되어 있습니다."}]
PLAN = {
    "requirements": [
        {
            "id": "R1",
            "quote": "제품을 3초 이상 노출하고 유료광고임을 명확히 표시하세요.",
            "requirement": "제품 3초 노출 및 고지",
        },
        {"id": "R2", "quote": "효과를 과장하지 마세요.", "requirement": "효과 과장 금지"},
    ],
    "segments": [{"start": 1, "end": 3}],
    "reason": "합성 광고 구간",
    "visual_observations": [],
    "transcript_ad_indices": [],
}


RAW_PLAN = {
    **PLAN,
    "requirements": [
        {"id": row["id"], "source_id": f"S{i + 1}", "requirement": row["requirement"]}
        for i, row in enumerate(PLAN["requirements"])
    ],
}


def plan_response(prompt, payload, schema, **kwargs):
    if schema["properties"].get("requirements", {}).get("type") == "object":
        return {
            "requirements": {
                unit["id"]: {
                    "requirements": [
                        {
                            "requirement": unit["text"],
                            "condition": "",
                            "applicability": "applies",
                            "applicability_reason": "video requirement",
                            "verification_scope": "all_occurrences",
                        }
                    ],
                    "context": "",
                }
                for unit in payload["source_units"]
            }
        }, {"request_id": "audit-synthetic"}
    return copy.deepcopy(RAW_PLAN), {"request_id": "plan-synthetic"}


def report(frames):
    item = {
        "state": "uncertain",
        "evidence": "업로드 영상에서 확인한 합성 근거",
        "start": 1,
        "end": 3,
        "suggestion": "담당자가 원본을 확인하세요.",
    }
    return {
        "summary": "합성 검수 결과",
        "checklist": [{**item, "requirement_id": row["id"]} for row in PLAN["requirements"]],
        "shots": [
            {"frame_id": f["id"], "state": "met", "observation": "합성 장면", "suggestion": ""}
            for f in frames
        ],
        "checks": [
            {**item, "category": category, "source_ids": []}
            for category in ["flow", "disclosure", "claims", "rights", "safety", "sector"]
        ],
    }


def raw_report(frames):
    report_value = report(frames)

    def finding(row):
        return {
            "state": row["state"],
            "assessment": row["evidence"],
            "evidence_kind": "unverifiable",
            "transcript_indices": [],
            "frame_ids": [],
            "suggestion": row["suggestion"],
        }

    return {
        "summary": report_value["summary"],
        "checklist": {row["requirement_id"]: finding(row) for row in report_value["checklist"]},
        "shots": {
            f"F{row['frame_id']}": {k: v for k, v in row.items() if k != "frame_id"}
            for row in report_value["shots"]
        },
        "checks": {
            row["category"]: {**finding(row), "source_ids": row["source_ids"]}
            for row in report_value["checks"]
        },
    }


@override_settings(
    VIDEO_REVIEW_ENABLED=True,
    VIDEO_REVIEW_OPENAI_API_KEY="synthetic-not-a-real-key",
    INFLUENCER_SITE_URL="http://localhost:3000",
    ADVERTISER_SITE_URL="http://localhost:3200",
)
class ReviewTests(TestCase):
    def setUp(self):
        overview = patch("video_reviews.media.overview", return_value=[])
        overview.start()
        self.addCleanup(overview.stop)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = self.settings(VIDEO_REVIEW_ROOT=self.temp.name)
        self.root.enable()
        self.addCleanup(self.root.disable)
        self.user = member(get_user_model().objects.create_user(username="review-creator"))
        CreatorProfile.objects.create(user=self.user, consented_at=timezone.now())
        Channel.objects.create(
            user=self.user,
            youtube_id="synthetic-review-channel",
            next_sync_at=timezone.now() + timedelta(days=100),
        )
        self.client = Client(HTTP_HOST="localhost:3000")
        self.client.force_login(self.user)
        self.base = "/api/matching/video-reviews/"

    def upload(self, key=None, **changes):
        data = {
            "guideline": SimpleUploadedFile("brief.txt", GUIDELINE.encode()),
            "video": SimpleUploadedFile("draft.mp4", b"\x00\x00\x00\x18ftypmp42" + b"0" * 20),
            "client_key": str(key or uuid.uuid4()),
            "consent": "true",
            "title": "합성 검수",
        }
        data.update(changes)
        return self.client.post(self.base, data)

    def create(self):
        response = self.upload()
        self.assertEqual(response.status_code, 201, response.content)
        return VideoReview.objects.get(pk=response.json()["review"]["id"])

    def post(self, row, **data):
        return self.client.post(
            f"{self.base}{row.pk}/", json.dumps(data), content_type="application/json"
        )

    def test_required_inputs_consent_formats_and_disabled_are_enforced(self):
        for changes, code in [
            ({"video": ""}, "REVIEW_INPUTS_REQUIRED"),
            ({"guideline": ""}, "REVIEW_INPUTS_REQUIRED"),
            ({"consent": "false"}, "REVIEW_CONSENT_REQUIRED"),
            ({"video": SimpleUploadedFile("video.mp4", b"not-a-video")}, "INVALID_VIDEO"),
        ]:
            response = self.upload(**changes)
            self.assertEqual(response.status_code, 400)
            self.assertEqual(response.json()["error"], code)
        with override_settings(VIDEO_REVIEW_ENABLED=False):
            self.assertFalse(self.client.get(self.base).json()["available"])
            self.assertEqual(self.upload().status_code, 503)
        self.assertEqual(VideoReview.objects.count(), 0)

    def test_collection_key_cannot_enable_or_fund_the_review_queue(self):
        with (
            override_settings(
                VIDEO_REVIEW_OPENAI_API_KEY="", RESEARCH_OPENAI_API_KEY="synthetic-collector-key"
            ),
            patch("video_reviews.pipeline.process") as process,
        ):
            self.assertFalse(self.client.get(self.base).json()["available"])
            self.assertEqual(self.upload().status_code, 503)
            self.assertFalse(pipeline.run_one())
            process.assert_not_called()

    def test_owner_surface_and_csrf_isolation(self):
        row = self.create()
        other = member(get_user_model().objects.create_user(username="review-other"))
        CreatorProfile.objects.create(user=other, consented_at=timezone.now())
        Channel.objects.create(
            user=other,
            youtube_id="synthetic-other-review",
            next_sync_at=timezone.now() + timedelta(days=100),
        )
        client = Client(HTTP_HOST="localhost:3000")
        client.force_login(other)
        for suffix in ["", "files/video/", "files/guideline/", "files/captions/"]:
            self.assertEqual(client.get(f"{self.base}{row.pk}/{suffix}").status_code, 404)
        self.assertEqual(client.get(self.base).json()["reviews"], [])
        business = member(get_user_model().objects.create_user(username="review-business"))
        make_business(business, "합성 광고주")
        brand = Client(HTTP_HOST="localhost:3200")
        brand.force_login(business)
        brand.cookies["porturun_business_session"] = brand.cookies[
            "porturun_influencer_session"
        ].value
        self.assertEqual(brand.get("/api/business/video-reviews/").status_code, 200)
        self.assertEqual(
            brand.get(f"/api/business/video-reviews/{row.pk}/files/video/").status_code, 404
        )
        self.assertEqual(brand.get(self.base).status_code, 404)
        csrf = Client(enforce_csrf_checks=True, HTTP_HOST="localhost:3000")
        csrf.force_login(self.user)
        self.assertEqual(
            csrf.post(self.base, {}, HTTP_X_CSRFTOKEN="synthetic-invalid-csrf").status_code, 403
        )
        self.assertEqual(Client(HTTP_HOST="localhost:3000").get(self.base).status_code, 401)

    def test_idempotency_and_daily_budget_survive_deletion(self):
        key = uuid.uuid4()
        self.assertEqual(self.upload(key).status_code, 201)
        self.assertEqual(self.upload(key).status_code, 200)
        self.assertEqual(VideoReview.objects.count(), 1)
        self.assertEqual(ReviewUsage.objects.get(owner=self.user).submissions, 1)
        row = VideoReview.objects.get()
        folder = directory(row.pk)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.post(row, action="delete").status_code, 200)
        self.assertFalse(folder.exists())
        usage = ReviewUsage.objects.get(owner=self.user)
        usage.submissions = 10
        usage.save()
        self.assertEqual(self.upload().status_code, 429)

    def test_busy_delete_and_invalid_ranges_do_not_mutate(self):
        row = self.create()
        row.status = "REVIEWING"
        row.save()
        self.assertEqual(self.post(row, action="delete").status_code, 409)
        row.status, row.duration, row.requirements = "AWAITING_SEGMENT", 1000, PLAN["requirements"]
        row.save()
        for segments in [
            [{"start": 1, "end": 1001}],
            [{"start": 1, "end": 650}],
            [{"start": 1, "end": 5}, {"start": 4, "end": 6}],
            [{"start": True, "end": 5}],
        ]:
            self.assertEqual(
                self.post(row, action="confirm_segments", segments=segments).status_code, 400
            )
        segments = [{"start": 1, "end": 3}]
        self.assertEqual(
            self.post(row, action="confirm_segments", segments=segments).status_code, 200
        )
        self.assertEqual(
            self.post(row, action="confirm_segments", segments=segments).status_code, 200
        )
        row.refresh_from_db()
        self.assertEqual(row.status, "QUEUED_REVIEW")

    def test_private_video_ranges_and_captions(self):
        row = self.create()
        url = f"{self.base}{row.pk}/files/"
        row.transcript = TRANSCRIPT
        row.save()

        async def consume(response):
            return b"".join([chunk async for chunk in response.streaming_content])

        response = self.client.get(url + "video/", HTTP_RANGE="bytes=4-7")
        self.assertEqual(response.status_code, 206)
        self.assertEqual(response["Cache-Control"], "private, no-store")
        self.assertEqual(async_to_sync(consume)(response), b"ftyp")
        response = self.client.get(url + "video/", HTTP_RANGE="bytes=-2")
        self.assertEqual(async_to_sync(consume)(response), b"00")
        self.assertEqual(self.client.get(url + "video/", HTTP_RANGE="bytes=900-").status_code, 416)
        self.assertContains(self.client.get(url + "captions/"), "WEBVTT")
        row.expires_at = timezone.now() - timedelta(seconds=1)
        row.save()
        self.assertEqual(self.client.get(url + "video/").status_code, 404)
        folder = directory(row.pk)
        with self.captureOnCommitCallbacks(execute=True):
            pipeline.expire()
        self.assertFalse(folder.exists())

    def test_pipeline_requires_human_segment_then_returns_grounded_complete_report(self):
        row = self.create()
        with (
            patch("video_reviews.media.probe", return_value=4),
            patch("video_reviews.media.document", return_value=GUIDELINE),
            patch("video_reviews.media.audio"),
            patch(
                "video_reviews.provider.transcribe",
                return_value=(TRANSCRIPT, {"request_id": "stt-synthetic"}),
            ) as stt,
            patch(
                "video_reviews.provider.structured",
                side_effect=plan_response,
            ),
        ):
            self.assertTrue(pipeline.run_one())
            self.assertFalse(pipeline.run_one())
            stt.assert_called_once()
            self.assertEqual(stt.call_args.kwargs, {"language": "ko"})
        row.refresh_from_db()
        self.assertEqual(row.status, "AWAITING_SEGMENT")
        self.assertEqual(row.proposal["transcription_language"], "ko")
        self.assertIn("overview", row.proposal)
        self.assertEqual(row.proposal["overview_version"], media.VISUAL_SCAN_VERSION)
        self.assertEqual(row.segments, [])
        self.post(row, action="confirm_segments", segments=PLAN["segments"])
        frames = [{"id": 0, "time": 2, "start": 1, "end": 3, "scope": "ad", "file": "frame-0.jpg"}]
        with (
            patch("video_reviews.media.extract", return_value=frames),
            patch("video_reviews.provider.transcribe") as stt,
            patch(
                "video_reviews.provider.structured",
                return_value=(raw_report(frames), {"request_id": "review-synthetic"}),
            ),
        ):
            self.assertTrue(pipeline.run_one())
            stt.assert_not_called()
        row.refresh_from_db()
        self.assertEqual(row.status, "COMPLETED")
        self.assertTrue(row.result["human_review_required"])
        self.assertEqual(
            {k for k in row.receipts if ":" not in k},
            {"transcription", "plan", "guideline_audit", "review"},
        )
        self.assertEqual(sum(k.startswith("audit:") for k in row.receipts), 1)
        audit_keys = {k for k in row.receipts if k.startswith("audit:")}
        self.assertTrue(audit_keys <= row.proposal["batch_cache"].keys())

    def test_transcription_language_is_validated_and_exposed(self):
        self.assertEqual(self.upload(transcription_language="invalid").status_code, 400)
        for language in ("ko", "en", "ja", "zh", ""):
            with self.subTest(language=language):
                VideoReview.objects.all().delete()
                response = self.upload(transcription_language=language)
                self.assertEqual(response.status_code, 201)
                self.assertEqual(response.json()["review"]["transcription_language"], language)

    def test_video_without_audio_reaches_segment_confirmation_and_reuses_empty_transcript(self):
        row = self.create()
        with (
            patch("video_reviews.media.probe", return_value=4),
            patch("video_reviews.media.document", return_value=GUIDELINE),
            patch("video_reviews.media.audio", return_value=False) as audio,
            patch("video_reviews.provider.transcribe") as stt,
            patch("video_reviews.provider.structured", side_effect=plan_response),
        ):
            pipeline.run_one()
            row.refresh_from_db()
            self.assertEqual(row.status, "AWAITING_SEGMENT")
            self.assertEqual(row.transcript, [])
            self.assertEqual(row.receipts["transcription"]["skipped"], "no_audio_track")
            row.status = "FAILED"
            row.save()
            self.post(row, action="retry")
            pipeline.run_one()
            row.refresh_from_db()
            self.assertEqual(row.status, "AWAITING_SEGMENT")
            audio.assert_called_once()
            stt.assert_not_called()

    def test_visual_capacity_failure_stops_before_paid_transcription(self):
        row = self.create()
        with (
            patch("video_reviews.media.probe", return_value=93),
            patch("video_reviews.media.document", return_value=GUIDELINE),
            patch("video_reviews.media.overview", side_effect=ReviewError("VISUAL_COVERAGE_LIMIT")),
            patch("video_reviews.media.audio") as audio,
            patch("video_reviews.provider.transcribe") as stt,
            patch("video_reviews.provider.structured") as model,
        ):
            self.assertTrue(pipeline.run_one())
            audio.assert_not_called()
            stt.assert_not_called()
            model.assert_not_called()
        row.refresh_from_db()
        self.assertEqual(row.status, "FAILED")
        self.assertEqual(row.error_code, "VISUAL_COVERAGE_LIMIT")
        self.assertEqual(row.receipts, {})

    def test_audit_failure_retry_reuses_paid_plan_and_visual_overview(self):
        row = self.create()
        row.duration, row.guideline_text, row.transcript = 4, GUIDELINE, TRANSCRIPT
        row.save()
        failed = False

        def respond(prompt, payload, schema, **kwargs):
            nonlocal failed
            if schema["properties"].get("requirements", {}).get("type") == "object" and not failed:
                failed = True
                raise ReviewError("AI_UNAVAILABLE")
            return plan_response(prompt, payload, schema, **kwargs)

        with (
            patch("video_reviews.provider.structured", side_effect=respond) as calls,
            patch("video_reviews.media.overview", return_value=[]) as overview,
            patch("video_reviews.provider.transcribe") as stt,
        ):
            pipeline.run_one()
            row.refresh_from_db()
            self.assertEqual(row.status, "FAILED")
            self.assertIn("plan", row.receipts)
            self.assertEqual(self.post(row, action="retry").status_code, 200)
            pipeline.run_one()
            row.refresh_from_db()
            self.assertEqual(row.status, "AWAITING_SEGMENT")
            self.assertEqual(calls.call_count, 3)
            overview.assert_called_once()
            stt.assert_not_called()

    def test_invalid_or_partial_ai_results_cannot_be_completed_and_retry_reuses_stt(self):
        row = self.create()
        row.duration, row.guideline_text, row.transcript = 4, GUIDELINE, TRANSCRIPT
        row.save()
        invalid = copy.deepcopy(PLAN)
        invalid["requirements"][0]["quote"] = "문서에 존재하지 않는 내용"
        with (
            patch("video_reviews.provider.structured", return_value=(invalid, {})),
            patch("video_reviews.provider.transcribe") as stt,
        ):
            pipeline.run_one()
            stt.assert_not_called()
        row.refresh_from_db()
        self.assertEqual(row.error_code, "UNGROUNDED_GUIDELINE")
        self.assertEqual(row.status, "FAILED")
        self.assertEqual(self.post(row, action="retry").status_code, 200)
        with (
            patch("video_reviews.provider.structured", side_effect=plan_response),
            patch("video_reviews.provider.transcribe") as stt,
        ):
            pipeline.run_one()
            stt.assert_not_called()
        row.refresh_from_db()
        row.frames = [{"id": 0}]
        row.requirements = PLAN["requirements"]
        incomplete = report(row.frames)
        incomplete["checklist"] = []
        with self.assertRaises(ReviewError):
            pipeline.validate_report(incomplete, row)

    def test_expired_lease_fails_without_replaying_paid_calls_and_stale_worker_cannot_write(self):
        row = self.create()
        row.status, row.lease_token = "TRANSCRIBING", uuid.uuid4()
        row.lease_until = timezone.now() - timedelta(seconds=1)
        row.save()
        self.assertIsNone(pipeline.claim())
        with self.assertRaises(ReviewError):
            pipeline.checkpoint(row, status="COMPLETED")
        row.refresh_from_db()
        self.assertEqual(row.error_code, "WORKER_INTERRUPTED")
        self.assertEqual(row.status, "FAILED")

    def test_disabled_queue_recovers_interrupted_work_without_making_paid_calls(self):
        row = self.create()
        row.status, row.lease_token = "EXTRACTING", uuid.uuid4()
        row.lease_until = timezone.now() - timedelta(seconds=1)
        row.save()
        with (
            override_settings(VIDEO_REVIEW_ENABLED=False),
            patch("video_reviews.pipeline.process") as process,
        ):
            self.assertFalse(pipeline.run_one())
            process.assert_not_called()
        row.refresh_from_db()
        self.assertEqual(row.status, "FAILED")
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.post(row, action="delete").status_code, 200)

    def test_expired_worker_cannot_renew_its_own_lease(self):
        row = self.create()
        claimed = pipeline.claim()
        VideoReview.objects.filter(pk=row.pk).update(
            lease_until=timezone.now() - timedelta(seconds=1)
        )
        with self.assertRaisesMessage(ReviewError, "LEASE_LOST"):
            pipeline.checkpoint(claimed, status="COMPLETED")

    def test_transcript_cannot_be_clamped_to_an_inverted_time_range(self):
        row = self.create()
        row.duration, row.guideline_text = 4, GUIDELINE
        row.save()
        with (
            patch("video_reviews.media.audio"),
            patch(
                "video_reviews.provider.transcribe",
                return_value=([{"start": 4.1, "end": 4.3, "text": "영상 밖 자막"}], {}),
            ),
            patch("video_reviews.provider.structured") as structured,
        ):
            pipeline.run_one()
            structured.assert_not_called()
        row.refresh_from_db()
        self.assertEqual(row.error_code, "INVALID_TRANSCRIPT")
        self.assertEqual(row.transcript, [])

    def test_derived_assets_use_only_the_committed_run_and_retry_reuses_saved_frames(self):
        row = self.create()
        root = directory(row.pk)
        saved = root / "runs" / str(uuid.uuid4())
        saved.mkdir(parents=True)
        (saved / "frame-0.jpg").write_bytes(b"committed-frame")
        (saved / "clip-0.mp4").write_bytes(b"committed-clip")
        (root / "frame-0.jpg").write_bytes(b"stale-frame")
        row.frames = [
            {
                "id": 0,
                "time": 2,
                "start": 1,
                "end": 3,
                "scope": "ad",
                "file": str((saved / "frame-0.jpg").relative_to(root)),
            }
        ]
        row.guideline_text = GUIDELINE
        row.segments, row.requirements, row.duration = PLAN["segments"], PLAN["requirements"], 4
        row.status = "FAILED"
        row.save()
        url = f"{self.base}{row.pk}/files/"
        response = self.client.get(url + "frame-0/")
        self.assertEqual(b"".join(response.streaming_content), b"committed-frame")

        async def consume(response):
            return b"".join([chunk async for chunk in response.streaming_content])

        self.assertEqual(
            async_to_sync(consume)(self.client.get(url + "clip-0/")), b"committed-clip"
        )
        self.assertEqual(self.post(row, action="retry").status_code, 200)
        with (
            patch("video_reviews.media.extract") as extract,
            patch("video_reviews.provider.structured", return_value=(raw_report(row.frames), {})),
        ):
            pipeline.run_one()
            extract.assert_not_called()
        row.refresh_from_db()
        self.assertEqual(row.status, "COMPLETED")
        self.assertEqual(row.frames[0]["file"], str((saved / "frame-0.jpg").relative_to(root)))

    def test_database_owner_cascade_supports_code_without_review_models(self):
        if connection.vendor != "postgresql":
            self.skipTest("Production uses PostgreSQL database cascades")
        row = self.create()
        owner = get_user_model().objects.create_user(username="review-legacy-delete")
        row.owner = owner
        row.save()
        ReviewUsage.objects.create(owner=owner, day=timezone.localdate(), submissions=1)
        # This is the deletion boundary of an older ORM that cannot collect the new tables.
        with connection.cursor() as cursor:
            cursor.execute(
                f"DELETE FROM {connection.ops.quote_name(owner._meta.db_table)} WHERE id = %s",
                [owner.pk],
            )
        self.assertFalse(VideoReview.objects.filter(pk=row.pk).exists())
        self.assertFalse(ReviewUsage.objects.filter(owner_id=owner.pk).exists())

    def test_empty_summary_or_missing_fix_in_an_issue_cannot_complete_review(self):
        row = self.create()
        row.duration, row.requirements, row.frames = 4, PLAN["requirements"], [{"id": 0}]
        result = report(row.frames)
        result["summary"] = ""
        with self.assertRaises(ReviewError):
            pipeline.validate_report(result, row)
        result = report(row.frames)
        result["shots"][0].update(state="issue", suggestion="")
        with self.assertRaises(ReviewError):
            pipeline.validate_report(result, row)

    def test_list_reads_only_summary_columns_and_detail_keeps_checkpoints_private(self):
        row = self.create()
        row.transcript = TRANSCRIPT
        row.proposal = {
            "segments": [{"start": 1, "end": 3}],
            "reason": "합성 광고 구간",
            "overview": [
                {"id": 0, "time": 0, "scope": "overview", "file": "runs/x/overview-0.jpg"}
            ],
            "batch_cache": {"plan:synthetic": {"raw": {}, "receipt": {}}},
        }
        row.save()
        with CaptureQueriesContext(connection) as queries:
            listed = self.client.get(self.base).json()["reviews"]
        self.assertEqual([item["id"] for item in listed], [str(row.pk)])
        select = next(q["sql"] for q in queries if "video_reviews_videoreview" in q["sql"])
        for heavy in ("transcript", "proposal", "frames", "result", "receipts", "guideline_text"):
            self.assertNotIn(f'"{heavy}"', select)
        detail = self.client.get(f"{self.base}{row.pk}/").json()["review"]
        self.assertEqual(
            detail["proposal"], {"segments": [{"start": 1, "end": 3}], "reason": "합성 광고 구간"}
        )

    def test_quicktime_files_with_leading_free_space_atoms_reach_media_validation(self):
        for atom in (b"wide", b"free", b"skip"):
            video = SimpleUploadedFile("draft.mov", b"\x00\x00\x00\x08" + atom + b"0" * 24)
            self.assertEqual(self.upload(video=video).status_code, 201, atom)

    def test_unexpected_processing_failure_is_logged_without_private_text(self):
        row = self.create()
        with (
            patch("video_reviews.media.probe", side_effect=KeyError("private-brief-text")),
            self.assertLogs("video_reviews.pipeline", "ERROR") as logs,
        ):
            self.assertTrue(pipeline.run_one())
        output = "\n".join(logs.output)
        self.assertIn(str(row.pk), output)
        self.assertIn("PROCESSING_FAILED", output)
        self.assertIn("KeyError", output)
        self.assertNotIn("private-brief-text", output)
        row.refresh_from_db()
        self.assertEqual((row.status, row.error_code), ("FAILED", "PROCESSING_FAILED"))

    def test_expected_failures_warn_but_billing_faults_alert_operators(self):
        for code, level in [("INVALID_DOCUMENT", "WARNING"), ("AI_QUOTA_EXCEEDED", "ERROR")]:
            row = self.create()
            with (
                patch("video_reviews.media.probe", side_effect=ReviewError(code)),
                self.assertLogs("video_reviews.pipeline", level) as logs,
            ):
                pipeline.run_one()
            self.assertEqual(logs.records[0].levelname, level)
            row.delete()

    def test_more_than_sixty_requirements_report_a_non_retryable_limit(self):
        row = self.create()
        plan = {
            "requirements": [
                {"id": f"R{i}", "quote": GUIDELINE, "requirement": "합성 조건"} for i in range(61)
            ],
            "segments": [],
        }
        row.guideline_text = GUIDELINE
        with self.assertRaisesMessage(ReviewError, "TOO_MANY_REQUIREMENTS"):
            pipeline.validate_plan(plan, row, complete=False)

    def failed(self, code, attempts):
        row = self.create()
        row.status, row.error_code, row.attempts = "FAILED", code, attempts
        row.segments, row.requirements, row.duration = PLAN["segments"], PLAN["requirements"], 4
        row.save()
        return row

    def test_restart_failures_do_not_spend_a_retry_but_other_failures_do(self):
        for code, attempts, action, status, expected in [
            ("WORKER_RESTARTED", 2, "retry", 200, 2),
            ("WORKER_RESTARTED", 0, "retry", 200, 0),
            ("WORKER_RESTARTED", 2, "confirm_segments", 200, 2),
            ("WORKER_INTERRUPTED", 0, "retry", 200, 1),
            ("WORKER_INTERRUPTED", 2, "retry", 409, 2),
            ("MEDIA_PROCESSING_FAILED", 2, "confirm_segments", 409, 2),
        ]:
            row = self.failed(code, attempts)
            response = self.post(row, action=action, segments=PLAN["segments"])
            self.assertEqual(response.status_code, status, (code, attempts, action))
            row.refresh_from_db()
            self.assertEqual(row.attempts, expected, (code, attempts, action))
            self.assertEqual(row.status, "QUEUED_REVIEW" if status == 200 else "FAILED")
            row.delete()

    def test_storage_cap_refuses_new_submissions_until_space_is_freed(self):
        self.addCleanup(cache.delete, USAGE_KEY)
        key = uuid.uuid4()
        with override_settings(VIDEO_REVIEW_STORAGE_LIMIT_BYTES=10_000):
            self.assertEqual(self.upload(key).status_code, 201)
            # Derived clips and images count, not just the uploads recorded in the database.
            stray = Path(self.temp.name) / "stray.bin"
            stray.write_bytes(b"0" * 20_000)
            cache.delete("video-review-usage-refresh")
            pipeline.expire()
            self.assertGreaterEqual(cache.get(USAGE_KEY), 20_000)
            response = self.upload()
            self.assertEqual(
                (response.status_code, response.json()["error"]), (503, "REVIEW_UNAVAILABLE")
            )
            self.assertEqual(VideoReview.objects.count(), 1)
            self.assertEqual(ReviewUsage.objects.get(owner=self.user).submissions, 1)
            # Existing work and replays of a stored submission are unaffected.
            self.assertEqual(self.upload(key).status_code, 200)
            self.assertTrue(self.client.get(self.base).json()["available"])
            stray.unlink()
            cache.delete("video-review-usage-refresh")
            pipeline.expire()
            self.assertEqual(self.upload().status_code, 201)

    def test_uploads_are_counted_before_the_disk_measurement_catches_up(self):
        self.addCleanup(cache.delete, USAGE_KEY)
        cache.delete(USAGE_KEY)
        row = self.create()
        VideoReview.objects.filter(pk=row.pk).update(upload_bytes=9_000)
        with override_settings(VIDEO_REVIEW_STORAGE_LIMIT_BYTES=9_100):
            self.assertEqual(self.upload().status_code, 503)

    def committed_run(self, root, name="frame-0.jpg"):
        run = root / "runs" / str(uuid.uuid4())
        run.mkdir(parents=True)
        (run / name).write_bytes(b"committed")
        return run

    def test_completed_review_removes_superseded_runs_and_keeps_committed_files(self):
        row = self.create()
        root = directory(row.pk)
        saved, stale = self.committed_run(root), self.committed_run(root, "clip-0.mp4")
        row.frames = [
            {
                "id": 0,
                "time": 2,
                "start": 1,
                "end": 3,
                "scope": "ad",
                "file": str((saved / "frame-0.jpg").relative_to(root)),
            }
        ]
        row.guideline_text = GUIDELINE
        row.segments, row.requirements, row.duration = PLAN["segments"], PLAN["requirements"], 4
        row.status = "FAILED"
        row.save()
        self.assertEqual(self.post(row, action="retry").status_code, 200)
        with patch("video_reviews.provider.structured", return_value=(raw_report(row.frames), {})):
            pipeline.run_one()
        row.refresh_from_db()
        self.assertEqual(row.status, "COMPLETED")
        self.assertEqual({path.name for path in (root / "runs").iterdir()}, {saved.name})
        self.assertFalse(stale.exists())
        self.assertEqual((saved / "frame-0.jpg").read_bytes(), b"committed")

    def test_failed_run_discards_partial_output_but_keeps_what_was_committed(self):
        row = self.create()
        root = directory(row.pk)
        stale = self.committed_run(root)
        row.guideline_text = GUIDELINE
        row.segments, row.requirements, row.duration = PLAN["segments"], PLAN["requirements"], 4
        row.status = "QUEUED_REVIEW"
        row.save()

        def partial(review, root, output):
            (output / "frame-0.jpg").write_bytes(b"partial")
            raise ReviewError("MEDIA_PROCESSING_FAILED")

        with patch("video_reviews.media.extract", side_effect=partial):
            self.assertTrue(pipeline.run_one())
        row.refresh_from_db()
        self.assertEqual((row.status, row.error_code), ("FAILED", "MEDIA_PROCESSING_FAILED"))
        # Nothing is committed, so neither the partial run nor the unreferenced old run stays.
        self.assertEqual(list((root / "runs").iterdir()), [])
        self.assertFalse(stale.exists())

    def test_first_phase_keeps_the_overview_run_that_the_plan_depends_on(self):
        row = self.create()
        root = directory(row.pk)
        stale = self.committed_run(root)

        def overview(review, root, output):
            (output / "overview-0.jpg").write_bytes(b"overview")
            return [
                {
                    "id": 0,
                    "time": 0,
                    "scope": "overview",
                    "file": str((output / "overview-0.jpg").relative_to(root)),
                }
            ]

        def structured(prompt, payload, schema, **kwargs):
            value, record = plan_response(prompt, payload, schema, **kwargs)
            if "visual_observations" in value:
                value["visual_observations"] = [{"frame_id": 0, "related": False}]
            return value, record

        with (
            patch("video_reviews.media.overview", side_effect=overview),
            patch("video_reviews.media.probe", return_value=4),
            patch("video_reviews.media.document", return_value=GUIDELINE),
            patch("video_reviews.media.audio"),
            patch("video_reviews.provider.transcribe", return_value=(TRANSCRIPT, {})),
            patch("video_reviews.provider.structured", side_effect=structured),
        ):
            self.assertTrue(pipeline.run_one())
        row.refresh_from_db()
        self.assertEqual(row.status, "AWAITING_SEGMENT")
        kept = Path(row.proposal["overview"][0]["file"]).parts[1]
        self.assertEqual([path.name for path in (root / "runs").iterdir()], [kept])
        self.assertFalse(stale.exists())

    def test_heartbeat_that_cannot_start_fails_the_review_instead_of_leaving_it_leased(self):
        row = self.create()
        with (
            patch(
                "video_reviews.pipeline.Heartbeat.start",
                side_effect=RuntimeError("can't start new thread"),
            ),
            self.assertLogs("video_reviews.pipeline", "ERROR"),
        ):
            self.assertTrue(pipeline.run_one())
        row.refresh_from_db()
        self.assertEqual((row.status, row.error_code), ("FAILED", "PROCESSING_FAILED"))
        self.assertIsNone(row.lease_token)
        self.assertEqual(pipeline.held, {})

    def test_a_stale_worker_cannot_prune_a_newer_run(self):
        row = self.create()
        root = directory(row.pk)
        claimed = pipeline.claim()
        VideoReview.objects.filter(pk=row.pk).update(
            lease_token=uuid.uuid4(), lease_until=timezone.now() + timedelta(minutes=5)
        )
        newer = self.committed_run(root)
        pipeline.prune_runs(claimed, keep_current=False)
        self.assertTrue(newer.exists())


@override_settings(
    VIDEO_REVIEW_ENABLED=True,
    VIDEO_REVIEW_OPENAI_API_KEY="test-key",
    VIDEO_REVIEW_TRANSCRIPTION_MODEL="whisper-1",
    VIDEO_REVIEW_STORAGE_LIMIT_BYTES=1024,
)
class ConfigurationTests(SimpleTestCase):
    def test_enabled_release_requires_provider_tools_and_writable_storage(self):
        from .checks import review_configuration

        with (
            tempfile.TemporaryDirectory() as root,
            override_settings(VIDEO_REVIEW_ROOT=root),
            patch("video_reviews.checks.shutil.which", return_value="/usr/bin/tool"),
        ):
            self.assertEqual(review_configuration(None), [])
            with override_settings(VIDEO_REVIEW_ENABLED=False, VIDEO_REVIEW_OPENAI_API_KEY=""):
                self.assertEqual(review_configuration(None), [])
            with (
                override_settings(
                    VIDEO_REVIEW_OPENAI_API_KEY="",
                    VIDEO_REVIEW_TRANSCRIPTION_MODEL="unsupported",
                    VIDEO_REVIEW_STORAGE_LIMIT_BYTES=0,
                ),
                patch("video_reviews.checks.shutil.which", return_value=None),
            ):
                self.assertEqual(
                    {error.id for error in review_configuration(None)},
                    {
                        "video_reviews.E001",
                        "video_reviews.E002",
                        "video_reviews.E003",
                        "video_reviews.E004",
                    },
                )
        with override_settings(VIDEO_REVIEW_ROOT="/nonexistent/review-storage"):
            self.assertIn("video_reviews.E004", {error.id for error in review_configuration(None)})


class ProviderTests(SimpleTestCase):
    def test_requested_language_and_empty_speech_are_preserved_without_invented_timestamps(self):
        with tempfile.TemporaryDirectory() as root:
            audio = Path(root) / "audio.mp3"
            audio.touch()
            with patch(
                "video_reviews.provider.post",
                return_value=({"segments": [], "text": "", "language": "korean"}, "synthetic"),
            ) as post:
                rows, receipt = provider.transcribe(audio, language="ko")
                self.assertEqual(rows, [])
                self.assertEqual(post.call_args.kwargs["data"]["language"], "ko")
                self.assertEqual(receipt["detected_language"], "korean")
                provider.transcribe(audio)
                self.assertNotIn("language", post.call_args.kwargs["data"])
            with patch(
                "video_reviews.provider.post",
                return_value=({"segments": [], "text": "음성이 있으나 시각 누락"}, "synthetic"),
            ):
                with self.assertRaisesMessage(ReviewError, "INVALID_TRANSCRIPT"):
                    provider.transcribe(audio)

    @override_settings(VIDEO_REVIEW_OPENAI_API_KEY="synthetic-review-key")
    def test_billing_limits_are_distinct_from_temporary_rate_limits(self):
        for code, expected in [
            ("project_spend_limit_exceeded", "AI_QUOTA_EXCEEDED"),
            ("insufficient_quota", "AI_QUOTA_EXCEEDED"),
            ("rate_limit_exceeded", "AI_RATE_LIMIT"),
        ]:
            with patch("video_reviews.provider.requests.post") as post:
                response = post.return_value.__enter__.return_value
                response.status_code = 429
                response.iter_content.return_value = [
                    json.dumps({"error": {"code": code}}).encode()
                ]
                with self.assertRaisesMessage(ReviewError, expected):
                    provider.post("responses", json={})
                self.assertEqual(
                    post.call_args.kwargs["headers"]["Authorization"], "Bearer synthetic-review-key"
                )

    @override_settings(VIDEO_REVIEW_TRANSCRIPTION_MODEL="gpt-4o-mini-transcribe")
    def test_timestamp_incompatible_model_is_rejected_before_billing(self):
        with patch("video_reviews.provider.post") as post:
            with self.assertRaisesMessage(ReviewError, "AI_CONFIGURATION_ERROR"):
                provider.transcribe(Path("not-opened.mp3"))
        post.assert_not_called()

    @override_settings(VIDEO_REVIEW_MODEL="gpt-4.1")
    def test_legacy_model_override_omits_unsupported_reasoning_option(self):
        self.assertEqual(provider.request_options(), {})

    @override_settings(VIDEO_REVIEW_TRANSCRIPTION_MODEL="whisper-1")
    def test_blank_or_out_of_order_transcript_is_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            audio = Path(root) / "audio.mp3"
            audio.touch()
            for rows in [
                [{"start": 0, "end": 1, "text": " "}],
                [{"start": 2, "end": 3, "text": "나중"}, {"start": 0, "end": 1, "text": "이전"}],
            ]:
                with (
                    patch(
                        "video_reviews.provider.post",
                        return_value=({"segments": rows}, "synthetic"),
                    ),
                    self.assertRaisesMessage(ReviewError, "INVALID_TRANSCRIPT"),
                ):
                    provider.transcribe(audio)

    @override_settings(VIDEO_REVIEW_OPENAI_API_KEY="synthetic", VIDEO_REVIEW_MODEL="gpt-6-luna")
    def test_provider_contract_is_strict_private_and_refusal_fails(self):
        response = {
            "status": "completed",
            "model": "synthetic",
            "output": [
                {
                    "type": "message",
                    "content": [{"type": "output_text", "text": json.dumps(RAW_PLAN)}],
                }
            ],
        }
        with patch(
            "video_reviews.provider.post", return_value=(response, "request-synthetic")
        ) as post:
            value, receipt = provider.structured(
                "합성 지시", {"guideline": GUIDELINE}, provider.PLAN
            )
        self.assertEqual(value, RAW_PLAN)
        self.assertEqual(receipt["request_id"], "request-synthetic")
        payload = post.call_args.kwargs["json"]
        self.assertEqual(payload["model"], "gpt-6-luna")
        self.assertEqual(payload["reasoning"], {"effort": "low"})
        self.assertFalse(payload["store"])
        self.assertTrue(payload["text"]["format"]["strict"])
        with tempfile.TemporaryDirectory() as root, override_settings(VIDEO_REVIEW_ROOT=root):
            ident = uuid.uuid4()
            folder = Path(root) / str(ident)
            folder.mkdir()
            (folder / "early.jpg").write_bytes(b"early")
            (folder / "late.jpg").write_bytes(b"late")
            review = SimpleNamespace(
                id=ident,
                frames=[
                    {"id": 0, "time": 20, "scope": "ad", "file": "late.jpg"},
                    {"id": 99, "time": 0.1, "scope": "ad", "file": "early.jpg"},
                ],
            )
            with patch("video_reviews.provider.post", return_value=(response, "synthetic")) as call:
                provider.structured("", {}, provider.PLAN, review=review)
            labels = [
                r["text"]
                for r in call.call_args.kwargs["json"]["input"][0]["content"]
                if r["type"] == "input_text"
            ]
            self.assertIn("frame_id=99", labels[1])
            self.assertIn("frame_id=0;", labels[2])
        response["output"][0]["content"] = [{"type": "refusal", "refusal": "synthetic"}]
        with (
            patch("video_reviews.provider.post", return_value=(response, "synthetic")),
            self.assertRaises(ReviewError),
        ):
            provider.structured("", {}, provider.PLAN)


class QueueConcurrencyTests(TransactionTestCase):
    def test_two_workers_cannot_claim_the_same_review(self):
        user = get_user_model().objects.create_user(username="review-concurrent")
        row = VideoReview.objects.create(
            owner=user,
            side="creator",
            client_key=uuid.uuid4(),
            title="동시 선점 검수",
            guideline_name="guide.txt",
            video_name="video.mp4",
            guideline_suffix=".txt",
            video_suffix=".mp4",
            consented_at=timezone.now(),
            expires_at=timezone.now() + timedelta(days=7),
        )
        barrier = Barrier(2)

        def claim():
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                claimed = pipeline.claim()
                return claimed.pk if claimed else None
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda _: claim(), range(2)))
        self.assertCountEqual(results, [row.pk, None])


@override_settings(
    VIDEO_REVIEW_ENABLED=True, VIDEO_REVIEW_OPENAI_API_KEY="synthetic-not-a-real-key"
)
class QueueShutdownTests(TransactionTestCase):
    def setUp(self):
        worker.reset()
        self.addCleanup(worker.reset)
        self.addCleanup(pipeline.held.clear)
        self.user = get_user_model().objects.create_user(username="review-shutdown")

    def review(self):
        return VideoReview.objects.create(
            owner=self.user,
            side="creator",
            client_key=uuid.uuid4(),
            title="종료 검수",
            guideline_name="guide.txt",
            video_name="video.mp4",
            guideline_suffix=".txt",
            video_suffix=".mp4",
            consented_at=timezone.now(),
            expires_at=timezone.now() + timedelta(days=7),
        )

    def test_stop_fails_the_review_in_flight_at_once_without_spending_a_retry(self):
        row, other = self.review(), self.review()
        entered, proceed = Event(), Event()

        def blocked(review):
            entered.set()
            proceed.wait(10)
            pipeline.checkpoint(review, status="REVIEWING")

        def work():
            close_old_connections()
            try:
                with patch("video_reviews.pipeline.process", side_effect=blocked):
                    pipeline.run_one()
            finally:
                connections.close_all()

        thread = Thread(target=work)
        thread.start()
        self.assertTrue(entered.wait(10))
        worker.stop()
        worker.wait_released()
        row.refresh_from_db()
        self.assertEqual(
            (row.status, row.error_code, row.attempts), ("FAILED", "WORKER_RESTARTED", 0)
        )
        self.assertIsNone(row.lease_token)
        self.assertIsNone(row.lease_until)
        # A stopping worker claims nothing, even with queued work waiting.
        self.assertFalse(pipeline.run_one())
        other.refresh_from_db()
        self.assertEqual(other.status, "QUEUED")
        # The interrupted worker's late write loses the lease and cannot undo the release.
        proceed.set()
        thread.join(10)
        row.refresh_from_db()
        self.assertEqual((row.status, row.error_code), ("FAILED", "WORKER_RESTARTED"))
        self.assertEqual(pipeline.held, {})

    def test_stop_between_claim_and_start_fails_the_review_before_any_work(self):
        row = self.review()
        real_claim = pipeline.claim

        def claim_then_stop():
            claimed = real_claim()
            pipeline.stopping.set()
            return claimed

        with (
            patch("video_reviews.pipeline.claim", side_effect=claim_then_stop),
            patch("video_reviews.pipeline.process") as process,
        ):
            pipeline.run_one()
        process.assert_not_called()
        row.refresh_from_db()
        self.assertEqual((row.status, row.error_code), ("FAILED", "WORKER_RESTARTED"))

    def test_heartbeat_extends_a_long_stage_and_cannot_revive_a_lost_lease(self):
        row = self.review()
        claimed = pipeline.claim()
        soon = timezone.now() + timedelta(seconds=30)
        VideoReview.objects.filter(pk=row.pk).update(lease_until=soon)
        beat = pipeline.Heartbeat(claimed, interval=0.05)
        beat.start()
        try:
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                row.refresh_from_db()
                if row.lease_until > soon + timedelta(minutes=1):
                    break
                time.sleep(0.05)
            self.assertGreater(row.lease_until, soon + timedelta(minutes=1))
        finally:
            VideoReview.objects.filter(pk=row.pk).update(
                status="FAILED", lease_token=None, lease_until=None
            )
            beat.join(10)
        self.assertFalse(beat.is_alive())
        VideoReview.objects.filter(pk=row.pk).update(
            lease_token=claimed.lease_token, lease_until=timezone.now() - timedelta(seconds=1)
        )
        self.assertEqual(pipeline.renew(row.pk, claimed.lease_token), 0)

    def test_a_claim_holds_a_short_lease_that_only_the_heartbeat_extends(self):
        self.review()
        claimed = pipeline.claim()
        # A crashed worker must free its review within minutes, not the old forty.
        self.assertLessEqual(claimed.lease_until - timezone.now(), timedelta(minutes=6))

    def test_matching_worker_stops_on_sigterm_and_releases_the_review_in_flight(self):
        row = self.review()
        claimed = pipeline.claim()
        pipeline.held[row.pk] = claimed.lease_token
        cycles = []

        def terminate():
            os.kill(os.getpid(), signal.SIGTERM)

        def finish_cycle():
            cycles.append(1)
            if len(cycles) > 1:
                raise AssertionError("the worker kept running after SIGTERM")

        module = "matching.management.commands.matching_worker."
        previous = signal.getsignal(signal.SIGTERM)
        with ExitStack() as stack:
            for name in [
                "refresh_summaries",
                "housekeeping",
                "expire_research_records",
                "dispatch_slack_alerts",
                "dispatch_security_alerts",
                "refresh_publications",
                "reconcile",
            ]:
                stack.enter_context(patch(module + name))
            stack.enter_context(patch(module + "dispatch_notifications", side_effect=terminate))
            stack.enter_context(patch(module + "completed_cycle", side_effect=finish_cycle))
            stack.enter_context(
                patch(
                    module + "start_video_reviews",
                    return_value=SimpleNamespace(is_alive=lambda: True),
                )
            )
            call_command("matching_worker")
        self.assertEqual(len(cycles), 1)
        self.assertEqual(signal.getsignal(signal.SIGTERM), previous)
        row.refresh_from_db()
        self.assertEqual((row.status, row.error_code), ("FAILED", "WORKER_RESTARTED"))
        self.assertTrue(pipeline.stopping.is_set())


class MediaTests(SimpleTestCase):
    def test_video_without_an_audio_track_can_be_probed_and_cut(self):
        if not shutil.which("ffmpeg"):
            self.skipTest("ffmpeg is installed in the Docker verification image")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            video = root / "video.mp4"
            media.ffmpeg(
                "-f",
                "lavfi",
                "-i",
                "color=c=blue:s=320x180:r=10:d=4",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                video,
            )
            duration = media.probe(video)
            self.assertAlmostEqual(duration, 4, delta=0.3)
            self.assertFalse(media.audio(video, root / "audio.mp3"))
            self.assertFalse((root / "audio.mp3").exists())
            frames = media.extract(
                SimpleNamespace(
                    video_suffix=".mp4", duration=duration, segments=[{"start": 1, "end": 3}]
                ),
                root,
                root,
            )
            self.assertTrue(frames)
            self.assertAlmostEqual(media.probe(root / "clip-0.mp4"), 2, delta=0.3)

    def test_docx_rejects_encoded_dtd_and_deeply_nested_markup(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "guide.docx"
            for xml in [
                (
                    '<?xml version="1.0" encoding="UTF-16"?>'
                    '<!DOCTYPE x [<!ENTITY x "내용">]><x>&x;</x>'
                ).encode("utf-16"),
                ("<x>" * 80 + "내용" + "</x>" * 80).encode(),
            ]:
                with zipfile.ZipFile(path, "w") as archive:
                    archive.writestr("word/document.xml", xml)
                with self.assertRaisesMessage(ReviewError, "INVALID_DOCUMENT"):
                    media.document(path)

    def test_decoder_output_and_execution_time_are_bounded(self):
        for code, timeout in [
            ("print('x' * (2 * 1024**2))", 10),
            ("import time; time.sleep(10)", 0.1),
        ]:
            with self.assertRaisesMessage(ReviewError, "MEDIA_PROCESSING_FAILED"):
                media.run([sys.executable, "-c", code], timeout=timeout)

    def test_decoders_do_not_inherit_service_credentials(self):
        with patch.dict(
            os.environ,
            {
                "DJANGO_SECRET_KEY": "synthetic-secret",
                "VIDEO_REVIEW_OPENAI_API_KEY": "synthetic-key",
            },
        ):
            inherited = media.run(["env"]).stdout.decode()
        self.assertIn("PATH=", inherited)
        self.assertNotIn("synthetic-secret", inherited)
        self.assertNotIn("synthetic-key", inherited)

    def test_decoders_run_at_a_lower_priority_than_the_worker(self):
        niceness = int(
            media.run([sys.executable, "-c", "import os; print(os.nice(0))"]).stdout.decode()
        )
        self.assertEqual(niceness, min(19, os.nice(0) + 10))

    def test_webm_without_container_duration_has_a_specific_error(self):
        if not shutil.which("ffmpeg"):
            self.skipTest("ffmpeg is installed in the Docker verification image")
        with tempfile.TemporaryDirectory() as root:
            video = Path(root) / "streamed.webm"
            with video.open("wb") as target:
                # A non-seekable muxer cannot write the Duration element.
                subprocess.run(
                    [
                        *("ffmpeg", "-nostdin", "-loglevel", "error"),
                        *("-f", "lavfi", "-i", "testsrc=d=2:s=160x90:r=10"),
                        *("-f", "lavfi", "-i", "sine=d=2"),
                        *("-c:v", "libvpx", "-c:a", "libvorbis", "-f", "webm", "pipe:1"),
                    ],
                    stdout=target,
                    check=True,
                )
            with self.assertRaisesMessage(ReviewError, "VIDEO_DURATION_UNKNOWN"):
                media.probe(video)

    def test_text_and_docx_require_readable_bounded_text(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "guide.txt"
            path.write_text(GUIDELINE)
            self.assertEqual(media.document(path), GUIDELINE)
            path.write_text("가" * 30001)
            with self.assertRaises(ReviewError):
                media.document(path)
            path = Path(root) / "guide.docx"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr(
                    "word/document.xml",
                    f'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:p><w:r><w:t>{GUIDELINE}</w:t></w:r></w:p></w:document>',
                )
            self.assertEqual(media.document(path), GUIDELINE)

    def test_real_media_extracts_timed_audio_clip_scene_frames_and_context(self):
        if not shutil.which("ffmpeg"):
            self.skipTest("ffmpeg is installed in the Docker verification image")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            video = root / "video.mp4"
            media.ffmpeg(
                "-f",
                "lavfi",
                "-i",
                "color=c=red:s=320x180:r=10:d=2[r];color=c=blue:s=320x180:r=10:d=2[b];[r][b]concat=n=2:v=1:a=0",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=440:duration=4",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-shortest",
                video,
            )
            duration = media.probe(video)
            self.assertAlmostEqual(duration, 4, delta=0.3)
            media.audio(video, root / "audio.mp3")
            self.assertGreater((root / "audio.mp3").stat().st_size, 1000)
            output = root / "runs" / str(uuid.uuid4())
            output.mkdir(parents=True)
            frames = media.extract(
                SimpleNamespace(
                    video_suffix=".mp4", duration=duration, segments=[{"start": 1, "end": 3}]
                ),
                root,
                output,
            )
            ad = [f for f in frames if f["scope"] == "ad"]
            self.assertGreaterEqual(len(ad), 2)
            self.assertTrue(all(1 <= f["time"] <= 3 for f in ad))
            self.assertTrue(any(f["scope"] == "context" for f in frames))
            self.assertTrue(all((root / f["file"]).is_file() for f in frames))
            self.assertFalse((root / "clip-0.mp4").exists())
            self.assertAlmostEqual(media.probe(output / "clip-0.mp4"), 2, delta=0.3)
