from pathlib import Path

from django.conf import settings


class StorageError(Exception):
    pass


def root_path():
    return Path(settings.CREATIVE_STORAGE_ROOT).resolve()


def absolute_path(storage_key):
    root = root_path()
    path = (root / storage_key).resolve()
    if root != path and root not in path.parents:
        raise StorageError("잘못된 저장소 경로입니다.")
    return path


def save_bytes(storage_key, data):
    path = absolute_path(storage_key)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_bytes(data)
    temporary.replace(path)
    return path


def read_bytes(storage_key):
    return absolute_path(storage_key).read_bytes()


def delete_bytes(storage_key):
    try:
        absolute_path(storage_key).unlink()
    except FileNotFoundError:
        pass
