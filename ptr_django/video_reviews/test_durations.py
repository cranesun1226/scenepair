import shutil
import subprocess
import tempfile
from pathlib import Path
from unittest import skipUnless
from unittest.mock import patch

from django.test import TestCase, override_settings

from . import durations, exposure
from .errors import ReviewError
from .test_followup import make_review

FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
REQUIREMENTS = [
    {"id": "R1", "quote": "Show 'Paid' at the top for 3 seconds.", "requirement": "고지 3초"},
    {"id": "R2", "quote": "Show the product.", "requirement": "제품 노출"},
]


def row(rid, state, **extra):
    return {
        "requirement_id": rid,
        "state": state,
        "evidence_kind": "observed",
        "transcript_indices": [],
        "frame_ids": [1],
        "observed_evidence": [],
        "suggestion": "" if state == "met" else "확인하세요.",
        "evidence": "대표 이미지로는 지속시간을 알 수 없습니다.\n이미지 F1 (3.000초, ad)",
        "start": 3.0,
        "end": 3.0,
        **extra,
    }


def plan(measure=True, text="Paid", minimum=3.0, start=1.0, end=8.0):
    return {
        "measure": measure,
        "text": text,
        "region": "top",
        "min_seconds": minimum,
        "start": start,
        "end": end,
        "reason": "지속시간 조건",
    }


def measured(visible=3.5):
    return {
        "text": "Paid",
        "region": "top",
        "start": 1.0,
        "end": 8.0,
        "visible_seconds": visible,
        "first_visible": 2.0 if visible else None,
        "last_visible": 2.0 + visible if visible else None,
        "spans": [],
        "method": "초당 10장",
        "usd": "0.0001",
    }


@override_settings(VIDEO_REVIEW_MODEL="gpt-6-luna")
class DurationCheckTests(TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        override = override_settings(VIDEO_REVIEW_ROOT=self.root)
        override.enable()
        self.addCleanup(override.disable)
        self.review = make_review(guest_key=None, duration=12.0, requirements=REQUIREMENTS)

    def result(self, *rows):
        return {"checklist": [*rows], "checks": []}

    def calls(self, *responses):
        responses = list(responses)
        return patch(
            "video_reviews.spend.structured",
            side_effect=lambda *args, **kwargs: (responses.pop(0), {}),
        )

    def test_measured_clause_is_rejudged_with_measurement_evidence(self):
        result = self.result(row("R1", "uncertain"), row("R2", "met"))
        with (
            self.calls(
                {"requirements": {"R1": plan()}},
                {
                    "requirements": {
                        "R1": {"state": "met", "assessment": "3.5초 노출", "suggestion": ""}
                    }
                },
            ) as call,
            patch("video_reviews.exposure.measure", return_value=measured()) as measure,
        ):
            out = durations.check(self.review, result)
        plan_schema = call.call_args_list[0].args[4]
        self.assertEqual(list(plan_schema["properties"]["requirements"]["properties"]), ["R1"])
        self.assertEqual(call.call_args_list[0].args[1], "measure")
        args = measure.call_args
        self.assertEqual(
            (args.args[2], args.args[3], args.args[4], args.args[5]), (0.0, 12.0, "Paid", "top")
        )
        r1 = out["checklist"][0]
        self.assertEqual(r1["state"], "met")
        self.assertIn("노출 측정: 'Paid' 3.5초(2.0~5.5초, 기준 3초", r1["evidence"])
        self.assertIn("이미지 F1", r1["evidence"])
        self.assertEqual(r1["measurement"]["min_seconds"], 3.0)
        self.assertNotIn("usd", r1["measurement"])
        self.assertEqual(
            out["duration_checks"],
            [{"requirement_id": "R1", "visible_seconds": 3.5, "min_seconds": 3.0}],
        )

    def test_short_exposure_cannot_be_met_and_gets_a_suggestion(self):
        result = self.result(
            row("R1", "uncertain", previous_state="issue", comparison="unresolved")
        )
        with (
            self.calls(
                {"requirements": {"R1": plan()}},
                {"requirements": {"R1": {"state": "met", "assessment": "충분", "suggestion": ""}}},
            ),
            patch("video_reviews.exposure.measure", return_value=measured(1.5)),
        ):
            out = durations.check(self.review, result)
        r1 = out["checklist"][0]
        self.assertEqual((r1["state"], r1["comparison"]), ("issue", "unresolved"))
        self.assertEqual(r1["suggestion"], "확인하세요.")

    def test_revision_label_follows_the_new_state(self):
        result = self.result(
            row("R1", "uncertain", previous_state="issue", comparison="unresolved")
        )
        with (
            self.calls(
                {"requirements": {"R1": plan()}},
                {"requirements": {"R1": {"state": "met", "assessment": "충분", "suggestion": ""}}},
            ),
            patch("video_reviews.exposure.measure", return_value=measured(4.0)),
        ):
            out = durations.check(self.review, result)
        self.assertEqual(out["checklist"][0]["comparison"], "resolved")

    def test_no_open_or_measurable_clause_spends_nothing_more(self):
        with self.calls() as call:
            self.assertNotIn(
                "duration_checks",
                durations.check(
                    self.review, self.result(row("R1", "met"), row("R2", "met", carried=True))
                ),
            )
        self.assertEqual(call.call_count, 0)
        result = self.result(row("R1", "uncertain"))
        with (
            self.calls({"requirements": {"R1": plan(measure=False)}}) as call,
            patch("video_reviews.exposure.measure") as measure,
        ):
            out = durations.check(self.review, result)
        self.assertEqual((call.call_count, measure.call_count), (1, 0))
        self.assertEqual(out["checklist"][0]["state"], "uncertain")

    def test_failures_keep_the_review(self):
        result = self.result(row("R1", "uncertain"))
        with patch("video_reviews.spend.structured", side_effect=ReviewError("AI_QUOTA_EXCEEDED")):
            self.assertEqual(
                durations.check(self.review, result)["checklist"][0]["state"], "uncertain"
            )
        with (
            self.calls({"requirements": {"R1": plan()}}),
            patch("video_reviews.exposure.measure", side_effect=ValueError("no frames")),
        ):
            out = durations.check(self.review, result)
        self.assertNotIn("measurement", out["checklist"][0])

    def test_exposure_running_past_the_window_is_reported_as_at_least(self):
        result = self.result(row("R1", "uncertain"))
        with (
            self.calls(
                {"requirements": {"R1": plan()}},
                {"requirements": {"R1": {"state": "met", "assessment": "충분", "suggestion": ""}}},
            ),
            patch(
                "video_reviews.exposure.measure", return_value={**measured(4.0), "until_end": True}
            ),
        ):
            out = durations.check(self.review, result)
        self.assertIn("4.0초 이상(", out["checklist"][0]["evidence"])

    def test_window_is_clamped_and_long_enough(self):
        self.assertEqual(durations.window(plan(start=-3, end=0.5), 12.0, 3.0), (0.0, 12.0))
        self.assertEqual(durations.window(plan(start=4, end=5), 30.0, 3.0), (3.0, 18.0))
        self.assertEqual(durations.window(plan(start=58, end=59), 60.0, 3.0), (57.0, 60.0))


@skipUnless(FFMPEG, "FFmpeg is required")
@override_settings(VIDEO_REVIEW_MODEL="gpt-6-luna")
class ExposureTests(TestCase):
    def test_measure_reads_one_image_per_screen_part(self):
        with tempfile.TemporaryDirectory() as root, override_settings(VIDEO_REVIEW_ROOT=root):
            review = make_review(guest_key=None, duration=8.0)
            folder = Path(root) / str(review.pk)
            folder.mkdir()
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc2=s=640x360:r=30:d=8",
                    "-vf",
                    "drawbox=x=165:y=10:w=310:h=40:color=white:t=fill:enable='between(t,2,5)'",
                    "-pix_fmt",
                    "yuv420p",
                    str(folder / "video.mp4"),
                ],
                check=True,
            )

            def judge(review, feature, prompt, payload, schema, **kwargs):
                visible = {
                    key: {"visible": 2 <= frame["time"] < 5, "note": ""}
                    for key, frame in zip(
                        schema["properties"]["segments"]["properties"], kwargs["frames"]
                    )
                }
                return {"segments": visible}, {"usd": "0.0001"}

            with patch("video_reviews.spend.structured", side_effect=judge):
                result = exposure.measure(
                    review,
                    folder / "measure" / "R1",
                    0.0,
                    8.0,
                    "Paid",
                    "top",
                    feature="measure",
                    scope="x",
                )
        self.assertAlmostEqual(result["visible_seconds"], 3.0, delta=0.21)
        self.assertAlmostEqual(result["first_visible"], 2.0, delta=0.11)
        self.assertFalse(result["until_end"])
