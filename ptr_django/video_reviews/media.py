import json
import math
import os
import re
import selectors
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from xml.etree import ElementTree

from PIL import Image, ImageChops

from .errors import ReviewError

VISUAL_SCAN_VERSION = 3
MAX_VISUAL_SAMPLES = 4 * 1800 + 2
# Decoders parse untrusted files; they must not inherit the worker's service credentials.
DECODER_ENVIRONMENT = ("PATH", "LANG", "LC_ALL", "TZ")


class DocumentTreeBuilder(ElementTree.TreeBuilder):
    def __init__(self):
        super().__init__()
        self.depth = 0
        self.nodes = 0

    def start(self, tag, attrs):
        self.depth += 1
        self.nodes += 1
        if self.depth > 64 or self.nodes > 100000:
            raise ReviewError("INVALID_DOCUMENT")
        return super().start(tag, attrs)

    def end(self, tag):
        self.depth -= 1
        return super().end(tag)

    def doctype(self, name, pubid, system):
        # Parsing callbacks also reject DTDs encoded as UTF-16, not just ASCII bytes.
        raise ReviewError("INVALID_DOCUMENT")


def run(args, timeout=180):
    process = None
    try:
        process = subprocess.Popen(
            [sys.executable, str(Path(__file__).with_name("media_process.py")), *map(str, args)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            env={key: os.environ[key] for key in DECODER_ENVIRONMENT if key in os.environ},
        )
        buffers = {process.stdout: bytearray(), process.stderr: bytearray()}
        deadline = time.monotonic() + timeout
        with selectors.DefaultSelector() as selector:
            for source in buffers:
                selector.register(source, selectors.EVENT_READ)
            while selector.get_map():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(args, timeout)
                for key, _ in selector.select(min(remaining, 1)):
                    block = key.fileobj.read1(65536)
                    if not block:
                        selector.unregister(key.fileobj)
                        continue
                    buffers[key.fileobj].extend(block)
                    if sum(map(len, buffers.values())) > 1024 * 1024:
                        raise ReviewError("MEDIA_PROCESSING_FAILED")
            process.wait(timeout=max(0.01, deadline - time.monotonic()))
        if process.returncode:
            raise ReviewError("MEDIA_PROCESSING_FAILED")
        return subprocess.CompletedProcess(
            args, process.returncode, bytes(buffers[process.stdout]), bytes(buffers[process.stderr])
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ReviewError("MEDIA_PROCESSING_FAILED") from exc
    finally:
        if process:
            if process.poll() is None:
                process.kill()
            process.wait()
            process.stdout.close()
            process.stderr.close()


def ffmpeg(*args):
    return run(
        [
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-threads",
            "2",
            "-filter_threads",
            "1",
            "-y",
            *map(str, args),
        ],
        timeout=600,
    )


def probe(path):
    try:
        info = json.loads(
            run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-protocol_whitelist",
                    "file,pipe",
                    "-f",
                    "matroska" if path.suffix == ".webm" else "mov",
                    "-show_entries",
                    "format=duration:stream=codec_type,width,height",
                    "-of",
                    "json",
                    str(path),
                ]
            ).stdout
        )
        if info["format"].get("duration") in (None, "N/A"):
            # Streamed or browser-recorded WebM can omit the container duration.
            raise ReviewError("VIDEO_DURATION_UNKNOWN")
        duration = float(info["format"]["duration"])
        videos = [s for s in info["streams"] if s.get("codec_type") == "video"]
        if not videos:
            raise ReviewError("INVALID_VIDEO")
        if (
            not math.isfinite(duration)
            or not 1 <= duration <= 1800
            or not 0 < videos[0].get("width", 0) <= 4096
            or not 0 < videos[0].get("height", 0) <= 4096
            or videos[0]["width"] * videos[0]["height"] > 3840 * 2160
        ):
            raise ReviewError("VIDEO_LIMIT_EXCEEDED")
        return duration
    except (KeyError, TypeError, ValueError) as exc:
        raise ReviewError("INVALID_VIDEO") from exc


UNKNOWN_TIMING = {
    "fps": None,
    "variable": True,
    "width": None,
    "height": None,
    "start_timecode": "",
    "drop_frame": False,
}
TIMECODE = re.compile(r"^(\d{2}):([0-5]\d):([0-5]\d)([:;.,])(\d{2})$")


def rate(value):
    try:
        numerator, denominator = (int(part) for part in str(value).split("/"))
    except ValueError:
        return None
    if numerator <= 0 or denominator <= 0 or numerator / denominator > 240:
        return None
    divisor = math.gcd(numerator, denominator)
    return f"{numerator // divisor}/{denominator // divisor}"


def timing(video):
    """Frame rate and source timecode for editor exports; the decoded duration stays in probe()."""
    try:
        info = json.loads(
            run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-protocol_whitelist",
                    "file,pipe",
                    "-f",
                    "matroska" if video.suffix == ".webm" else "mov",
                    "-show_entries",
                    "format_tags=timecode:stream=codec_type,width,height,r_frame_rate,avg_frame_rate"
                    ":stream_tags=timecode",
                    "-of",
                    "json",
                    video,
                ]
            ).stdout
        )
    except ValueError as exc:
        raise ReviewError("INVALID_VIDEO") from exc
    streams = info.get("streams") or []
    stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    if stream is None:
        raise ReviewError("INVALID_VIDEO")
    average, nominal = rate(stream.get("avg_frame_rate")), rate(stream.get("r_frame_rate"))
    fps = average or nominal
    stamps = [(info.get("format") or {}).get("tags", {}).get("timecode")] + [
        s.get("tags", {}).get("timecode") for s in streams
    ]
    match = next((TIMECODE.match(t) for t in stamps if t and TIMECODE.match(t)), None)
    return {
        "fps": fps,
        "variable": average != nominal,
        "width": stream.get("width"),
        "height": stream.get("height"),
        "start_timecode": match.group(0) if match else "",
        "drop_frame": bool(match and match.group(4) in ";,"),
    }


def last_visual_sample(video, duration):
    """Audio/container tails can outlast the final decodable video frame."""
    try:
        data = json.loads(
            run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-protocol_whitelist",
                    "file,pipe",
                    "-f",
                    "matroska" if video.suffix == ".webm" else "mov",
                    "-select_streams",
                    "v:0",
                    "-show_entries",
                    "stream=duration,avg_frame_rate:stream_tags=DURATION",
                    "-of",
                    "json",
                    video,
                ]
            ).stdout
        )["streams"][0]
        end = data.get("duration")
        if end in (None, "N/A"):
            stamp = data.get("tags", {}).get("DURATION")
            if stamp:
                hours, minutes, seconds = map(float, stamp.split(":"))
                end = hours * 3600 + minutes * 60 + seconds
            else:
                end = duration
        end = float(end)
        if not math.isfinite(end) or end <= 0:
            raise ValueError("invalid video duration")
        numerator, denominator = map(float, data.get("avg_frame_rate", "0/1").split("/"))
        margin = max(0.2, 2 * denominator / numerator) if numerator > 0 and denominator > 0 else 0.2
        return max(0, min(duration, end) - margin)
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise ReviewError("INVALID_VIDEO") from exc


def document(path):
    suffix = Path(path).suffix
    try:
        if suffix in {".txt", ".md"}:
            text = Path(path).read_text(encoding="utf-8-sig")
        elif suffix == ".pdf":
            if not Path(path).read_bytes().startswith(b"%PDF-"):
                raise ReviewError("INVALID_DOCUMENT")
            try:
                text = run(["pdftotext", "-layout", str(path), "-"], timeout=30).stdout.decode(
                    "utf-8"
                )
            except ReviewError as exc:
                raise ReviewError("INVALID_DOCUMENT") from exc
        elif suffix == ".docx":
            with zipfile.ZipFile(path) as archive:
                entry = archive.getinfo("word/document.xml")
                if entry.file_size > 4 * 1024 * 1024:
                    raise ReviewError("DOCUMENT_TOO_LONG")
                xml = archive.read(entry)
                if b"<!DOCTYPE" in xml or b"<!ENTITY" in xml:
                    raise ReviewError("INVALID_DOCUMENT")
                root = ElementTree.fromstring(
                    xml, parser=ElementTree.XMLParser(target=DocumentTreeBuilder())
                )
                ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
                paragraphs, length = [], 0
                for paragraph in root.iter(ns + "p"):
                    value = "".join(paragraph.itertext())
                    length += len(value) + bool(paragraphs)
                    if length > 30000:
                        raise ReviewError("DOCUMENT_TOO_LONG")
                    paragraphs.append(value)
                text = "\n".join(paragraphs)
        else:
            raise ReviewError("INVALID_DOCUMENT")
    except (UnicodeError, OSError, KeyError, zipfile.BadZipFile, ElementTree.ParseError) as exc:
        raise ReviewError("INVALID_DOCUMENT") from exc
    text = text.strip()
    if len(text) < 20:
        raise ReviewError("DOCUMENT_TEXT_REQUIRED")
    if len(text) > 30000:
        raise ReviewError("DOCUMENT_TOO_LONG")
    return text


def audio(video, output):
    streams = json.loads(
        run(
            [
                "ffprobe",
                "-v",
                "error",
                "-protocol_whitelist",
                "file,pipe",
                "-f",
                "matroska" if video.suffix == ".webm" else "mov",
                "-select_streams",
                "a:0",
                "-show_entries",
                "stream=index",
                "-of",
                "json",
                video,
            ]
        ).stdout
    ).get("streams", [])
    if not streams:
        return False
    ffmpeg(
        "-protocol_whitelist",
        "file,pipe",
        "-f",
        "matroska" if video.suffix == ".webm" else "mov",
        "-i",
        video,
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-b:a",
        "48k",
        output,
    )
    if output.stat().st_size > 24 * 1024 * 1024:
        raise ReviewError("AUDIO_TOO_LARGE")
    return True


def sample_images(video, pattern, times, *, start=0, duration, first=0):
    """Decode once per segment, using the same 4 Hz clock as visual_times."""
    if not times:
        return

    def balanced(items):
        if len(items) == 1:
            return items[0]
        middle = len(items) // 2
        return f"({balanced(items[:middle])})+({balanced(items[middle:])})"

    # FFmpeg's expression parser has a nesting limit; a left-associated sum of
    # hundreds of samples fails even though the video and image budget are valid.
    expression = balanced([f"eq(n,{round(t * 4)})" for t in times])
    ffmpeg(
        "-ss",
        start,
        "-protocol_whitelist",
        "file,pipe",
        "-f",
        "matroska" if video.suffix == ".webm" else "mov",
        "-i",
        video,
        "-an",
        "-t",
        duration,
        "-vf",
        f"fps=4,select='{expression}',scale=1280:720:force_original_aspect_ratio=decrease",
        "-fps_mode",
        "vfr",
        "-frames:v",
        len(times),
        "-start_number",
        first,
        pattern,
    )


def extract(review, root, output):
    """Local visual changes plus periodic samples, in original-video coordinates."""
    video = root / ("video" + review.video_suffix)
    frames = []
    started = time.monotonic()
    for index, segment in enumerate(review.segments):
        if time.monotonic() - started > 1000:
            raise ReviewError("MEDIA_PROCESSING_FAILED")
        start, end = segment["start"], segment["end"]
        clip = output / f"clip-{index}.mp4"
        ffmpeg(
            "-ss",
            start,
            "-protocol_whitelist",
            "file,pipe",
            "-f",
            "matroska" if video.suffix == ".webm" else "mov",
            "-i",
            video,
            "-t",
            end - start,
            "-map",
            "0:v:0",
            "-map",
            "0:a:0?",
            "-vf",
            "scale=960:540:force_original_aspect_ratio=decrease:force_divisible_by=2",
            "-c:v",
            "libx264",
            "-threads",
            "2",
            "-pix_fmt",
            "yuv420p",
            "-preset",
            "veryfast",
            "-crf",
            "25",
            "-c:a",
            "aac",
            "-movflags",
            "+faststart",
            clip,
        )
        samples = visual_times(clip, output, end - start, max_gap=10)
        first = len(frames)
        sample_images(
            video, output / "frame-%d.jpg", samples, start=start, duration=end - start, first=first
        )
        if any(not (output / f"frame-{first + i}.jpg").is_file() for i in range(len(samples))):
            raise ReviewError("MEDIA_PROCESSING_FAILED")
        for position in samples:
            frames.append(
                {
                    "time": round(start + position, 3),
                    # These are point observations, never evidence of continuous display.
                    "start": round(start + position, 3),
                    "end": round(start + position, 3),
                    "scope": "ad",
                    "segment": index,
                }
            )
    context = {0.1, max(0.1, review.duration - 0.2)}
    for segment in review.segments:
        context.update(
            {max(0.1, segment["start"] - 8), min(review.duration - 0.1, segment["end"] + 8)}
        )
    last_sample = last_visual_sample(video, review.duration)
    for position in sorted({min(position, last_sample) for position in context}):
        segment_index = next(
            (i for i, row in enumerate(review.segments) if row["start"] <= position < row["end"]),
            -1,
        )
        frames.append(
            {
                "time": position,
                "start": position,
                "end": position,
                "scope": "ad" if segment_index >= 0 else "context",
                "segment": segment_index,
            }
        )
    for index, frame in enumerate(frames):
        if time.monotonic() - started > 1000:
            raise ReviewError("MEDIA_PROCESSING_FAILED")
        frame.update({"id": index, "file": str((output / f"frame-{index}.jpg").relative_to(root))})
        if (root / frame["file"]).is_file():
            continue
        ffmpeg(
            "-ss",
            frame["time"],
            "-protocol_whitelist",
            "file,pipe",
            "-f",
            "matroska" if video.suffix == ".webm" else "mov",
            "-i",
            video,
            "-frames:v",
            "1",
            "-vf",
            "scale=1280:720:force_original_aspect_ratio=decrease",
            root / frame["file"],
        )
        if not (root / frame["file"]).is_file():
            raise ReviewError("MEDIA_PROCESSING_FAILED")
    return sorted(frames, key=lambda f: (f["time"], f["id"]))


def visual_times(video, output, duration, max_gap=60, limit=MAX_VISUAL_SAMPLES):
    """Scan at 4 Hz; localized tile changes also catch small overlays on a static shot.

    Bounded RGB chunks (~104 MB per 10 min), constant image memory. Never silently
    truncate changes to fit the image budget. This is not full-frame/OCR coverage.
    """
    raw = output / "visual-scan.rgb"
    width, height, fps, chunk_seconds = 160, 90, 4, 600
    selected, anchor = [], None
    try:
        for chunk_start in range(0, math.ceil(duration), chunk_seconds):
            chunk_duration = min(chunk_seconds, duration - chunk_start)
            ffmpeg(
                "-ss",
                chunk_start,
                "-protocol_whitelist",
                "file,pipe",
                "-f",
                "matroska" if video.suffix == ".webm" else "mov",
                "-i",
                video,
                "-an",
                "-t",
                chunk_duration,
                "-vf",
                f"fps={fps},scale={width}:{height}",
                "-pix_fmt",
                "rgb24",
                "-f",
                "rawvideo",
                raw,
            )
            with raw.open("rb") as source:
                index = 0
                while data := source.read(width * height * 3):
                    if (
                        len(data) != width * height * 3
                        or index > math.ceil(chunk_duration * fps) + 1
                    ):
                        raise ReviewError("MEDIA_PROCESSING_FAILED")
                    position = min(chunk_start + index / fps, max(0, duration - 0.01))
                    image = Image.frombytes("RGB", (width, height), data)
                    changed = (
                        anchor is None
                        or ImageChops.difference(image, anchor)
                        .convert("L")
                        .resize((16, 9), Image.Resampling.BOX)
                        .getextrema()[1]
                        >= 3
                    )
                    if changed or position - selected[-1] >= max_gap:
                        selected.append(position)
                        anchor = image
                        if len(selected) > limit:
                            raise ReviewError("VISUAL_COVERAGE_LIMIT")
                    index += 1
            raw.unlink(missing_ok=True)
        if not selected:
            raise ReviewError("MEDIA_PROCESSING_FAILED")
        return selected
    finally:
        raw.unlink(missing_ok=True)


def overview(review, root, output):
    video = root / ("video" + review.video_suffix)
    frames = []
    times = visual_times(video, output, review.duration)
    sample_images(video, output / "overview-%d.jpg", times, duration=review.duration)
    final_time = last_visual_sample(video, review.duration)
    if final_time - times[-1] > 0.125:
        times.append(final_time)
    for index, position in enumerate(times):
        target = output / f"overview-{index}.jpg"
        if not target.is_file():
            ffmpeg(
                "-ss",
                position,
                "-protocol_whitelist",
                "file,pipe",
                "-f",
                "matroska" if video.suffix == ".webm" else "mov",
                "-i",
                video,
                "-frames:v",
                "1",
                "-vf",
                "scale=1280:720:force_original_aspect_ratio=decrease",
                target,
            )
        if not target.is_file():
            raise ReviewError("MEDIA_PROCESSING_FAILED")
        frames.append(
            {
                "id": index,
                "time": position,
                "scope": "overview",
                "file": str(target.relative_to(root)),
            }
        )
    return sorted(frames, key=lambda f: (f["time"], f["id"]))


REGIONS = {
    "full": (0, 0, 1, 1),
    "top": (0, 0, 1, 1 / 3),
    "bottom": (0, 2 / 3, 1, 1),
    "left": (0, 0, 0.5, 1),
    "right": (0.5, 0, 1, 1),
    "center": (0.25, 0.25, 0.75, 0.75),
}


def window_frames(video, output, start, end, fps, *, width=640, height=360):
    """JPEG samples of one bounded window; times are seconds in the original video."""
    output.mkdir(parents=True, exist_ok=True, mode=0o700)
    pattern = output / "sample-%03d.jpg"
    ffmpeg(
        "-ss",
        f"{start:.3f}",
        "-protocol_whitelist",
        "file,pipe",
        "-f",
        "matroska" if video.suffix == ".webm" else "mov",
        "-i",
        video,
        "-an",
        "-t",
        f"{end - start:.3f}",
        "-vf",
        f"fps={fps},scale={width}:{height}:force_original_aspect_ratio=decrease",
        "-q:v",
        "4",
        pattern,
    )
    files = sorted(output.glob("sample-*.jpg"))
    return [(round(start + i / fps, 3), path) for i, path in enumerate(files)]


def region_segments(paths, times, region, *, threshold=6.0, limit=10):
    """Split a sample run where the chosen screen region changes; pixel math only, no AI."""
    left, top, right, bottom = REGIONS[region]
    previous, changes = None, []
    for index, path in enumerate(paths):
        with Image.open(path) as image:
            w, h = image.size
            crop = image.convert("L").crop(
                (int(left * w), int(top * h), max(1, int(right * w)), max(1, int(bottom * h)))
            )
            crop = crop.resize((96, max(1, int(96 * crop.height / max(1, crop.width)))))
        if previous is not None:
            difference = ImageChops.difference(crop, previous)
            pixels = difference.getdata()
            changes.append((sum(pixels) / max(1, len(pixels)), index))
        previous = crop
    cuts = sorted(i for value, i in sorted(changes, reverse=True)[: limit - 1] if value > threshold)
    bounds = [0, *cuts, len(paths)]
    return [
        {"first": a, "last": b - 1, "start": times[a], "end": times[b - 1]}
        for a, b in zip(bounds, bounds[1:])
        if b > a
    ]
