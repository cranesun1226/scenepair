import csv
import io
import re
import tempfile
import uuid
from datetime import timedelta
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from xml.etree import ElementTree as ET

from django.contrib.auth import get_user_model
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from compliance.test_factories import member
from creators.models import Channel, CreatorProfile

from . import exports
from .errors import ReviewError
from .exports import Clock
from .models import VideoReview

NTSC = {"fps": "30000/1001", "variable": False, "width": 1920, "height": 1080}
REQUIREMENTS = [
    {"id": "R1", "quote": "유료광고임을 표시하세요.", "requirement": "유료광고 고지"},
    {"id": "R2", "quote": "효과를 과장하지 마세요.", "requirement": "효과 과장 금지"},
    {"id": "R3", "quote": "로고를 노출하세요.", "requirement": "로고 노출"},
]


def finding(state, start, end, suggestion="", **extra):
    return {
        "state": state,
        "start": start,
        "end": end,
        "evidence": "합성 근거 | 장면",
        "suggestion": suggestion,
        **extra,
    }


RESULT = {
    "checklist": [
        finding(
            "issue", 12.5, 15.0, "고지를 화면 상단에 3초 이상 표시하세요.", requirement_id="R1"
        ),
        finding("met", 2.0, 3.0, requirement_id="R2"),
        finding("not_applicable", 0, 30, requirement_id="R3"),
    ],
    "checks": [finding("uncertain", 40.0, 40.0, "음악 권리를 확인하세요.", category="rights")],
}


def review(media=None, **values):
    fields = dict(
        title="봄 캠페인 v1",
        video_name="spring cut.mov",
        status="COMPLETED",
        duration=60.0,
        media=NTSC if media is None else media,
        requirements=REQUIREMENTS,
        result=RESULT,
        transcript=[
            {"start": 0.0, "end": 1.5, "text": "안녕하세요 --> 여러분"},
            {"start": 61.25, "end": 62.0, "text": "끝"},
        ],
    )
    return SimpleNamespace(**{**fields, **values})


class ClockTests(SimpleTestCase):
    def test_drop_frame_timecodes_match_the_standard(self):
        clock = Clock(NTSC, "00:00:00;00")
        cases = {0: "00:00:00;00", 1799: "00:00:59;29", 1800: "00:01:00;02", 17982: "00:10:00;00"}
        for frame, code in cases.items():
            self.assertEqual(clock.code(frame), code)
        sixty = Clock({"fps": "60000/1001"}, "00:00:00;00")
        self.assertEqual(sixty.code(3599), "00:00:59;59")
        self.assertEqual(sixty.code(3600), "00:01:00;04")

    def test_every_frame_round_trips_through_timecode(self):
        for media, start in (
            (NTSC, "00:00:00;00"),
            ({"fps": "60000/1001"}, "00:00:00;00"),
            (NTSC, "00:00:00:00"),
            ({"fps": "24000/1001"}, ""),
            ({"fps": "25/1"}, ""),
        ):
            clock = Clock(media, start)
            for frame in range(0, clock.timebase * 60 * 21, 7):
                code = clock.code(frame)
                self.assertEqual(clock.parse(exports.TIMECODE.match(code)), frame, (media, code))

    def test_start_offset_and_source_timecode(self):
        clock = Clock({**NTSC, "start_timecode": "01:00:00;00", "drop_frame": True})
        self.assertTrue(clock.drop)
        self.assertEqual(clock.code(clock.start), "01:00:00;00")
        override = Clock({**NTSC, "start_timecode": "01:00:00;00"}, "10:00:00:00")
        self.assertFalse(override.drop)
        self.assertEqual(override.code(override.start + override.frame(10)), "10:00:10:00")

    def test_frames_follow_the_exact_rate(self):
        clock = Clock(NTSC)
        self.assertEqual(clock.frame(10), 300)
        self.assertEqual(clock.seconds(300), "1001/100s")
        self.assertEqual(clock.seconds(0), "0s")
        self.assertEqual(Clock({"fps": "25/1"}).seconds(50), "2s")

    def test_invalid_timecodes_are_rejected(self):
        for media, start in (
            ({"fps": "25/1"}, "00:00:00;00"),
            (NTSC, "00:01:00;00"),
            (NTSC, "00:00:00:30"),
            (NTSC, "1:00:00:00"),
            (NTSC, "00:61:00:00"),
        ):
            with self.subTest(start=start), self.assertRaises(ReviewError) as caught:
                Clock(media, start)
            self.assertEqual(caught.exception.code, "INVALID_TIMECODE")

    def test_unknown_or_variable_rate_is_marked_approximate(self):
        self.assertTrue(Clock({}).approximate)
        self.assertEqual(Clock({}).rate, Fraction(30))
        self.assertTrue(Clock({"fps": "30/1", "variable": True}).approximate)
        self.assertFalse(Clock({"fps": "30/1", "variable": False}).approximate)


class FormatTests(SimpleTestCase):
    def test_findings_default_to_issues_and_open_questions_in_time_order(self):
        keys = [row["key"] for row in exports.findings(review(), {"issue", "uncertain"})]
        self.assertEqual(keys, ["R1", "rights"])
        keys = [row["key"] for row in exports.findings(review(), {"issue", "uncertain", "met"})]
        self.assertEqual(keys, ["R2", "R1", "rights"])

    def assertFrameAligned(self, value, frame):
        self.assertTrue(value.endswith("s"), value)
        count = Fraction(value[:-1]) / frame
        self.assertEqual(count.denominator, 1, value)

    def test_fcpxml_markers_are_frame_aligned_on_the_uploaded_clip(self):
        text = exports.build(review(), "fcpxml")
        self.assertIn("<!DOCTYPE fcpxml>", text)
        root = ET.fromstring(text.split("\n", 2)[2])
        self.assertEqual(root.get("version"), "1.9")
        frame = Fraction(root.find("resources/format").get("frameDuration")[:-1])
        self.assertEqual(frame, Fraction(1001, 30000))
        self.assertEqual(root.find("resources/format").get("width"), "1920")
        asset = root.find("resources/asset")
        self.assertEqual(asset.find("media-rep").get("src"), "file:///spring%20cut.mov")
        sequence = root.find("library/event/project/sequence")
        self.assertEqual((sequence.get("tcFormat"), sequence.get("tcStart")), ("NDF", "0s"))
        clip = sequence.find("spine/asset-clip")
        self.assertEqual(clip.get("ref"), asset.get("id"))
        markers = clip.findall("marker")
        self.assertEqual(len(markers), 2)
        for element in [asset, sequence, clip, *markers]:
            for attribute in ("start", "duration", "offset", "tcStart"):
                if element.get(attribute):
                    self.assertFrameAligned(element.get(attribute), frame)
        first = markers[0]
        self.assertEqual(Fraction(first.get("start")[:-1]) / frame, 375)
        self.assertEqual(Fraction(first.get("duration")[:-1]) / frame, 75)
        self.assertEqual(first.get("value"), "[수정 필요] R1 유료광고 고지")
        self.assertEqual(first.get("completed"), "0")
        self.assertEqual(Fraction(markers[1].get("duration")[:-1]) / frame, 1)
        met = ET.fromstring(exports.build(review(), "fcpxml", include_met=True).split("\n", 2)[2])
        marks = met.findall(".//marker")
        self.assertEqual(len(marks), 3)
        self.assertIsNone(marks[0].get("completed"))

    def test_fcpxml_keeps_file_timecode_and_moves_only_the_sequence(self):
        media = {**NTSC, "start_timecode": "01:00:00;00", "drop_frame": True}
        root = ET.fromstring(
            exports.build(review(media), "fcpxml", start="10:00:00;00").split("\n", 2)[2]
        )
        clock = Clock(media)
        sequence = root.find("library/event/project/sequence")
        clip = sequence.find("spine/asset-clip")
        self.assertEqual(sequence.get("tcFormat"), "DF")
        self.assertEqual(root.find("resources/asset").get("start"), clock.seconds(clock.start))
        self.assertEqual(clip.get("start"), clock.seconds(clock.start))
        target = Clock(media, "10:00:00;00")
        self.assertEqual(sequence.get("tcStart"), target.seconds(target.start))
        self.assertEqual(clip.get("offset"), target.seconds(target.start))
        marker = clip.find("marker")
        self.assertEqual(marker.get("start"), clock.seconds(clock.start + clock.frame(12.5)))

    def test_xmeml_sequence_markers_for_premiere(self):
        text = exports.build(review({**NTSC, "start_timecode": "01:00:00;00"}), "xmeml")
        self.assertIn("<!DOCTYPE xmeml>", text)
        root = ET.fromstring(text.split("\n", 2)[2])
        self.assertEqual(root.get("version"), "5")
        sequence = root.find("sequence")
        self.assertEqual(sequence.findtext("rate/timebase"), "30")
        self.assertEqual(sequence.findtext("rate/ntsc"), "TRUE")
        self.assertEqual(sequence.findtext("timecode/string"), "01:00:00;00")
        self.assertEqual(sequence.findtext("timecode/displayformat"), "DF")
        self.assertEqual(sequence.findtext("duration"), "1798")
        item = sequence.find("media/video/track/clipitem")
        self.assertEqual(item.findtext("file/pathurl"), "file://localhost/spring%20cut.mov")
        markers = sequence.findall("marker")
        self.assertEqual(
            [(m.findtext("in"), m.findtext("out")) for m in markers],
            [("375", "450"), ("1199", "1200")],
        )
        self.assertEqual(markers[0].findtext("comment"), "고지를 화면 상단에 3초 이상 표시하세요.")

    def test_edl_markers_for_resolve(self):
        lines = exports.build(review(), "edl", start="01:00:00:00").split("\r\n")
        self.assertEqual(lines[:2], ["TITLE: 봄 캠페인 v1", "FCM: NON-DROP FRAME"])
        events = [line for line in lines if re.match(r"^\d{3}  ", line)]
        self.assertEqual(
            events[0],
            "001  001      V     C        01:00:12:15 01:00:12:16 01:00:12:15 01:00:12:16  ",
        )
        notes = [line for line in lines if line.startswith(" |C:")]
        self.assertEqual(notes[0], " |C:ResolveColorRed |M:[수정 필요] R1 유료광고 고지 |D:75")
        self.assertTrue(notes[1].startswith(" |C:ResolveColorYellow |M:[추가 확인] rights "))
        self.assertTrue(all(note.count("|") == 3 for note in notes))

    def test_csv_opens_in_spreadsheets(self):
        text = exports.build(review(), "csv")
        self.assertTrue(text.startswith("﻿"))
        rows = list(csv.reader(io.StringIO(text[1:])))
        self.assertEqual(rows[0][:4], ["판정", "항목", "제목", "시작 타임코드"])
        self.assertEqual(
            rows[1][:7],
            ["수정 필요", "R1", "유료광고 고지", "00:00:12:15", "00:00:15:00", "12.500", "15.000"],
        )
        self.assertEqual(rows[1][7], "유료광고임을 표시하세요.")
        self.assertEqual(len(rows), 3)

    def test_subtitle_exports(self):
        findings = exports.build(review(), "findings-srt")
        blocks = findings.strip().split("\n\n")
        self.assertEqual(
            blocks[0].split("\n"),
            [
                "1",
                "00:00:12,500 --> 00:00:15,000",
                "[수정 필요] R1 유료광고 고지",
                "제안: 고지를 화면 상단에 3초 이상 표시하세요.",
            ],
        )
        self.assertEqual(blocks[1].split("\n")[1], "00:00:40,000 --> 00:00:42,000")
        transcript = exports.build(review(status="FAILED"), "transcript-srt")
        self.assertEqual(
            transcript.split("\n\n")[0], "1\n00:00:00,000 --> 00:00:01,500\n안녕하세요 → 여러분"
        )

    def test_incomplete_reviews_and_unknown_formats(self):
        with self.assertRaises(ReviewError) as caught:
            exports.build(review(status="REVIEWING"), "fcpxml")
        self.assertEqual(caught.exception.code, "REVIEW_NOT_COMPLETED")
        with self.assertRaises(ReviewError) as caught:
            exports.build(review(), "aaf")
        self.assertEqual(caught.exception.code, "INVALID_EXPORT")

    def test_unknown_rate_falls_back_to_thirty_frames(self):
        root = ET.fromstring(exports.build(review({}), "fcpxml").split("\n", 2)[2])
        self.assertEqual(root.find("resources/format").get("frameDuration"), "1/30s")
        self.assertIsNone(root.find("resources/format").get("width"))


@override_settings(
    VIDEO_REVIEW_ENABLED=True,
    VIDEO_REVIEW_OPENAI_API_KEY="synthetic-not-a-real-key",
    INFLUENCER_SITE_URL="http://localhost:3000",
)
class ExportApiTests(TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = self.settings(VIDEO_REVIEW_ROOT=self.temp.name)
        root.enable()
        self.addCleanup(root.disable)
        self.user = self.creator("export-creator")
        self.client = Client(HTTP_HOST="localhost:3000")
        self.client.force_login(self.user)
        self.row = VideoReview.objects.create(
            owner=self.user,
            side="creator",
            client_key=uuid.uuid4(),
            title='봄/캠페인:"v1"',
            guideline_name="guide.txt",
            video_name="spring.mov",
            guideline_suffix=".txt",
            video_suffix=".mov",
            consented_at=timezone.now(),
            expires_at=timezone.now() + timedelta(days=7),
            status="COMPLETED",
            duration=60.0,
            media=NTSC,
            requirements=REQUIREMENTS,
            result=RESULT,
        )
        self.base = f"/api/matching/video-reviews/{self.row.pk}/exports/"

    def creator(self, name):
        user = member(get_user_model().objects.create_user(username=name))
        CreatorProfile.objects.create(user=user, consented_at=timezone.now())
        Channel.objects.create(
            user=user, youtube_id=name, next_sync_at=timezone.now() + timedelta(days=100)
        )
        return user

    def test_owner_downloads_each_format(self):
        for kind, extension in (
            ("fcpxml", "fcpxml"),
            ("xmeml", "xml"),
            ("edl", "edl"),
            ("csv", "csv"),
            ("findings-srt", "srt"),
            ("transcript-srt", "srt"),
        ):
            with self.subTest(kind=kind):
                response = self.client.get(self.base + kind + "/")
                self.assertEqual(response.status_code, 200, response.content)
                disposition = response["Content-Disposition"]
                self.assertTrue(disposition.startswith("attachment;"))
                self.assertIn(f"-{kind}.{extension}", disposition)
                self.assertNotIn("/", disposition.split("filename", 1)[1].replace("''", ""))
                self.assertIn("no-store", response["Cache-Control"])
        response = self.client.get(self.base + "csv/?met=1&start=01:00:00:00")
        self.assertIn("01:00:02:00", response.content.decode("utf-8"))

    def test_errors_and_other_owners(self):
        self.assertEqual(self.client.get(self.base + "aaf/").status_code, 404)
        response = self.client.get(self.base + "edl/?start=99:99")
        self.assertEqual(
            (response.status_code, response.json()["error"]), (400, "INVALID_TIMECODE")
        )
        other = Client(HTTP_HOST="localhost:3000")
        other.force_login(self.creator("export-other"))
        self.assertEqual(other.get(self.base + "csv/").status_code, 404)
        VideoReview.objects.filter(pk=self.row.pk).update(status="REVIEWING")
        response = self.client.get(self.base + "fcpxml/")
        self.assertEqual(response.json()["error"], "REVIEW_NOT_COMPLETED")

    def test_older_reviews_read_timing_once_from_the_kept_video(self):
        VideoReview.objects.filter(pk=self.row.pk).update(media={})
        folder = Path(self.temp.name) / str(self.row.pk)
        folder.mkdir()
        (folder / "video.mov").write_bytes(b"synthetic")
        timing = {**NTSC, "start_timecode": "01:00:00:00", "drop_frame": False}
        with patch("video_reviews.media.timing", return_value=timing) as probe:
            first = self.client.get(self.base + "edl/")
            self.client.get(self.base + "csv/")
        self.assertEqual(probe.call_count, 1)
        self.assertIn("01:00:12:15", first.content.decode())
        self.row.refresh_from_db()
        self.assertEqual(self.row.media, timing)
