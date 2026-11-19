import shutil
import subprocess
import tempfile
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from threading import Barrier
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import close_old_connections, connection, connections
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from . import media, pipeline, quotas, reevaluation, spend
from .errors import ReviewError
from .models import ReviewAction, ReviewSpend, VideoReview

LUNA_USAGE = {
    "input_tokens": 12000,
    "input_tokens_details": {"cached_tokens": 2000, "cache_write_tokens": 4000},
    "output_tokens": 1000,
}


def make_review(owner=None, guest_key=None, **values):
    return VideoReview.objects.create(
        owner=owner,
        guest_key=guest_key,
        side="creator",
        client_key=uuid.uuid4(),
        title="후속 검수",
        guideline_name="guide.txt",
        video_name="video.mp4",
        guideline_suffix=".txt",
        video_suffix=".mp4",
        consented_at=timezone.now(),
        expires_at=timezone.now() + timedelta(days=7),
        **values,
    )


class PriceTests(SimpleTestCase):
    def test_usage_cost_prices_cache_reads_and_writes_separately(self):
        # 6,000 ordinary × 0.10 + 2,000 cached × 0.01 + 4,000 written × 0.125 + 1,000 out × 0.50
        self.assertEqual(spend.usage_cost("gpt-6-luna", LUNA_USAGE), Decimal("0.001620"))
        self.assertEqual(spend.usage_cost("gpt-6-luna-2026-09-01", LUNA_USAGE), Decimal("0.001620"))

    def test_long_context_doubles_input_and_raises_output(self):
        short = spend.tokens_cost("gpt-6-luna", ordinary=272000, output=1000)
        long = spend.tokens_cost("gpt-6-luna", ordinary=272001, output=1000)
        self.assertEqual(short, Decimal("0.027700"))
        self.assertEqual(long, Decimal("0.055150"))

    def test_estimate_is_not_below_actual_for_a_full_response(self):
        estimate = spend.estimate("gpt-6-luna", text_chars=10000, images=4, max_output=1000)
        self.assertGreater(estimate, spend.usage_cost("gpt-6-luna", LUNA_USAGE))

    def test_unknown_model_and_malformed_usage_are_not_guessed(self):
        self.assertIsNone(spend.estimate("gpt-4.1", text_chars=1, images=0, max_output=1))
        self.assertIsNone(spend.usage_cost("gpt-4.1", LUNA_USAGE))
        self.assertIsNone(spend.usage_cost("gpt-6-luna", {"input_tokens": 1}))
        self.assertIsNone(
            spend.usage_cost(
                "gpt-6-luna",
                {
                    "input_tokens": 1,
                    "input_tokens_details": {"cached_tokens": 5},
                    "output_tokens": 0,
                },
            )
        )


class SpendRecordTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="spend-owner")
        self.review = make_review(owner=self.user)

    def test_large_amounts_are_recorded_without_blocking(self):
        for _ in range(3):
            spend.reserve(self.review, "agent", "gpt-6-luna", "9.99")
        self.assertEqual(spend.spent(ReviewSpend.objects.all()), Decimal("29.97"))

    def test_charge_releases_only_unbilled_failures(self):
        for code, status in (("AI_RATE_LIMIT", "RELEASED"), ("INVALID_AI_RESULT", "SETTLED")):
            with self.assertRaises(ReviewError):
                with spend.charge(self.review, "agent", "gpt-6-luna", "0.01") as row:
                    raise ReviewError(code)
            row.refresh_from_db()
            self.assertEqual(row.status, status)
        with self.assertRaises(RuntimeError):
            with spend.charge(self.review, "agent", "gpt-6-luna", "0.01") as row:
                raise RuntimeError
        row.refresh_from_db()
        self.assertEqual((row.status, row.actual_usd), ("SETTLED", Decimal("0.01")))
        self.assertEqual(spend.spent(ReviewSpend.objects.all()), Decimal("0.02"))

    @override_settings(VIDEO_REVIEW_MODEL="gpt-6-luna")
    def test_structured_records_actual_usage(self):
        with patch(
            "video_reviews.provider.structured",
            return_value=(
                {"ok": True},
                {"model": "gpt-6-luna", "request_id": "r1", "usage": LUNA_USAGE},
            ),
        ) as call:
            value, record = spend.structured(
                self.review, "agent", "지시", {"a": 1}, {"type": "object"}
            )
        self.assertEqual(value, {"ok": True})
        self.assertEqual(record["usd"], "0.001620")
        self.assertEqual(call.call_args.kwargs["max_output_tokens"], 8000)
        row = ReviewSpend.objects.get()
        self.assertEqual(
            (row.status, row.actual_usd, row.request_id), ("SETTLED", Decimal("0.001620"), "r1")
        )

    @override_settings(VIDEO_REVIEW_MODEL="gpt-4.1")
    def test_unpriced_model_is_recorded_without_amount(self):
        with patch(
            "video_reviews.provider.structured",
            return_value=({}, {"model": "gpt-4.1", "request_id": "r2", "usage": LUNA_USAGE}),
        ):
            _, record = spend.structured(self.review, "agent", "", {}, {"type": "object"})
        self.assertIsNone(record["usd"])
        row = ReviewSpend.objects.get()
        self.assertEqual((row.status, row.reserved_usd, row.actual_usd), ("SETTLED", None, None))

    def test_old_ledger_rows_are_purged(self):
        row = spend.reserve(self.review, "agent", "gpt-6-luna", "0.01")
        action = quotas.admit(self.review, ReviewAction.Kind.QUESTION)
        old = timezone.now() - timedelta(days=31)
        ReviewSpend.objects.filter(pk=row.pk).update(created_at=old)
        ReviewAction.objects.filter(pk=action.pk).update(created_at=old)
        pipeline.expire()
        self.assertFalse(ReviewSpend.objects.exists() or ReviewAction.objects.exists())


QUESTION, REEVALUATION = ReviewAction.Kind.QUESTION, ReviewAction.Kind.REEVALUATION


@override_settings(
    VIDEO_REVIEW_QUESTIONS_PER_REVIEW=3,
    VIDEO_REVIEW_QUESTIONS_PER_ACCOUNT_DAY=5,
    VIDEO_REVIEW_QUESTIONS_PER_GUEST_DAY=2,
    VIDEO_REVIEW_QUESTIONS_SERVICE_DAY=8,
    VIDEO_REVIEW_REEVALUATIONS_PER_REVIEW=2,
    VIDEO_REVIEW_REEVALUATIONS_SERVICE_DAY=3,
)
class QuotaTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="quota-owner")

    def assertLimited(self, review, kind):
        with self.assertRaises(ReviewError) as caught:
            quotas.admit(review, kind)
        self.assertEqual(
            caught.exception.code, "QUESTION_LIMIT" if kind == QUESTION else "REEVALUATION_LIMIT"
        )

    def test_question_limits_per_review_account_guest_and_service(self):
        first, second = make_review(owner=self.user), make_review(owner=self.user)
        for _ in range(3):
            quotas.admit(first, QUESTION)
        self.assertLimited(first, QUESTION)
        self.assertEqual(quotas.remaining(second, QUESTION), 2)
        quotas.admit(second, QUESTION)
        quotas.admit(second, QUESTION)
        self.assertLimited(second, QUESTION)
        guest = make_review(guest_key=uuid.uuid4())
        quotas.admit(guest, QUESTION)
        quotas.admit(make_review(guest_key=guest.guest_key), QUESTION)
        self.assertLimited(make_review(guest_key=guest.guest_key), QUESTION)
        quotas.admit(make_review(guest_key=uuid.uuid4()), QUESTION)
        self.assertLimited(make_review(guest_key=uuid.uuid4()), QUESTION)
        self.assertEqual(ReviewAction.objects.filter(kind=QUESTION).count(), 8)

    def test_reevaluations_are_counted_separately(self):
        review = make_review(owner=self.user)
        for _ in range(3):
            quotas.admit(review, QUESTION)
        quotas.admit(review, REEVALUATION)
        quotas.admit(review, REEVALUATION)
        self.assertLimited(review, REEVALUATION)
        quotas.admit(make_review(owner=self.user), REEVALUATION)
        self.assertLimited(make_review(owner=self.user), REEVALUATION)

    def test_yesterday_and_deleted_reviews(self):
        review = make_review(owner=self.user)
        for _ in range(3):
            quotas.admit(review, QUESTION)
        ReviewAction.objects.update(created_at=quotas.day_start() - timedelta(seconds=1))
        self.assertLimited(review, QUESTION)
        other = make_review(owner=self.user)
        for _ in range(3):
            quotas.admit(other, QUESTION)
        other_id = other.pk
        other.delete()
        self.assertEqual(ReviewAction.objects.filter(review_id=other_id).count(), 3)
        quotas.admit(make_review(owner=self.user), QUESTION)
        quotas.admit(make_review(owner=self.user), QUESTION)
        self.assertLimited(make_review(owner=self.user), QUESTION)


@override_settings(VIDEO_REVIEW_QUESTIONS_SERVICE_DAY=3)
class QuotaConcurrencyTests(TransactionTestCase):
    def test_parallel_questions_cannot_exceed_the_service_limit(self):
        reviews = [make_review(guest_key=uuid.uuid4()) for _ in range(6)]
        barrier = Barrier(len(reviews))

        def attempt(review):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                quotas.admit(review, QUESTION)
                return True
            except ReviewError:
                return False
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(reviews)) as executor:
            results = list(executor.map(attempt, reviews))
        self.assertEqual(results.count(True), 3)
        self.assertEqual(ReviewAction.objects.count(), 3)


REQUIREMENTS = [
    {"id": "R1", "quote": "유료광고임을 표시하세요.", "requirement": "유료광고 고지"},
    {"id": "R2", "quote": "효과를 과장하지 마세요.", "requirement": "효과 과장 금지"},
]
FRAMES = [
    {"id": 0, "time": 1.0, "scope": "ad", "file": "f0.jpg"},
    {"id": 1, "time": 2.0, "scope": "ad", "file": "f1.jpg"},
    {"id": 2, "time": 9.0, "scope": "context", "file": "f2.jpg"},
]


def finding(state, frame_ids, suggestion=""):
    return {
        "state": state,
        "assessment": "합성 판단",
        "evidence_kind": "observed",
        "transcript_indices": [0],
        "frame_ids": frame_ids,
        "suggestion": suggestion,
    }


def stored(requirement_id, state, frame_ids):
    return {
        "requirement_id": requirement_id,
        "state": state,
        "evidence_kind": "observed",
        "transcript_indices": [0],
        "frame_ids": frame_ids,
        "observed_evidence": [],
        "suggestion": "고지를 추가하세요." if state == "issue" else "",
        "evidence": "이전 판단",
        "start": 0,
        "end": 2,
    }


@override_settings(VIDEO_REVIEW_MODEL="gpt-6-luna")
class ReevaluationTests(TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        settings_override = override_settings(VIDEO_REVIEW_ROOT=self.root)
        settings_override.enable()
        self.addCleanup(settings_override.disable)
        self.user = get_user_model().objects.create_user(username="reevaluate-owner")
        self.review = make_review(
            owner=self.user,
            status="COMPLETED",
            duration=10.0,
            guideline_text="유료광고임을 표시하세요. 효과를 과장하지 마세요.",
            requirements=REQUIREMENTS,
            transcript=[{"start": 0, "end": 2, "text": "유료광고 포함"}],
            segments=[{"start": 0.5, "end": 3.0}],
            frames=FRAMES,
            result={
                "summary": "합성",
                "checklist": [stored("R1", "issue", [1]), stored("R2", "met", [0])],
                "shots": [],
                "checks": [],
                "human_review_required": True,
            },
        )
        folder = Path(self.root) / str(self.review.pk)
        folder.mkdir()
        for frame in FRAMES:
            (folder / frame["file"]).write_bytes(b"jpeg")

    def respond(self, checklist):
        return patch(
            "video_reviews.provider.structured",
            return_value=(
                {"checklist": checklist},
                {"model": "gpt-6-luna", "request_id": "re-1", "usage": LUNA_USAGE},
            ),
        )

    def test_reevaluation_replaces_only_the_requested_item_and_keeps_history(self):
        with self.respond({"R1": finding("met", [1])}) as call:
            row = reevaluation.reevaluate(
                self.review, ["R1"], reason="2초 장면에 고지가 보입니다", actor="user:1", scope="Q1"
            )
        args, kwargs = call.call_args
        self.assertEqual([f["id"] for f in kwargs["frames"]], [1])
        self.assertEqual(list(args[2]["properties"]["checklist"]["properties"]), ["R1"])
        self.assertEqual(args[1]["requirements"], [REQUIREMENTS[0]])
        r1, r2 = row.result["checklist"]
        self.assertEqual((r1["state"], r2["state"]), ("met", "met"))
        self.assertEqual(r1["revision_id"], row.revisions[0]["id"])
        self.assertNotIn("revision_id", r2)
        self.assertTrue(row.result["human_review_required"])
        history = row.revisions[0]
        self.assertEqual(history["before"][0]["state"], "issue")
        self.assertEqual(history["after"][0]["state"], "met")
        self.assertEqual((history["actor"], history["receipt"]["usd"]), ("user:1", "0.001620"))
        spent = ReviewSpend.objects.get()
        self.assertEqual(
            (spent.feature, spent.scope, spent.status), ("reevaluate", "Q1", "SETTLED")
        )

    def test_without_cited_frames_it_samples_the_review(self):
        self.review.result["checklist"][0]["frame_ids"] = []
        self.review.save()
        with self.respond({"R1": finding("issue", [2], "고지를 추가하세요.")}) as call:
            reevaluation.reevaluate(self.review, ["R1"], reason="확인", actor="user:1")
        self.assertEqual([f["id"] for f in call.call_args.kwargs["frames"]], [0, 1, 2])

    def test_invalid_requests_spend_nothing(self):
        cases = [
            (["R9"], {}, "INVALID_REQUIREMENT"),
            (["R1", "R1"], {}, "INVALID_REQUIREMENT"),
            (["R1"], {"reason": " "}, "REASON_REQUIRED"),
            (["R1"], {"frame_ids": [7]}, "INVALID_EVIDENCE_REFERENCE"),
            (["R1"], {"frame_ids": []}, "INVALID_EVIDENCE_REFERENCE"),
        ]
        for ids, extra, code in cases:
            with self.subTest(code=code, ids=ids), self.assertRaises(ReviewError) as caught:
                reevaluation.reevaluate(
                    self.review, ids, **{"reason": "확인", "actor": "user:1", **extra}
                )
            self.assertEqual(caught.exception.code, code)
        (Path(self.root) / str(self.review.pk) / "f1.jpg").unlink()
        with self.assertRaises(ReviewError) as caught:
            reevaluation.reevaluate(self.review, ["R1"], reason="확인", actor="user:1")
        self.assertEqual(caught.exception.code, "FILES_EXPIRED")
        self.review.status = "FAILED"
        with self.assertRaises(ReviewError) as caught:
            reevaluation.reevaluate(self.review, ["R1"], reason="확인", actor="user:1")
        self.assertEqual(caught.exception.code, "REVIEW_NOT_COMPLETED")
        self.assertFalse(ReviewSpend.objects.exists() or ReviewAction.objects.exists())

    def test_ungrounded_or_incomplete_answers_are_rejected_but_charged(self):
        for checklist, code in (
            ({"R1": finding("met", [2])}, "INVALID_EVIDENCE_REFERENCE"),
            ({"R1": finding("issue", [1], "")}, "INVALID_AI_RESULT"),
        ):
            with (
                self.subTest(code=code),
                self.respond(checklist),
                self.assertRaises(ReviewError) as caught,
            ):
                reevaluation.reevaluate(self.review, ["R1"], reason="확인", actor="user:1")
            self.assertEqual(caught.exception.code, code)
        self.review.refresh_from_db()
        self.assertEqual(self.review.revisions, [])
        self.assertEqual(self.review.result["checklist"][0]["state"], "issue")
        self.assertEqual(ReviewSpend.objects.filter(status="SETTLED").count(), 2)
        self.assertEqual(ReviewAction.objects.filter(kind=REEVALUATION).count(), 2)

    @override_settings(VIDEO_REVIEW_REEVALUATIONS_PER_REVIEW=1)
    def test_reevaluation_limit_stops_before_the_provider(self):
        with self.respond({"R1": finding("met", [1])}) as call:
            reevaluation.reevaluate(self.review, ["R1"], reason="확인", actor="user:1")
            self.review.refresh_from_db()
            with self.assertRaises(ReviewError) as caught:
                reevaluation.reevaluate(self.review, ["R1"], reason="다시", actor="user:1")
        self.assertEqual(caught.exception.code, "REEVALUATION_LIMIT")
        self.assertEqual(call.call_count, 1)
        self.assertEqual(len(self.review.revisions), 1)

    def test_old_rows_without_new_columns_still_insert(self):
        with connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO video_reviews_videoreview (id, side, client_key, title, guideline_name,"
                " video_name, guideline_suffix, video_suffix, upload_bytes, category, status,"
                " guideline_text, requirements, transcript, proposal, segments, frames, result,"
                " receipts, error_code, attempts, consented_at, expires_at, created_at, updated_at)"
                " VALUES (%s, 'creator', %s, 't', 'g', 'v', '.txt', '.mp4', 0, 'general', 'QUEUED',"
                " '', '[]', '[]', '{}', '[]', '[]', '{}', '{}', '', 0, now(), now(), now(), now())",
                [uuid.uuid4(), uuid.uuid4()],
            )
        row = VideoReview.objects.latest("created_at")
        self.assertEqual((row.media, row.revisions), ({}, []))


@skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg is required")
class TimingTests(SimpleTestCase):
    def render(self, folder, name, *args):
        path = Path(folder) / name
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", *args, "-t", "1", str(path)],
            check=True,
        )
        return path

    def test_frame_rate_and_timecode(self):
        with tempfile.TemporaryDirectory() as folder:
            plain = self.render(folder, "plain.mp4", "testsrc=s=160x90:r=25")
            ntsc = self.render(
                folder, "ntsc.mov", "testsrc=s=160x90:r=30000/1001", "-timecode", "01:00:00;00"
            )
            self.assertEqual(
                media.timing(plain),
                {
                    "fps": "25/1",
                    "variable": False,
                    "width": 160,
                    "height": 90,
                    "start_timecode": "",
                    "drop_frame": False,
                },
            )
            self.assertEqual(
                media.timing(ntsc),
                {
                    "fps": "30000/1001",
                    "variable": False,
                    "width": 160,
                    "height": 90,
                    "start_timecode": "01:00:00;00",
                    "drop_frame": True,
                },
            )

    def test_unreadable_timing_does_not_stop_the_review(self):
        with tempfile.TemporaryDirectory() as folder:
            broken = Path(folder) / "broken.mp4"
            broken.write_bytes(b"not a video")
            with self.assertRaises(ReviewError):
                media.timing(broken)

    def test_rate_rejects_invalid_values(self):
        self.assertEqual(media.rate("60000/2002"), "30000/1001")
        for value in ("0/0", "25", "1/0", "9000/1", None):
            self.assertIsNone(media.rate(value))
