"""Fail an enabled release before cutover when local review prerequisites are missing."""

import os
import shutil

from django.conf import settings
from django.core.checks import Error, Tags, register


@register(Tags.compatibility, deploy=True)
def review_configuration(app_configs, **kwargs):
    if not settings.VIDEO_REVIEW_ENABLED:
        return []
    errors = []
    if not settings.VIDEO_REVIEW_OPENAI_API_KEY:
        errors.append(Error("검수 전용 API 키가 필요합니다.", id="video_reviews.E001"))
    if settings.VIDEO_REVIEW_TRANSCRIPTION_MODEL != "whisper-1":
        errors.append(
            Error("시간 근거를 지원하는 whisper-1 전사가 필요합니다.", id="video_reviews.E002")
        )
    if any(not shutil.which(tool) for tool in ("ffmpeg", "ffprobe", "pdftotext")):
        errors.append(Error("검수용 영상·문서 변환 도구가 필요합니다.", id="video_reviews.E003"))
    try:
        ready = (
            settings.VIDEO_REVIEW_STORAGE_LIMIT_BYTES > 0
            and os.access(settings.VIDEO_REVIEW_ROOT, os.W_OK | os.X_OK)
            and shutil.disk_usage(settings.VIDEO_REVIEW_ROOT).free >= 512 * 1024**2
        )
    except OSError:
        ready = False
    if not ready:
        errors.append(
            Error(
                "비공개 검수 저장소의 쓰기 권한과 여유 공간이 필요합니다.", id="video_reviews.E004"
            )
        )
    return errors
