import json
import shutil
import subprocess
import tempfile
import uuid
from datetime import timedelta
from pathlib import Path
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from compliance.test_factories import member
from creators.models import Channel, CreatorProfile

from . import alignment, media, pipeline, revision
from .errors import ReviewError
from .models import VideoReview
from .test_followup import make_review

FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
REQUIREMENTS = [
    {"id": "R1", "quote": "유료광고임을 표시하세요.", "requirement": "유료광고 고지"},
    {"id": "R2", "quote": "제품명을 보여 주세요.", "requirement": "제품명 노출"},
    {"id": "R3", "quote": "로고를 보여 주세요.", "requirement": "로고 노출"},
]


def render(path, *, prefix=0):
    """testsrc frames are unique over time; an optional prefix inserts other footage first."""
    inputs = ["-f", "lavfi", "-i", "testsrc=s=320x180:r=30:d=12"]
    graph = "[0:v]null[v]"
    if prefix:
        inputs = ["-f", "lavfi", "-t", str(prefix), "-i", "mandelbrot=s=320x180:r=30", *inputs]
        graph = "[0:v][1:v]concat=n=2:v=1[v]"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            *inputs,
            "-filter_complex",
            graph,
            "-map",
            "[v]",
            "-pix_fmt",
            "yuv420p",
            str(path),
        ],
        check=True,
    )


def row(rid, state, start, end, key="requirement_id"):
    return {
        key: rid,
        "state": state,
        "evidence_kind": "observed",
        "transcript_indices": [],
        "frame_ids": [],
        "observed_evidence": [],
        "suggestion": "" if state == "met" else "고치세요.",
        "evidence": "원본 판단",
        "start": start,
        "end": end,
    }


class LabelTests(SimpleTestCase):
    def test_comparison_labels(self):
        self.assertEqual(revision.label("issue", "met"), "resolved")
        self.assertEqual(revision.label("uncertain", "not_applicable"), "resolved")
        self.assertEqual(revision.label("issue", "uncertain"), "unresolved")
        self.assertEqual(revision.label("met", "issue"), "new_issue")
        self.assertEqual(revision.label("met", "met"), "unchanged")

    def test_transcript_alignment_finds_kept_and_changed_speech(self):
        old = [
            {"start": 0, "end": 3, "text": "안녕하세요 오늘은 봄 세럼을 소개할게요"},
            {"start": 5, "end": 8, "text": "피부가 완벽하게 바뀌어요"},
        ]
        new = [
            {"start": 3, "end": 6, "text": "안녕하세요 오늘은 봄 세럼을 소개할게요"},
            {"start": 8, "end": 11, "text": "피부 결이 한결 매끄러워졌어요"},
        ]
        anchors, changed = alignment.transcript_anchors(old, new)
        self.assertIn((3, 0), anchors)
        self.assertEqual(changed, [(8, 11)])

    def test_mapping_ranges(self):
        comparison = {"mapping": [[0.0, None], [0.5, None], [1.0, 0.0], [1.5, 0.5], [2.0, 1.0]]}
        self.assertEqual(alignment.to_new(comparison, 0.0, 1.0), {"start": 1.0, "end": 2.0})
        self.assertIsNone(alignment.to_new(comparison, 5.0, 6.0))
        self.assertEqual(alignment.merge([(0, 1), (1.2, 2)], 10), [{"start": 0.0, "end": 2.5}])


@skipUnless(FFMPEG, "FFmpeg is required")
class AlignmentTests(SimpleTestCase):
    def test_inserted_opening_shifts_the_mapping_and_is_marked_changed(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            render(folder / "old.mp4")
            render(folder / "new.mp4", prefix=3)
            result = alignment.align(
                folder / "old.mp4", folder / "new.mp4", folder, 12.0, 15.0, [], []
            )
        self.assertEqual(result["changed"][0]["start"], 0.0)
        self.assertAlmostEqual(result["changed"][0]["end"], 3.5, delta=0.6)
        self.assertTrue(all(r["start"] >= 0 for r in result["changed"]))
        mapped = dict((t2, t1) for t2, t1 in result["mapping"])
        self.assertAlmostEqual(mapped[8.0], 5.0, delta=0.51)
        self.assertGreater(result["matched_ratio"], 0.7)
        self.assertEqual(alignment.to_new(result, 4.0, 6.0)["start"], 7.0)

    def test_small_overlay_change_keeps_the_mapping_and_is_marked_changed(self):
        def boxed(path, until):
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc2=s=640x360:r=30:d=12",
                    "-vf",
                    f"drawbox=x=165:y=10:w=310:h=40:color=white:t=fill:enable='between(t,2,{until})'",
                    "-pix_fmt",
                    "yuv420p",
                    str(path),
                ],
                check=True,
            )

        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            boxed(folder / "old.mp4", 3.5)
            boxed(folder / "new.mp4", 6.0)
            result = alignment.align(
                folder / "old.mp4", folder / "new.mp4", folder, 12.0, 12.0, [], []
            )
        self.assertEqual(result["matched_ratio"], 1.0)
        self.assertEqual(len(result["changed"]), 1)
        self.assertAlmostEqual(result["changed"][0]["start"], 3.0, delta=0.6)
        self.assertAlmostEqual(result["changed"][0]["end"], 6.5, delta=0.6)

    def test_identical_cut_has_no_changes(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            render(folder / "old.mp4")
            shutil.copy(folder / "old.mp4", folder / "new.mp4")
            result = alignment.align(
                folder / "old.mp4", folder / "new.mp4", folder, 12.0, 12.0, [], []
            )
        self.assertEqual(result["changed"], [])
        self.assertEqual(result["matched_ratio"], 1.0)


@override_settings(VIDEO_REVIEW_MODEL="gpt-6-luna")
class RevisionTestCase(TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        override = override_settings(VIDEO_REVIEW_ROOT=self.root)
        override.enable()
        self.addCleanup(override.disable)
        self.user = member(get_user_model().objects.create_user(username="revision-owner"))
        self.parent = make_review(
            owner=self.user,
            status="COMPLETED",
            duration=12.0,
            guideline_text="유료광고임을 표시하세요. 제품명을 보여 주세요. 로고를 보여 주세요.",
            requirements=REQUIREMENTS,
            transcript=[],
            segments=[{"start": 2.0, "end": 10.0}],
            proposal={"source_context": [], "transcription_language": "ko", "overview": [1]},
            result={
                "summary": "원본",
                "checklist": [
                    row("R1", "issue", 3, 4),
                    row("R2", "met", 6, 7),
                    row("R3", "met", 11, 11.5),
                ],
                "checks": [
                    row(key, "met" if key not in {"claims"} else "issue", 4, 5, "category")
                    for key in revision.CATEGORIES
                ],
                "shots": [],
            },
        )
        self.parent_dir = Path(self.root) / str(self.parent.pk)
        self.parent_dir.mkdir()
        (self.parent_dir / "guideline.txt").write_text("synthetic")
        self.child = make_review(
            owner=self.user,
            parent_id=self.parent.pk,
            duration=15.0,
            requirements=[],
            transcript=[],
            guideline_text=self.parent.guideline_text,
        )
        self.child_dir = Path(self.root) / str(self.child.pk)
        self.child_dir.mkdir()


@skipUnless(FFMPEG, "FFmpeg is required")
class PrepareTests(RevisionTestCase):
    def setUp(self):
        super().setUp()
        render(self.parent_dir / "video.mp4")
        render(self.child_dir / "video.mp4", prefix=3)

    def test_prepare_maps_segments_and_reuses_requirements(self):
        comparison, segments, requirements, proposal = revision.prepare(self.child, self.child_dir)
        self.assertEqual(requirements, REQUIREMENTS)
        self.assertNotIn("overview", proposal)
        self.assertEqual(proposal["source_context"], [])
        self.assertAlmostEqual(segments[0]["start"], 5.0, delta=0.51)
        self.assertAlmostEqual(segments[0]["end"], 13.0, delta=1.01)
        self.assertEqual(comparison["parent"], str(self.parent.pk))

    def test_missing_parent_video_falls_back(self):
        (self.parent_dir / "video.mp4").unlink()
        self.assertIsNone(revision.prepare(self.child, self.child_dir))


class InspectTests(RevisionTestCase):
    def setUp(self):
        super().setUp()
        # Opening 3 s inserted; the last 2 s of the earlier cut were removed.
        mapping = [
            [round(t * 0.5, 2), (round(t * 0.5 - 3, 2) if 6 <= t <= 26 else None)]
            for t in range(31)
        ]
        self.child.comparison = {
            "parent": str(self.parent.pk),
            "mapping": mapping,
            "changed": [{"start": 0.0, "end": 3.5}, {"start": 8.5, "end": 10.5}],
            "matched_ratio": 0.8,
        }
        self.child.requirements = REQUIREMENTS
        self.child.segments = [{"start": 5.0, "end": 13.0}]
        self.child.frames = [
            {
                "id": i,
                "time": t,
                "scope": "ad" if 5 <= t < 13 else "context",
                "segment": 0,
                "file": f"f{i}.jpg",
            }
            for i, t in enumerate([1.0, 4.0, 6.0, 7.0, 9.0, 9.5, 11.0, 14.0])
        ]
        for frame in self.child.frames:
            (self.child_dir / frame["file"]).write_bytes(b"jpeg")
        self.child.status = "REVIEWING"
        self.child.save()

    def answer(self, schema):
        def finding(state):
            return {
                "state": state,
                "assessment": "수정본 판단",
                "evidence_kind": "observed",
                "transcript_indices": [],
                "frame_ids": [3],
                "suggestion": "" if state == "met" else "다시 고치세요.",
            }

        props = schema["properties"]
        return {
            "summary": "수정본 요약",
            "checklist": {
                key: finding("met" if key == "R1" else "issue")
                for key in props["checklist"]["properties"]
            },
            "shots": {
                key: {"state": "met", "observation": "관찰", "suggestion": ""}
                for key in props["shots"]["properties"]
            },
            "checks": {
                key: {**finding("met"), "source_ids": []} for key in props["checks"]["properties"]
            },
        }

    def test_partial_review_reruns_open_or_changed_items_and_carries_the_rest(self):
        calls = []

        def structured(prompt, payload, schema, review=None, frames=None):
            calls.append({"payload": payload, "schema": schema, "frames": frames})
            return self.answer(schema), {"model": "gpt-6-luna", "request_id": "rv", "usage": {}}

        with patch("video_reviews.provider.structured", side_effect=structured):
            result, record = revision.inspect(self.child)
        call = calls[0]
        # R1 was an issue; R2 (6-7 → 9-10) overlaps the changed 8.5-10.5; R3 (11-11.5) was removed.
        self.assertEqual(
            list(call["schema"]["properties"]["checklist"]["properties"]), ["R1", "R2", "R3"]
        )
        self.assertEqual(
            set(call["schema"]["properties"]["checks"]["properties"]),
            {"flow", "disclosure", "claims"},
        )
        self.assertEqual(
            call["payload"]["revision_context"]["changed_ranges"], self.child.comparison["changed"]
        )
        sent = [f["time"] for f in call["frames"]]
        self.assertIn(9.0, sent)
        self.assertLessEqual(len(sent), len(self.child.frames))
        by_id = {r["requirement_id"]: r for r in result["checklist"]}
        self.assertEqual(by_id["R1"]["comparison"], "resolved")
        self.assertEqual(by_id["R2"]["comparison"], "new_issue")
        checks = {r["category"]: r for r in result["checks"]}
        self.assertEqual(checks["claims"]["comparison"], "resolved")
        self.assertTrue(checks["safety"]["carried"])
        self.assertEqual((checks["safety"]["start"], checks["safety"]["end"]), (7.0, 8.0))
        self.assertEqual(result["revision"]["rerun_checks"], ["flow", "disclosure", "claims"])
        self.assertEqual(result["revision"]["carried_requirements"], 0)
        self.assertTrue(result["human_review_required"])

    def test_unchanged_met_items_are_carried_without_parent_evidence_ids(self):
        self.child.comparison["changed"] = []
        self.child.save()
        with patch(
            "video_reviews.provider.structured",
            side_effect=lambda p, payload, schema, **k: (self.answer(schema), {}),
        ) as call:
            result, _ = revision.inspect(self.child)
        targets = list(call.call_args.args[2]["properties"]["checklist"]["properties"])
        self.assertEqual(targets, ["R1", "R3"])
        r2 = next(r for r in result["checklist"] if r["requirement_id"] == "R2")
        self.assertEqual(
            (r2["comparison"], r2["carried"], r2["frame_ids"]), ("unchanged", True, [])
        )
        self.assertTrue(r2["evidence"].startswith(revision.CARRIED))

    def test_missing_items_in_the_answer_are_rejected(self):
        def structured(prompt, payload, schema, **kwargs):
            value = self.answer(schema)
            value["checklist"].pop("R1")
            return value, {}

        with patch("video_reviews.provider.structured", side_effect=structured):
            with self.assertRaises(ReviewError) as caught:
                revision.inspect(self.child)
        self.assertEqual(caught.exception.code, "INCOMPLETE_AI_RESULT")

    def test_deleted_parent_returns_none(self):
        self.parent.delete()
        self.assertIsNone(revision.inspect(self.child))


class PipelineHookTests(RevisionTestCase):
    def setUp(self):
        super().setUp()
        (self.child_dir / "video.mp4").write_bytes(b"video")
        self.child.media = {"fps": "30/1"}
        self.child.proposal = {"overview": [], "overview_version": media.VISUAL_SCAN_VERSION}
        self.child.receipts = {"transcription": {"skipped": "no_audio_track"}}
        self.child.lease_token = uuid.uuid4()
        self.child.lease_until = timezone.now() + timedelta(minutes=5)
        self.child.status = "PREPARING"
        self.child.save()

    def test_revision_skips_paid_planning_and_waits_for_segment_confirmation(self):
        prepared = (
            {"mapping": [], "changed": []},
            [{"start": 1.0, "end": 2.0}],
            REQUIREMENTS,
            {"source_context": []},
        )
        with (
            patch("video_reviews.revision.prepare", return_value=prepared),
            patch("video_reviews.pipeline.locate", side_effect=AssertionError("paid planning")),
        ):
            pipeline.process(self.child)
        self.child.refresh_from_db()
        self.assertEqual(self.child.status, "AWAITING_SEGMENT")
        self.assertEqual(self.child.requirements, REQUIREMENTS)
        self.assertEqual(self.child.proposal["segments"], [{"start": 1.0, "end": 2.0}])

    def test_unavailable_parent_falls_back_to_a_full_review(self):
        with (
            patch("video_reviews.revision.prepare", return_value=None),
            patch("video_reviews.pipeline.locate", side_effect=ReviewError("SENTINEL")),
            self.assertRaises(ReviewError),
        ):
            pipeline.process(self.child)
        self.child.refresh_from_db()
        self.assertEqual(self.child.comparison, {"fallback": "PARENT_UNAVAILABLE"})


@override_settings(
    VIDEO_REVIEW_ENABLED=True,
    VIDEO_REVIEW_OPENAI_API_KEY="synthetic-not-a-real-key",
    INFLUENCER_SITE_URL="http://localhost:3000",
)
class UploadTests(RevisionTestCase):
    def setUp(self):
        super().setUp()
        CreatorProfile.objects.create(user=self.user, consented_at=timezone.now())
        Channel.objects.create(
            user=self.user,
            youtube_id="revision-owner",
            next_sync_at=timezone.now() + timedelta(days=100),
        )
        self.client = Client(HTTP_HOST="localhost:3000")
        self.client.force_login(self.user)

    def upload(self, parent):
        return self.client.post(
            "/api/matching/video-reviews/",
            {
                "client_key": str(uuid.uuid4()),
                "parent": str(parent),
                "video": SimpleUploadedFile("v2.mp4", b"\x00\x00\x00\x18ftypmp42" + b"0" * 20),
            },
        )

    def test_revision_upload_copies_guideline_and_links_parent(self):
        response = self.upload(self.parent.pk)
        self.assertEqual(response.status_code, 201, response.content)
        review = response.json()["review"]
        self.assertEqual(review["parent_id"], str(self.parent.pk))
        self.assertEqual(review["title"], f"{self.parent.title} · 수정본")
        row = VideoReview.objects.get(pk=review["id"])
        self.assertEqual(row.guideline_text, self.parent.guideline_text)
        self.assertEqual((Path(self.root) / str(row.pk) / "guideline.txt").read_text(), "synthetic")
        row.comparison = {"mapping": [[0, 0]], "changed": [], "parent": "x", "matched_ratio": 1.0}
        row.save()
        detail = self.client.get(f"/api/matching/video-reviews/{row.pk}/").json()["review"]
        self.assertNotIn("mapping", detail["comparison"])
        self.assertEqual(detail["comparison"]["matched_ratio"], 1.0)

    def test_incomplete_or_foreign_parents_are_refused(self):
        VideoReview.objects.filter(pk=self.parent.pk).update(status="FAILED")
        response = self.upload(self.parent.pk)
        self.assertEqual(json.loads(response.content)["error"], "PARENT_UNAVAILABLE")
        self.assertEqual(self.upload(uuid.uuid4()).json()["error"], "PARENT_UNAVAILABLE")
        self.assertEqual(VideoReview.objects.filter(parent_id__isnull=False).count(), 1)
