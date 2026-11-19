"""Map a revised cut onto the earlier one and find what changed. Pixel and text math only."""

import bisect
import re
from difflib import SequenceMatcher

from PIL import Image, ImageChops, ImageStat

from . import media

STEP = 0.5
WIDTH, HEIGHT = 64, 36
GRID = (8, 6)
SEARCH = 2.0
# Mean absolute difference (0-255) with a uniform brightness shift counted at half weight.
MATCH = 14.0
# Largest mean difference of one of 8x6 screen blocks; a caption or banner change shows here.
LOCAL = 18.0
FLAT = 6.0
PAD = 0.5


class Thumb:
    __slots__ = ("image", "mean", "key", "spread")

    def __init__(self, image):
        self.image = image
        pixels = image.tobytes()
        self.mean = sum(pixels) / len(pixels)
        self.spread = sum(abs(p - self.mean) for p in pixels) / len(pixels)
        coarse = image.resize((16, 9), Image.Resampling.BOX).tobytes()
        self.key = bytes(1 if p > self.mean else 0 for p in coarse)


def signatures(video, output, duration):
    """One grayscale thumbnail every STEP seconds."""
    raw = output / f"align-{video.stem}.gray"
    media.ffmpeg(
        "-protocol_whitelist",
        "file,pipe",
        "-f",
        "matroska" if video.suffix == ".webm" else "mov",
        "-i",
        video,
        "-an",
        "-vf",
        f"fps={1 / STEP},scale={WIDTH}:{HEIGHT}",
        "-pix_fmt",
        "gray",
        "-f",
        "rawvideo",
        raw,
    )
    try:
        data = raw.read_bytes()
    finally:
        raw.unlink(missing_ok=True)
    size = WIDTH * HEIGHT
    rows = [
        Thumb(Image.frombytes("L", (WIDTH, HEIGHT), data[offset : offset + size]))
        for offset in range(0, len(data) - size + 1, size)
    ]
    return rows[: int(duration / STEP) + 1]


def distance(a, b):
    """Overall difference; a uniform brightness shift (color grading) counts at half weight."""
    total = ImageStat.Stat(ImageChops.difference(a.image, b.image)).mean[0]
    shift = abs(a.mean - b.mean)
    return max(0.0, total - shift) + shift / 2


def local(a, b):
    """Largest block difference, so a small overlay change is not averaged away."""
    blocks = ImageChops.difference(a.image, b.image).resize(GRID, Image.Resampling.BOX)
    return blocks.getextrema()[1]


def words(text):
    return re.sub(r"[^\w]+", " ", text.lower()).split()


def transcript_anchors(old, new):
    """(new_time, old_time) pairs for unchanged speech, plus new-time ranges whose speech changed."""
    old_words = [(w, row["start"], row["end"]) for row in old for w in words(row["text"])]
    new_words = [(w, row["start"], row["end"]) for row in new for w in words(row["text"])]
    matcher = SequenceMatcher(
        None, [w for w, *_ in old_words], [w for w, *_ in new_words], autojunk=False
    )
    anchors, changed = [], []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal" and i2 - i1 >= 3:
            for i, j in ((i1, j1), (i2 - 1, j2 - 1)):
                anchors.append((new_words[j][1], old_words[i][1]))
        elif tag in {"replace", "insert"} and j2 > j1:
            changed.append((new_words[j1][1], new_words[j2 - 1][2]))
    return anchors, changed


def visual_anchors(old, new):
    """Offsets from thumbnails that occur exactly once in each cut and are not flat."""

    def keys(rows):
        found = {}
        for index, row in enumerate(rows):
            if row.spread < FLAT:
                continue
            found.setdefault(row.key, []).append(index)
        return {key: idx[0] for key, idx in found.items() if len(idx) == 1}

    old_keys, new_keys = keys(old), keys(new)
    return [
        (j * STEP, old_keys[key] * STEP)
        for key, j in new_keys.items()
        if key in old_keys and distance(old[old_keys[key]], new[j]) < MATCH
    ]


def offsets(anchors):
    anchors = sorted(set(anchors))
    times = [t for t, _ in anchors]

    def offset(t):
        if not anchors:
            return 0.0
        i = bisect.bisect_left(times, t)
        near = min(
            (anchors[k] for k in (i - 1, i) if 0 <= k < len(anchors)),
            key=lambda a: abs(a[0] - t),
        )
        return near[0] - near[1]

    return offset


def merge(ranges, duration):
    merged = []
    for start, end in sorted(ranges):
        start, end = max(0.0, start - PAD), min(duration, end + PAD)
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return [{"start": round(a, 2), "end": round(b, 2)} for a, b in merged if b > a]


def align(old_video, new_video, output, old_duration, new_duration, old_transcript, new_transcript):
    old = signatures(old_video, output, old_duration)
    new = signatures(new_video, output, new_duration)
    speech, speech_changed = transcript_anchors(old_transcript, new_transcript)
    offset = offsets(speech + visual_anchors(old, new))
    radius = int(SEARCH / STEP)
    mapping, changed = [], list(speech_changed)
    for j, row in enumerate(new):
        guess = int(round((j * STEP - offset(j * STEP)) / STEP))
        best = None
        for i in range(max(0, guess - radius), min(len(old), guess + radius + 1)):
            score = distance(old[i], row)
            if best is None or score < best[0]:
                best = (score, i)
        if best and best[0] < MATCH:
            # Same footage stays mapped even when an overlay on it changed.
            mapping.append([round(j * STEP, 2), round(best[1] * STEP, 2)])
            if local(old[best[1]], row) >= LOCAL:
                changed.append((j * STEP, (j + 1) * STEP))
        else:
            mapping.append([round(j * STEP, 2), None])
            changed.append((j * STEP, (j + 1) * STEP))
    matched = sum(1 for _, t in mapping if t is not None)
    return {
        "step": STEP,
        "mapping": mapping,
        "changed": merge(changed, new_duration),
        "matched_ratio": round(matched / len(mapping), 3) if mapping else 0.0,
        "old_duration": old_duration,
    }


def to_new(comparison, start, end):
    """Map an old-cut range onto the new cut; None when that footage no longer exists."""
    hits = [
        t2
        for t2, t1 in comparison["mapping"]
        if t1 is not None and start - STEP / 2 <= t1 <= end + STEP / 2
    ]
    if not hits:
        return None
    return {"start": min(hits), "end": max(hits) if max(hits) > min(hits) else min(hits)}


def overlaps(ranges, start, end):
    return any(r["start"] <= end and start <= r["end"] for r in ranges)
