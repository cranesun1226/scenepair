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
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from compliance.test_factories import member
from creators.models import Channel, CreatorProfile

from . import agent, followups, worker
from .errors import ReviewError
from .models import ReviewAction, ReviewSpend, VideoReview
from .test_followup import FRAMES, LUNA_USAGE, REQUIREMENTS, make_review, stored

FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
SETTINGS = {
    "VIDEO_REVIEW_ENABLED": True,
    "VIDEO_REVIEW_OPENAI_API_KEY": "synthetic-not-a-real-key",
    "VIDEO_REVIEW_MODEL": "gpt-6-luna",
    "INFLUENCER_SITE_URL": "http://localhost:3000",
}


def call(name, arguments, call_id="c1"):
    return {
        "type": "function_call",
        "name": name,
        "arguments": json.dumps(arguments),
        "call_id": call_id,
    }


def message(value):
    return {
        "type": "message",
        "role": "assistant",
        "content": [{"type": "output_text", "text": json.dumps(value, ensure_ascii=False)}],
    }


def receipt(request_id="r"):
    return {
        "model": "gpt-6-luna",
        "request_id": request_id,
        "usage": LUNA_USAGE,
        "status": "completed",
    }


class Scripted:
    def __init__(self, *outputs):
        self.outputs = list(outputs)
        self.calls = []

    def __call__(self, instructions, items, tools, schema, max_output_tokens):
        self.calls.append({"items": list(items), "tools": tools, "max": max_output_tokens})
        output = self.outputs.pop(0)
        if isinstance(output, Exception):
            raise output
        return output, receipt(f"r{len(self.calls)}")


@override_settings(**SETTINGS)
class AgentTestCase(TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        override = override_settings(VIDEO_REVIEW_ROOT=self.root)
        override.enable()
        self.addCleanup(override.disable)
        self.user = member(get_user_model().objects.create_user(username="agent-owner"))
        CreatorProfile.objects.create(user=self.user, consented_at=timezone.now())
        Channel.objects.create(
            user=self.user,
            youtube_id="agent-owner",
            next_sync_at=timezone.now() + timedelta(days=100),
        )
        self.review = make_review(
            owner=self.user,
            status="COMPLETED",
            duration=10.0,
            guideline_text="유료광고임을 표시하세요. 효과를 과장하지 마세요.",
            requirements=REQUIREMENTS,
            transcript=[
                {"start": 0.0, "end": 2.0, "text": "유료광고 포함"},
                {"start": 6.0, "end": 8.0, "text": "피부가 완벽해져요"},
            ],
            segments=[{"start": 0.5, "end": 9.0}],
            frames=FRAMES,
            result={
                "summary": "합성",
                "checklist": [stored("R1", "issue", [1]), stored("R2", "met", [0])],
                "shots": [],
                "checks": [],
                "human_review_required": True,
            },
        )
        self.folder = Path(self.root) / str(self.review.pk)
        self.folder.mkdir()
        for frame in FRAMES:
            (self.folder / frame["file"]).write_bytes(b"jpeg")
        (self.folder / "video.mp4").write_bytes(b"video")

    def ask(self, text="고지가 몇 초 보여?"):
        with self.captureOnCommitCallbacks(execute=True):
            row = VideoReview.objects.select_for_update().get(pk=self.review.pk)
            return followups.enqueue_question(row, text)

    def item(self, item_id):
        self.review.refresh_from_db()
        return next(i for i in self.review.conversation if i["id"] == item_id)


class AnswerTests(AgentTestCase):
    def test_tool_then_grounded_answer_keeps_only_real_references(self):
        item = self.ask()
        script = Scripted(
            [call("get_transcript", {"start": 0, "end": 3})],
            [
                message(
                    {
                        "answer": "0~2초 자막에 고지가 있습니다.",
                        "evidence": [
                            {"ref": "T0", "note": "자막"},
                            {"ref": "F1", "note": "장면"},
                            {"ref": "F99", "note": "없는 장면"},
                            {"ref": "Z1", "note": "형식 오류"},
                        ],
                    }
                )
            ],
        )
        with patch("video_reviews.provider.respond", script):
            self.assertTrue(followups.run_pending())
        done = self.item(item["id"])
        self.assertEqual(done["status"], "DONE")
        self.assertTrue(done["grounded"])
        self.assertEqual([e["ref"] for e in done["evidence"]], ["T0", "F1"])
        self.assertEqual((done["evidence"][0]["start"], done["evidence"][0]["end"]), (0.0, 2.0))
        self.assertEqual(done["evidence"][1]["start"], 2.0)
        tool_output = script.calls[1]["items"][-1]
        self.assertEqual(tool_output["type"], "function_call_output")
        self.assertIn("유료광고 포함", tool_output["output"])
        self.assertEqual(script.calls[0]["max"], agent.MAX_OUTPUT_TOKENS)
        spends = ReviewSpend.objects.filter(feature="agent", scope=item["id"])
        self.assertEqual(spends.count(), 2)
        self.assertFalse(spends.exclude(status="SETTLED").exists())

    def test_measurement_evidence_points_at_the_exposure(self):
        session = agent.Session(self.review, uuid.uuid4().hex)
        session.measurements = [
            {"start": 0.0, "end": 15.0, "first_visible": 2.0, "last_visible": 6.0},
            {"start": 0.0, "end": 15.0, "first_visible": None, "last_visible": None},
        ]
        grounded = agent.ground(
            session,
            {"answer": "4초", "evidence": [{"ref": "M1", "note": ""}, {"ref": "M2", "note": ""}]},
        )
        spans = [(e["start"], e["end"]) for e in grounded["evidence"]]
        self.assertEqual(spans, [(2.0, 6.0), (0.0, 15.0)])

    def test_answers_without_valid_evidence_are_replaced(self):
        item = self.ask()
        script = Scripted(
            [message({"answer": "문제 없습니다.", "evidence": [{"ref": "F42", "note": ""}]})]
        )
        with patch("video_reviews.provider.respond", script):
            followups.run_pending()
        done = self.item(item["id"])
        self.assertEqual((done["status"], done["grounded"]), ("DONE", False))
        self.assertEqual(done["answer"], agent.UNGROUNDED)
        self.assertEqual(self.review.result["checklist"][0]["state"], "issue")

    def test_last_turn_has_no_tools_and_turn_limit_fails(self):
        item = self.ask()
        script = Scripted(
            *[[call("get_findings", {"ids": []}, f"c{i}")] for i in range(agent.MAX_TURNS)]
        )
        with patch("video_reviews.provider.respond", script):
            followups.run_pending()
        self.assertEqual(len(script.calls), agent.MAX_TURNS)
        self.assertEqual(script.calls[-1]["tools"], [])
        self.assertTrue(all(c["tools"] for c in script.calls[:-1]))
        self.assertEqual(self.item(item["id"])["error_code"], "INCOMPLETE_AI_RESULT")

    def test_tool_errors_go_back_to_the_model_and_images_are_bounded(self):
        session = agent.Session(self.review, uuid.uuid4().hex)
        result, images = session.run(
            "sample_frames", json.dumps({"start": 0, "end": 30, "fps": 10})
        )
        self.assertIn("error", result)
        result, images = session.run("view_frames", json.dumps({"frame_ids": [0, 1, 1, 99]}))
        self.assertEqual([f["ref"] for f in result["frames"]], ["F0", "F1"])
        self.assertEqual(len(images), 2)
        session.images = agent.MAX_IMAGES
        result, _ = session.run("view_frames", json.dumps({"frame_ids": [2]}))
        self.assertIn("이미지 한도", result["error"])
        self.assertIn("error", session.run("drop_tables", "{}")[0])
        session.calls = agent.MAX_TOOL_CALLS
        self.assertIn("한도", session.run("get_findings", json.dumps({"ids": []}))[0]["error"])

    def test_spend_limit_and_quota_errors_fail_the_item_with_their_code(self):
        item = self.ask()
        with patch("video_reviews.provider.respond", Scripted(ReviewError("AI_QUOTA_EXCEEDED"))):
            followups.run_pending()
        self.assertEqual(self.item(item["id"])["error_code"], "AI_QUOTA_EXCEEDED")
        self.assertEqual(ReviewSpend.objects.get(scope=item["id"]).status, "RELEASED")

    def test_missing_video_stops_before_any_call(self):
        (self.folder / "video.mp4").unlink()
        item = self.ask()
        script = Scripted()
        with patch("video_reviews.provider.respond", script):
            followups.run_pending()
        self.assertEqual(self.item(item["id"])["error_code"], "FILES_EXPIRED")
        self.assertEqual(script.calls, [])


class QueueTests(AgentTestCase):
    def test_enqueue_rules(self):
        for text, code in (("", "INVALID_QUESTION"), ("가" * 301, "INVALID_QUESTION")):
            with self.subTest(code=code), self.assertRaises(ReviewError) as caught:
                self.ask(text)
            self.assertEqual(caught.exception.code, code)
        self.assertFalse(ReviewAction.objects.exists())
        self.ask()
        with self.assertRaises(ReviewError) as caught:
            self.ask("또 질문")
        self.assertEqual(caught.exception.code, "FOLLOWUP_BUSY")
        self.assertEqual(ReviewAction.objects.filter(kind="QUESTION").count(), 1)

    def test_stale_running_items_fail_and_disabled_feature_does_nothing(self):
        item = self.ask()
        followups.update(
            self.review.pk,
            item["id"],
            status="RUNNING",
            started_at=(timezone.now() - timedelta(minutes=11)).isoformat(),
        )
        with override_settings(VIDEO_REVIEW_ENABLED=False):
            self.assertFalse(followups.run_pending())
        self.assertEqual(self.item(item["id"])["status"], "RUNNING")
        with patch("video_reviews.provider.respond", Scripted()):
            self.assertFalse(followups.run_pending())
        self.assertEqual(self.item(item["id"])["error_code"], "WORKER_INTERRUPTED")

    def test_reevaluation_runs_in_the_worker_and_counts_once(self):
        with self.captureOnCommitCallbacks(execute=True):
            row = VideoReview.objects.select_for_update().get(pk=self.review.pk)
            item = followups.enqueue_reevaluation(
                row, ["R1"], "2초 장면에 고지가 보입니다", "user:1"
            )
        answer = {
            "checklist": {
                "R1": {
                    "state": "met",
                    "assessment": "고지가 보입니다",
                    "evidence_kind": "observed",
                    "transcript_indices": [0],
                    "frame_ids": [1],
                    "suggestion": "",
                }
            }
        }
        with patch(
            "video_reviews.provider.structured",
            return_value=(answer, {"model": "gpt-6-luna", "request_id": "x", "usage": LUNA_USAGE}),
        ):
            followups.run_pending()
        done = self.item(item["id"])
        self.assertEqual(done["status"], "DONE")
        self.assertEqual(done["revision_id"], self.review.revisions[0]["id"])
        self.assertEqual(self.review.result["checklist"][0]["state"], "met")
        self.assertEqual(ReviewAction.objects.filter(kind="REEVALUATION").count(), 1)
        with self.assertRaises(ReviewError) as caught:
            with self.captureOnCommitCallbacks(execute=True):
                row = VideoReview.objects.select_for_update().get(pk=self.review.pk)
                followups.enqueue_reevaluation(row, ["R9"], "확인", "user:1")
        self.assertEqual(caught.exception.code, "INVALID_REQUIREMENT")

    def test_worker_loop_runs_followups_when_no_review_is_queued(self):
        with (
            patch("video_reviews.worker.run_one", return_value=False),
            patch(
                "video_reviews.worker.followups.run_pending", side_effect=[True, False]
            ) as pending,
            patch("video_reviews.worker.expire"),
            patch("video_reviews.worker.close_old_connections"),
            patch.object(
                worker.pipeline.stopping,
                "wait",
                side_effect=lambda *_: worker.pipeline.stopping.set(),
            ),
        ):
            worker.reset()
            worker.loop()
        worker.reset()
        self.assertEqual(pending.call_count, 2)


class ApiTests(AgentTestCase):
    def setUp(self):
        super().setUp()
        self.client = Client(HTTP_HOST="localhost:3000")
        self.client.force_login(self.user)
        self.url = f"/api/matching/video-reviews/{self.review.pk}/"

    def post(self, **data):
        return self.client.post(self.url, json.dumps(data), content_type="application/json")

    def test_ask_reevaluate_limits_and_public_detail(self):
        response = self.post(action="ask", question="고지가 몇 초 보여?")
        self.assertEqual(response.status_code, 200, response.content)
        review = response.json()["review"]
        self.assertEqual(review["conversation"][0]["status"], "PENDING")
        self.assertEqual(review["followups"], {"questions": 19, "reevaluations": 5})
        response = self.post(action="reevaluate", requirement_ids=["R1"], reason="다시 봐 주세요")
        self.assertEqual((response.status_code, response.json()["error"]), (409, "FOLLOWUP_BUSY"))
        item = review["conversation"][0]
        followups.update(
            self.review.pk,
            item["id"],
            status="DONE",
            samples={"A1": {"time": 1.0}},
            sample_files={"A1": "agent/x/sample-001.jpg"},
        )
        detail = self.client.get(self.url).json()["review"]
        shown = detail["conversation"][0]
        self.assertNotIn("sample_files", shown)
        self.assertEqual(
            shown["samples"]["A1"]["url"],
            f"/api/matching/video-reviews/{self.review.pk}/files/agent-{item['id']}-A1/",
        )
        sample = self.folder / "agent/x/sample-001.jpg"
        sample.parent.mkdir(parents=True)
        sample.write_bytes(b"jpeg")
        self.assertEqual(self.client.get(shown["samples"]["A1"]["url"]).status_code, 200)
        self.assertEqual(
            self.client.get(f"{self.url}files/agent-{item['id']}-A2/").status_code, 404
        )
        with override_settings(VIDEO_REVIEW_QUESTIONS_PER_REVIEW=1):
            response = self.post(action="ask", question="또 질문")
        self.assertEqual((response.status_code, response.json()["error"]), (429, "QUESTION_LIMIT"))
        response = self.post(action="reevaluate", requirement_ids=["R1"], reason="다시 봐 주세요")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["review"]["followups"]["reevaluations"], 4)

    def test_incomplete_reviews_reject_followups(self):
        VideoReview.objects.filter(pk=self.review.pk).update(status="AWAITING_SEGMENT")
        response = self.post(action="ask", question="질문")
        self.assertEqual(response.json()["error"], "REVIEW_NOT_COMPLETED")


@skipUnless(FFMPEG, "FFmpeg is required")
class MediaToolTests(AgentTestCase):
    def setUp(self):
        super().setUp()
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "color=c=red:s=320x180:r=30:d=3",
                "-f",
                "lavfi",
                "-i",
                "color=c=blue:s=320x180:r=30:d=3",
                "-filter_complex",
                "[0:v][1:v]concat=n=2:v=1[v]",
                "-map",
                "[v]",
                "-pix_fmt",
                "yuv420p",
                str(self.folder / "video.mp4"),
            ],
            check=True,
        )
        self.review.duration = 6.0
        self.review.save()

    def test_sample_frames_registers_bounded_images(self):
        session = agent.Session(self.review, uuid.uuid4().hex)
        result, images = session.run("sample_frames", json.dumps({"start": 1, "end": 3, "fps": 10}))
        self.assertEqual(len(result["frames"]), agent.MAX_SAMPLE_FRAMES)
        self.assertEqual(result["frames"][0], {"ref": "A1", "time": 1.0})
        self.assertTrue(all(path.is_file() for _, path in images))
        self.assertEqual(session.images, agent.MAX_SAMPLE_FRAMES)

    def test_measure_text_splits_on_region_change_and_sums_visible_spans(self):
        session = agent.Session(self.review, uuid.uuid4().hex)
        with patch(
            "video_reviews.spend.structured",
            return_value=(
                {
                    "segments": {
                        "S0": {"visible": False, "note": ""},
                        "S1": {"visible": True, "note": ""},
                    }
                },
                {},
            ),
        ) as judge:
            result, _ = session.run(
                "measure_text",
                json.dumps({"start": 1, "end": 5, "text": "유료광고 포함", "region": "top"}),
            )
        self.assertEqual(len(result["spans"]), 2)
        self.assertAlmostEqual(result["spans"][1]["start"], 3.0, delta=0.11)
        self.assertAlmostEqual(result["visible_seconds"], 2.0, delta=0.11)
        self.assertEqual(result["ref"], "M1")
        self.assertEqual(len(judge.call_args.kwargs["frames"]), 2)
        kept = list((session.folder).rglob("*.jpg"))
        self.assertEqual(len(kept), 2)
