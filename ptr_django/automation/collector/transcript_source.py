"""공개 영상 기본 자막. 별도 키·예산·고정 API 호스트만 사용한다."""

import math
import re
import time

import httpx

from automation.collector.research_store import stamp


class TranscriptUnavailable(Exception):
    def __init__(self, reason):
        # 공급자 예외 문구에는 영상 URL 등이 들어갈 수 있어 코드만 보존한다.
        super().__init__(reason if reason in TRANSCRIPT_REASONS else "transcript_request_failed")


TRANSCRIPT_REASONS = {
    "invalid_video_id",
    "transcript_not_configured",
    "transcript_budget_exceeded",
    "transcript_unavailable",
    "transcript_not_found",
    "transcript_disabled",
    "transcript_video_unavailable",
    "transcript_ip_blocked",
    "transcript_request_failed",
    "transcript_deadline",
    "transcript_too_large",
    "transcript_outside_language",
    "invalid_transcript",
    "invalid_transcript_source",
}


def fetch_transcript(record, key, reserve, client=None):
    video_id = record.get("video_id", "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
        raise TranscriptUnavailable("invalid_video_id")
    if not key:
        raise TranscriptUnavailable("transcript_not_configured")
    owned = client is None
    client = client or httpx.Client(timeout=30, trust_env=False, follow_redirects=False)
    try:
        reserve()
        with client.stream(
            "GET",
            "https://api.supadata.ai/v1/transcript",
            params={
                "url": "https://www.youtube.com/watch?v=" + video_id,
                "lang": "ko",
                "text": "false",
                "mode": "native",
            },
            headers={"x-api-key": key},
        ) as response:
            if response.status_code != 200:
                raise TranscriptUnavailable("transcript_unavailable")
            body = bytearray()
            for chunk in response.iter_bytes():
                body.extend(chunk)
                if len(body) > 500000:
                    raise TranscriptUnavailable("transcript_too_large")
        import json

        data = json.loads(body)
        if not str(data.get("lang", "")).lower().startswith("ko"):
            raise TranscriptUnavailable("transcript_outside_language")
        segments = data.get("content")
        if not isinstance(segments, list) or not 1 <= len(segments) <= 10000:
            raise TranscriptUnavailable("invalid_transcript")
        lines, previous = [], -1
        for segment in segments:
            text, offset = segment.get("text"), segment.get("offset")
            if (
                not isinstance(text, str)
                or not text.strip()
                or len(text) > 3000
                or type(offset) not in {int, float}
                or not math.isfinite(offset)
                or not 0 <= offset <= 43200000
                or offset < previous
            ):
                raise TranscriptUnavailable("invalid_transcript")
            previous = offset
            seconds = int(offset / 1000)
            lines.append(f"[{seconds // 60}:{seconds % 60:02d}] " + text.replace("\n", " "))
        text = (
            f"YouTube transcript\nVideo ID: {video_id}\nLanguage: ko\nCaptions: native-origin-unknown\n\n"
            + "\n".join(lines)
        )
        if len(text) > 150000:
            raise TranscriptUnavailable("transcript_too_large")
        return {
            "provider": "supadata_native",
            "video_id": video_id,
            "checked_at": stamp(),
            "text": text,
        }
    except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError):
        raise TranscriptUnavailable("transcript_request_failed") from None
    finally:
        if owned:
            client.close()


def _fetch_free_transcript(record, reserve, api=None):
    """공개 한국어 자막만 조회한다. 실패 시 유료 서비스로 전환하지 않는다."""
    import requests
    from youtube_transcript_api import YouTubeTranscriptApi
    from youtube_transcript_api._errors import YouTubeTranscriptApiException

    video_id = record.get("video_id", "")
    if not isinstance(video_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
        raise TranscriptUnavailable("invalid_video_id")

    deadline = time.monotonic() + 60

    class TimedSession(requests.Session):
        def request(self, method, url, **kwargs):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TranscriptUnavailable("transcript_deadline")
            kwargs["timeout"] = (min(10, remaining), min(20, remaining))
            kwargs["stream"] = True
            kwargs["allow_redirects"] = False
            response = super().request(method, url, **kwargs)
            try:
                body = bytearray()
                for chunk in response.iter_content(chunk_size=16384):
                    if time.monotonic() > deadline:
                        raise TranscriptUnavailable("transcript_deadline")
                    body.extend(chunk)
                    if len(body) > 2000000:
                        raise TranscriptUnavailable("transcript_too_large")
                response._content = bytes(body)
                response._content_consumed = True
                return response
            finally:
                response.close()

    session = TimedSession() if api is None else None
    if session is not None:
        session.trust_env = False
    try:
        reserve()
        fetched = (api or YouTubeTranscriptApi(http_client=session)).fetch(
            video_id, languages=["ko"]
        )
        if fetched.video_id != video_id or fetched.language_code != "ko":
            raise TranscriptUnavailable("invalid_transcript_source")
        segments = fetched.to_raw_data()
        if not isinstance(segments, list) or not 1 <= len(segments) <= 10000:
            raise TranscriptUnavailable("invalid_transcript")
        lines, previous = [], -1
        for segment in segments:
            text, start = segment.get("text"), segment.get("start")
            if (
                not isinstance(text, str)
                or not text.strip()
                or len(text) > 3000
                or type(start) not in {int, float}
                or not math.isfinite(start)
                or not 0 <= start <= 43200
                or start < previous
            ):
                raise TranscriptUnavailable("invalid_transcript")
            previous = start
            seconds = int(start)
            lines.append(f"[{seconds // 60}:{seconds % 60:02d}] " + text.replace("\n", " "))
        text = (
            f"YouTube transcript\nVideo ID: {video_id}\nLanguage: ko\nCaptions: native-origin-unknown\n\n"
            + "\n".join(lines)
        )
        if len(text) > 150000:
            raise TranscriptUnavailable("transcript_too_large")
        return {
            "provider": "youtube_native",
            "video_id": video_id,
            "checked_at": stamp(),
            "text": text,
        }
    except YouTubeTranscriptApiException as exc:
        code = {
            "RequestBlocked": "transcript_ip_blocked",
            "IpBlocked": "transcript_ip_blocked",
            "TranscriptsDisabled": "transcript_disabled",
            "NoTranscriptFound": "transcript_not_found",
            "VideoUnavailable": "transcript_video_unavailable",
        }.get(type(exc).__name__, "transcript_request_failed")
        raise TranscriptUnavailable(code) from None
    except (requests.RequestException, ValueError, TypeError, KeyError, AttributeError):
        raise TranscriptUnavailable("transcript_request_failed") from None
    finally:
        if session is not None:
            session.close()


_FREE_RUNNER = """
import json, sys
from automation.collector.transcript_source import _fetch_free_transcript, TranscriptUnavailable
try:
    result = _fetch_free_transcript(json.load(sys.stdin), lambda: None)
except TranscriptUnavailable as exc:
    result = {"error": str(exc)}
print(json.dumps(result, ensure_ascii=False))
"""


def fetch_free_transcript(record, reserve, api=None):
    """별도 프로세스로 무료 수집 전체 실행을 65초 이내 종료한다."""
    import json
    import os
    import subprocess
    import sys

    if api is not None:
        return _fetch_free_transcript(record, reserve, api=api)
    video_id = record.get("video_id", "")
    if not isinstance(video_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
        raise TranscriptUnavailable("invalid_video_id")
    reserve()
    try:
        result = subprocess.run(
            [sys.executable, "-c", _FREE_RUNNER],
            input=json.dumps({"video_id": video_id}),
            capture_output=True,
            text=True,
            env={
                name: os.environ[name]
                for name in ("PATH", "PYTHONPATH", "LANG", "LC_ALL", "PYTHONDONTWRITEBYTECODE")
                if name in os.environ
            },
            timeout=65,
            check=True,
        )
        data = json.loads(result.stdout)
        if "error" in data:
            raise TranscriptUnavailable(data["error"])
        return data
    except subprocess.TimeoutExpired:
        raise TranscriptUnavailable("transcript_deadline") from None
    except (subprocess.CalledProcessError, ValueError, TypeError):
        raise TranscriptUnavailable("transcript_request_failed") from None


class CachedTranscript:
    """성공·자막 미제공·일시 실패를 구분하고 재개 시 대기 기한 이후 재시도한다."""

    def __init__(self, cache, fetch, provider="youtube", now=None, sleep=None, min_interval=10):
        from automation.collector.research_store import utcnow

        self.cache, self.fetch, self.provider = cache, fetch, provider
        self.now = now or utcnow
        self.last_status = {}
        self.sleep = sleep or time.sleep
        if type(min_interval) not in {int, float} or not 0 <= min_interval <= 30:
            raise ValueError("invalid_transcript_interval")
        self.min_interval = min_interval if provider == "youtube" else 0

    def __call__(self, record):
        from datetime import datetime, timedelta

        from automation.automatic_contract import fingerprint

        video_id = record.get("video_id", "")
        if not isinstance(video_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
            raise TranscriptUnavailable("invalid_video_id")
        key = "transcript-v2:" + fingerprint([self.provider, video_id])
        now = self.now()
        entry = self.cache.get(key) or {}
        if entry.get("state") == "SUCCESS":
            self.last_status = {"state": "SUCCESS", "cache_hit": True}
            return entry["source"]
        cooldown = self.cache.get("transcript-cooldown:" + self.provider) or {}
        hold = cooldown or entry
        if hold.get("retry_at") and now < datetime.fromisoformat(hold["retry_at"]):
            self.last_status = {**hold, "cache_hit": True}
            raise TranscriptUnavailable(hold["reason"])
        rate_key = "transcript-rate:" + self.provider
        rate = self.cache.get(rate_key) or {}
        if self.min_interval and rate.get("next_at"):
            delay = (datetime.fromisoformat(rate["next_at"]) - now).total_seconds()
            if delay > 0:
                # 수집 요청 사이만 제한한다. 성공 캐시와 차단 대기는 추가 요청을 하지 않는다.
                self.sleep(min(self.min_interval, delay))
                now = self.now()
        self.cache.set(
            rate_key, {"next_at": (now + timedelta(seconds=self.min_interval)).isoformat()}, days=1
        )
        attempts = min(10, entry.get("attempts", 0) + 1)
        try:
            source = self.fetch(record)
        except TranscriptUnavailable as exc:
            reason = str(exc)
            permanent = reason in {
                "transcript_disabled",
                "transcript_not_found",
                "transcript_video_unavailable",
                "transcript_outside_language",
                "invalid_transcript",
                "invalid_transcript_source",
                "transcript_too_large",
                "invalid_video_id",
                "transcript_not_configured",
            }
            history_key = "transcript-block-history:" + self.provider
            block_count = 0
            if reason == "transcript_ip_blocked":
                history = self.cache.get(history_key) or {}
                block_count = min(5, history.get("blocks", 0) + 1)
                self.cache.set(history_key, {"blocks": block_count}, days=7)
            seconds = (
                min(259200, 21600 * 2 ** (block_count - 1))
                if reason == "transcript_ip_blocked"
                else (86400 if permanent else min(1800, 60 * 2 ** (attempts - 1)))
            )
            entry = {
                "state": "UNAVAILABLE" if permanent else "RETRY_PENDING",
                "reason": reason,
                "attempts": attempts,
                "provider_blocks": block_count,
                "retry_at": (now + timedelta(seconds=seconds)).isoformat(),
            }
            self.cache.set(key, entry, days=max(2, seconds / 86400 + 1))
            if reason == "transcript_ip_blocked":
                self.cache.set("transcript-cooldown:" + self.provider, entry, days=seconds / 86400)
            self.last_status = {**entry, "cache_hit": False}
            raise
        self.cache.set(key, {"state": "SUCCESS", "source": source}, days=7)
        self.last_status = {"state": "SUCCESS", "cache_hit": False}
        return source
