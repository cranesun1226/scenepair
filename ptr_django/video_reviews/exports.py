"""Editor marker exports. Result times are seconds in the full uploaded video, not clip time."""

import csv
import io
import re
from fractions import Fraction
from urllib.parse import quote
from xml.etree import ElementTree as ET

from .errors import ReviewError

FORMATS = {
    "fcpxml": ("fcpxml", "application/xml"),
    "xmeml": ("xml", "application/xml"),
    "edl": ("edl", "text/plain"),
    "csv": ("csv", "text/csv"),
    "findings-srt": ("srt", "application/x-subrip"),
    "transcript-srt": ("srt", "application/x-subrip"),
}
STATES = {"issue": "수정 필요", "uncertain": "추가 확인", "met": "확인됨"}
CATEGORIES = {
    "flow": "영상 흐름",
    "disclosure": "유료광고 표시",
    "claims": "표현·효능·가격",
    "rights": "권리·개인정보",
    "safety": "안전·시청자 보호",
    "sector": "업종별 추가 검토",
}
EDL_COLORS = {
    "issue": "ResolveColorRed",
    "uncertain": "ResolveColorYellow",
    "met": "ResolveColorGreen",
}
TIMECODE = re.compile(r"^(\d{2}):([0-5]\d):([0-5]\d)([:;])(\d{2})$")
FALLBACK_RATE = Fraction(30)
MIN_SUBTITLE_SECONDS = 2


class Clock:
    """Frame-accurate timecode at the source frame rate, including 29.97/59.94 drop-frame."""

    def __init__(self, media, start=""):
        rate = Fraction(media["fps"]) if media.get("fps") else FALLBACK_RATE
        self.rate = rate
        self.timebase = round(rate)
        self.ntsc = rate.denominator == 1001
        self.approximate = bool(media.get("variable")) or not media.get("fps")
        source = start or media.get("start_timecode") or ""
        match = TIMECODE.match(source) if source else None
        if source and not match:
            raise ReviewError("INVALID_TIMECODE")
        drop = bool(match and match.group(4) == ";")
        self.drop = drop and self.ntsc and self.timebase in (30, 60)
        if drop and not self.drop:
            raise ReviewError("INVALID_TIMECODE")
        self.start = self.parse(match) if match else 0

    @property
    def dropped(self):
        return 2 * self.timebase // 30 if self.drop else 0

    def parse(self, match):
        hours, minutes, seconds, frames = (int(match.group(i)) for i in (1, 2, 3, 5))
        if frames >= self.timebase:
            raise ReviewError("INVALID_TIMECODE")
        total_minutes = hours * 60 + minutes
        if self.drop and minutes % 10 and seconds == 0 and frames < self.dropped:
            raise ReviewError("INVALID_TIMECODE")
        return (
            (hours * 3600 + minutes * 60 + seconds) * self.timebase
            + frames
            - self.dropped * (total_minutes - total_minutes // 10)
        )

    def frame(self, seconds):
        return round(Fraction(seconds).limit_denominator(1000000) * self.rate)

    def code(self, frame):
        number, drop, base = frame, self.dropped, self.timebase
        if drop:
            per_ten, per_minute = base * 600 - drop * 9, base * 60 - drop
            tens, rest = divmod(number, per_ten)
            number += drop * 9 * tens + (drop * ((rest - drop) // per_minute) if rest > drop else 0)
        separator = ";" if self.drop else ":"
        return (
            f"{number // (base * 3600) % 24:02}:{number // (base * 60) % 60:02}:"
            f"{number // base % 60:02}{separator}{number % base:02}"
        )

    def seconds(self, frame):
        """Rational FCPXML time for a frame count."""
        value = Fraction(frame) / self.rate
        if value.denominator == 1:
            return f"{value.numerator}s"
        return f"{value.numerator}/{value.denominator}s"


def findings(review, states):
    requirements = {row["id"]: row for row in review.requirements}
    rows = []
    for row in review.result.get("checklist", []):
        source = requirements.get(row["requirement_id"], {})
        rows.append(
            {
                **row,
                "key": row["requirement_id"],
                "title": source.get("requirement", row["requirement_id"]),
                "quote": source.get("quote", ""),
            }
        )
    for row in review.result.get("checks", []):
        rows.append(
            {
                **row,
                "key": row["category"],
                "title": CATEGORIES.get(row["category"], row["category"]),
                "quote": "",
            }
        )
    return sorted(
        (row for row in rows if row["state"] in states), key=lambda r: (r["start"], r["key"])
    )


def label(row):
    return f"[{STATES[row['state']]}] {row['key']} {row['title']}".strip()


def single_line(text, limit=500):
    return " ".join(str(text).split())[:limit]


def marker_span(clock, row):
    start = clock.frame(row["start"])
    return start, max(1, clock.frame(row["end"]) - start)


def fcpxml(review, clock, rows):
    total = max(1, clock.frame(review.duration))
    media = review.media or {}
    root = ET.Element("fcpxml", version="1.9")
    resources = ET.SubElement(root, "resources")
    frame_duration = clock.seconds(1)
    format_attrs = {"id": "r1", "frameDuration": frame_duration}
    if media.get("width") and media.get("height"):
        format_attrs |= {"width": str(media["width"]), "height": str(media["height"])}
    ET.SubElement(resources, "format", format_attrs)
    # The asset keeps the file's own timecode; only the sequence moves to the requested start.
    try:
        source = Clock(media).start
    except ReviewError:
        source = 0
    source_start, sequence_start = clock.seconds(source), clock.seconds(clock.start)
    asset = ET.SubElement(
        resources,
        "asset",
        id="r2",
        name=review.video_name,
        start=source_start,
        duration=clock.seconds(total),
        hasVideo="1",
        hasAudio="1",
        format="r1",
    )
    ET.SubElement(
        asset, "media-rep", kind="original-media", src="file:///" + quote(review.video_name)
    )
    library = ET.SubElement(root, "library")
    event = ET.SubElement(library, "event", name="씬페어 검수")
    project = ET.SubElement(event, "project", name=review.title)
    sequence = ET.SubElement(
        project,
        "sequence",
        format="r1",
        duration=clock.seconds(total),
        tcStart=sequence_start,
        tcFormat="DF" if clock.drop else "NDF",
    )
    spine = ET.SubElement(sequence, "spine")
    clip = ET.SubElement(
        spine,
        "asset-clip",
        ref="r2",
        name=review.video_name,
        offset=sequence_start,
        start=source_start,
        duration=clock.seconds(total),
        format="r1",
        tcFormat="DF" if clock.drop else "NDF",
    )
    for row in rows:
        start, length = marker_span(clock, row)
        attrs = {
            "start": clock.seconds(source + start),
            "duration": clock.seconds(length),
            "value": single_line(label(row), 200),
            "note": single_line(row["suggestion"] or row["evidence"]),
        }
        if row["state"] != "met":
            attrs["completed"] = "0"
        ET.SubElement(clip, "marker", attrs)
    ET.indent(root)
    return '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n' + ET.tostring(
        root, encoding="unicode"
    )


def rate_element(parent, clock):
    rate = ET.SubElement(parent, "rate")
    ET.SubElement(rate, "timebase").text = str(clock.timebase)
    ET.SubElement(rate, "ntsc").text = "TRUE" if clock.ntsc else "FALSE"


def xmeml(review, clock, rows):
    total = max(1, clock.frame(review.duration))
    media = review.media or {}
    root = ET.Element("xmeml", version="5")
    sequence = ET.SubElement(root, "sequence", id="sequence-1")
    ET.SubElement(sequence, "name").text = review.title
    ET.SubElement(sequence, "duration").text = str(total)
    rate_element(sequence, clock)
    timecode = ET.SubElement(sequence, "timecode")
    rate_element(timecode, clock)
    ET.SubElement(timecode, "string").text = clock.code(clock.start)
    ET.SubElement(timecode, "frame").text = str(clock.start)
    ET.SubElement(timecode, "displayformat").text = "DF" if clock.drop else "NDF"
    video = ET.SubElement(ET.SubElement(sequence, "media"), "video")
    characteristics = ET.SubElement(ET.SubElement(video, "format"), "samplecharacteristics")
    rate_element(characteristics, clock)
    if media.get("width") and media.get("height"):
        ET.SubElement(characteristics, "width").text = str(media["width"])
        ET.SubElement(characteristics, "height").text = str(media["height"])
    item = ET.SubElement(ET.SubElement(video, "track"), "clipitem", id="clipitem-1")
    ET.SubElement(item, "name").text = review.video_name
    ET.SubElement(item, "duration").text = str(total)
    rate_element(item, clock)
    for tag, value in (("start", 0), ("end", total), ("in", 0), ("out", total)):
        ET.SubElement(item, tag).text = str(value)
    source = ET.SubElement(item, "file", id="file-1")
    ET.SubElement(source, "name").text = review.video_name
    ET.SubElement(source, "pathurl").text = "file://localhost/" + quote(review.video_name)
    rate_element(source, clock)
    ET.SubElement(source, "duration").text = str(total)
    ET.SubElement(ET.SubElement(source, "media"), "video")
    for row in rows:
        start, length = marker_span(clock, row)
        marker = ET.SubElement(sequence, "marker")
        ET.SubElement(marker, "comment").text = single_line(row["suggestion"] or row["evidence"])
        ET.SubElement(marker, "name").text = single_line(label(row), 200)
        ET.SubElement(marker, "in").text = str(start)
        ET.SubElement(marker, "out").text = str(start + length)
    ET.indent(root)
    return '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n' + ET.tostring(
        root, encoding="unicode"
    )


def edl(review, clock, rows):
    def clean(text):
        return single_line(text, 120).replace("|", "/")

    lines = [
        f"TITLE: {clean(review.title)}",
        f"FCM: {'DROP FRAME' if clock.drop else 'NON-DROP FRAME'}",
        "",
    ]
    for index, row in enumerate(rows, 1):
        start, length = marker_span(clock, row)
        begin, finish = clock.code(clock.start + start), clock.code(clock.start + start + 1)
        lines.append(f"{index:03}  001      V     C        {begin} {finish} {begin} {finish}  ")
        lines.append(f" |C:{EDL_COLORS[row['state']]} |M:{clean(label(row))} |D:{length}")
        lines.append("")
    return "\r\n".join(lines)


def table(review, clock, rows):
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "판정",
            "항목",
            "제목",
            "시작 타임코드",
            "종료 타임코드",
            "시작(초)",
            "종료(초)",
            "원문",
            "수정 제안",
            "근거",
        ]
    )
    for row in rows:
        start, length = marker_span(clock, row)
        writer.writerow(
            [
                STATES[row["state"]],
                row["key"],
                row["title"],
                clock.code(clock.start + start),
                clock.code(clock.start + start + length),
                f"{row['start']:.3f}",
                f"{row['end']:.3f}",
                row["quote"],
                row["suggestion"],
                row["evidence"],
            ]
        )
    return "﻿" + buffer.getvalue()


def subtitle_stamp(seconds):
    millis = round(seconds * 1000)
    return f"{millis // 3600000:02}:{millis // 60000 % 60:02}:{millis // 1000 % 60:02},{millis % 1000:03}"


def srt(entries):
    blocks = []
    for index, (start, end, text) in enumerate(entries, 1):
        body = "\n".join(
            line for line in str(text).replace("-->", "→").splitlines() if line.strip()
        )
        blocks.append(f"{index}\n{subtitle_stamp(start)} --> {subtitle_stamp(end)}\n{body}")
    return "\n\n".join(blocks) + "\n"


def findings_srt(review, rows):
    entries = []
    for row in rows:
        end = min(review.duration, max(row["end"], row["start"] + MIN_SUBTITLE_SECONDS))
        text = label(row)
        if row["suggestion"]:
            text += "\n제안: " + single_line(row["suggestion"], 300)
        entries.append((row["start"], max(end, row["start"] + 0.001), text))
    return srt(entries)


def build(review, kind, *, include_met=False, start=""):
    if kind not in FORMATS:
        raise ReviewError("INVALID_EXPORT")
    if kind == "transcript-srt":
        return srt((row["start"], row["end"], row["text"]) for row in review.transcript)
    if review.status != "COMPLETED" or not review.duration:
        raise ReviewError("REVIEW_NOT_COMPLETED")
    clock = Clock(review.media or {}, start)
    rows = findings(
        review, {"issue", "uncertain", "met"} if include_met else {"issue", "uncertain"}
    )
    if kind == "findings-srt":
        return findings_srt(review, rows)
    return {"fcpxml": fcpxml, "xmeml": xmeml, "edl": edl, "csv": table}[kind](review, clock, rows)
