"""Measure how long a text stays visible: pixel change splits the window, the model reads one image per part."""

from . import media, spend
from .provider import TEXT, obj
from .storage import directory

FPS = 10
SEGMENTS = 10
MAX_SECONDS = 15


def measure(
    review, folder, start, end, text, region, *, feature, scope, reserve=None, register=None
):
    """Seconds in the original video. reserve(count) may refuse extra images before any paid call."""
    root = directory(review.pk)
    video = root / ("video" + review.video_suffix)
    rows = media.window_frames(video, folder, start, end, FPS)
    if not rows:
        raise ValueError("구간에서 화면을 추출하지 못했습니다.")
    times = [time for time, _ in rows]
    segments = media.region_segments([p for _, p in rows], times, region, limit=SEGMENTS)
    if reserve:
        reserve(len(segments))
    middles = [rows[(s["first"] + s["last"]) // 2] for s in segments]
    keep = {path for _, path in middles}
    for _, path in rows:
        if path not in keep:
            path.unlink(missing_ok=True)
    frames = []
    for index, (segment, (time, path)) in enumerate(zip(segments, middles)):
        segment["frame"] = register(time, path) if register else None
        frames.append(
            {"id": index, "time": time, "scope": "measure", "file": str(path.relative_to(root))}
        )
    schema = obj(
        segments=obj(
            **{f"S{i}": obj(visible={"type": "boolean"}, note=TEXT) for i in range(len(segments))}
        )
    )
    judged, record = spend.structured(
        review,
        feature,
        f"각 이미지의 {region} 영역에 '{text}' 문구가 읽을 수 있게 보이는지 판정하라. 이미지 i는 S{{i}}다.",
        {"text": text, "region": region},
        schema,
        frames=frames,
        scope=scope,
        max_output=1500,
    )
    step = 1 / FPS
    spans = [
        {
            "start": segment["start"],
            "end": round(segment["end"] + step, 3),
            "visible": judged["segments"][f"S{index}"]["visible"],
            "frame": segment["frame"],
        }
        for index, segment in enumerate(segments)
    ]
    shown = [s for s in spans if s["visible"]]
    return {
        # Still visible at the window end: the true exposure may be longer.
        "until_end": bool(spans and spans[-1]["visible"] and end - spans[-1]["end"] < 2 * step),
        "text": text,
        "region": region,
        "start": start,
        "end": end,
        "visible_seconds": round(sum(s["end"] - s["start"] for s in shown), 1),
        "first_visible": shown[0]["start"] if shown else None,
        "last_visible": shown[-1]["end"] if shown else None,
        "spans": spans,
        "method": f"초당 {FPS}장 샘플의 화면 변화 구간별 판정(±{step:.1f}초)",
        "usd": record.get("usd"),
    }
