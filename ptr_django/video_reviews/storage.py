"""Private files have fixed names under a server-generated UUID, never public media URLs."""

import os
import shutil
from pathlib import Path

from django.conf import settings
from django.core.cache import cache

USAGE_KEY = "video-review-stored-bytes"


def directory(review_id):
    import uuid

    return Path(settings.VIDEO_REVIEW_ROOT) / str(uuid.UUID(str(review_id)))


def remove_files(review_id):
    shutil.rmtree(directory(review_id), ignore_errors=True)


def stored_bytes():
    """Bytes on disk under the review volume, derived clips and images included."""
    total, pending = 0, [settings.VIDEO_REVIEW_ROOT]
    while pending:
        try:
            with os.scandir(pending.pop()) as entries:
                for entry in entries:
                    if entry.is_dir(follow_symlinks=False):
                        pending.append(entry.path)
                    elif entry.is_file(follow_symlinks=False):
                        total += entry.stat(follow_symlinks=False).st_size
        except OSError:
            continue  # a review deleted mid-walk
    return total


def refresh_usage():
    cache.set(USAGE_KEY, stored_bytes(), timeout=1800)


def save_upload(review_id, name, upload, limit):
    from django.core.exceptions import ValidationError

    root = directory(review_id)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    size = 0
    with (root / name).open("xb") as target:
        for chunk in upload.chunks():
            size += len(chunk)
            if size > limit:
                raise ValidationError("파일이 허용 크기를 초과했습니다.")
            target.write(chunk)
    return size
