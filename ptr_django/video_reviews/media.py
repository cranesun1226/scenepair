import json
import math
import re
import selectors
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from xml.etree import ElementTree

from .errors import ReviewError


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
        duration = float(info["format"]["duration"])
        videos = [s for s in info["streams"] if s.get("codec_type") == "video"]
        if not videos or not any(s.get("codec_type") == "audio" for s in info["streams"]):
            raise ReviewError("VIDEO_AUDIO_REQUIRED")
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


def extract(review, root, output):
    """Scene boundaries plus periodic samples; all times remain in original-video coordinates."""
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
            "0:a:0",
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
        scenes = run(
            [
                "ffmpeg",
                "-nostdin",
                "-hide_banner",
                "-threads",
                "2",
                "-filter_threads",
                "1",
                "-i",
                str(clip),
                "-vf",
                "scale=240:-2,select='gt(scene,0.3)',showinfo",
                "-an",
                "-f",
                "null",
                "-",
            ],
            timeout=180,
        )
        cuts = (
            [0.0]
            + [float(t) for t in re.findall(rb"pts_time:([\d.]+)", scenes.stderr)]
            + [end - start]
        )
        boundaries = sorted(set(round(t, 3) for t in cuts if 0 <= t <= end - start))
        for left, right in zip(boundaries, boundaries[1:]):
            if right <= left:
                continue
            parts = math.ceil((right - left) / 20)
            for part in range(parts):
                a = start + left + (right - left) * part / parts
                b = start + left + (right - left) * (part + 1) / parts
                frames.append(
                    {
                        "time": round((a + b) / 2, 3),
                        "start": round(a, 3),
                        "end": round(b, 3),
                        "scope": "ad",
                        "segment": index,
                    }
                )
    if len(frames) > 64:
        raise ReviewError("TOO_MANY_SCENES")
    context = {0.1, max(0.1, review.duration - 0.2)}
    for segment in review.segments:
        context.update(
            {max(0.1, segment["start"] - 8), min(review.duration - 0.1, segment["end"] + 8)}
        )
    for position in sorted(context):
        frames.append(
            {
                "time": position,
                "start": position,
                "end": position,
                "scope": "context",
                "segment": -1,
            }
        )
    for index, frame in enumerate(frames):
        if time.monotonic() - started > 1000:
            raise ReviewError("MEDIA_PROCESSING_FAILED")
        frame.update({"id": index, "file": str((output / f"frame-{index}.jpg").relative_to(root))})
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
    return frames
