"""Private files have fixed names under a server-generated UUID, never public media URLs."""

import shutil
from pathlib import Path

from django.conf import settings


def directory(review_id):
    import uuid

    return Path(settings.VIDEO_REVIEW_ROOT) / str(uuid.UUID(str(review_id)))


def remove_files(review_id):
    shutil.rmtree(directory(review_id), ignore_errors=True)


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
