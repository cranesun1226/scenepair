"""공개 YouTube 주소에서 영상 ID만 추출한다. 외부 요청은 하지 않는다."""

import re
from urllib.parse import parse_qs, urlsplit

VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}\Z")
YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}
YOUTUBE_VIDEO_URL_RE = (
    r"^https?://(?:(?:www\.|m\.|music\.)?youtube\.com/"
    r"(?:watch\?(?:[^#]*&)?v=[A-Za-z0-9_-]{11}(?:[&#]|$)|"
    r"(?:shorts|embed|live|v)/[A-Za-z0-9_-]{11}(?:/?(?:[?#]|$)))|"
    r"(?:www\.)?youtu\.be/[A-Za-z0-9_-]{11}(?:/?(?:[?#]|$)))"
)


def canonical_identity_expression():
    """Immutable generated marker; old-slot URL/ID writes update it in PostgreSQL."""
    from django.db.models import BooleanField, Case, F, Value, When
    from django.db.models.functions import Concat

    return Case(
        When(
            url=Concat(Value("https://www.youtube.com/watch?v="), F("video_id")),
            video_id__regex=r"^[A-Za-z0-9_-]{11}$",
            then=Value(True),
        ),
        default=Value(False),
        output_field=BooleanField(),
    )


def public_video_q(prefix=""):
    """Normal URLs use a stored predicate with planner statistics; exceptions keep URL policy."""
    from django.db.models import F, Q, Value
    from django.db.models.functions import Concat

    return Q(**{prefix + "video_identity_current": True}) | (
        Q(**{prefix + "video_identity_current": False})
        & ~Q(
            **{
                prefix + "url": Concat(
                    Value("https://www.youtube.com/watch?v="), F(prefix + "video_id")
                ),
            }
        )
        & Q(**{prefix + "url__iregex": YOUTUBE_VIDEO_URL_RE})
    )


def canonical_video_id(value):
    try:
        parsed = urlsplit(value or "")
        if parsed.scheme.lower() not in {"http", "https"} or parsed.username or parsed.password:
            return None
        host = (parsed.hostname or "").lower()
        if host in {"youtu.be", "www.youtu.be"}:
            video_id = parsed.path.strip("/").split("/")[0]
        elif host in YOUTUBE_HOSTS:
            if parsed.path == "/watch":
                video_id = parse_qs(parsed.query).get("v", [""])[0]
            else:
                parts = parsed.path.strip("/").split("/")
                video_id = (
                    parts[1]
                    if len(parts) == 2 and parts[0] in {"shorts", "embed", "live", "v"}
                    else ""
                )
        else:
            return None
        return video_id if VIDEO_ID.fullmatch(video_id) else None
    except (ValueError, TypeError):
        return None


def public_video_url(value):
    """공개 영상 링크에는 영상 ID와 유효한 재생 시각만 남긴다."""
    video_id = canonical_video_id(value)
    if not video_id:
        return None
    from urllib.parse import urlencode

    parsed = urlsplit(value)
    query = {"v": video_id}
    timestamp = parse_qs(parsed.query).get("t", [""])[0]
    if timestamp and re.fullmatch(r"[0-9hms]{1,24}", timestamp):
        query["t"] = timestamp
    return "https://www.youtube.com/watch?" + urlencode(query)
