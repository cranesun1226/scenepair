"""공유 캐시는 메시지 변경 신호만 담는다. 접근 권한과 본문은 항상 DB에서 확인한다."""

import uuid

from django.conf import settings
from django.core.cache import cache
from django.db import transaction

ROOM_RECHECK_SECONDS = 6


class RoomEventChecks:
    def __init__(self):
        self.version = None
        self.checked_at = float("-inf")

    def due(self, version, now):
        return (
            version is None
            or version != self.version
            or now - self.checked_at >= ROOM_RECHECK_SECONDS
        )

    def checked(self, version, rows, now):
        # 100개 이상 밀렸으면 다음 tick에도 이어서 가져온다.
        self.version = version if rows is None or len(rows) < 100 else None
        self.checked_at = now


def room_version(offer_id):
    # 프로세스 내 캐시는 다른 worker의 변경을 볼 수 없으므로 기존 DB 조회로 폴백한다.
    if settings.CACHES["default"]["BACKEND"] != "django_redis.cache.RedisCache":
        return None
    key = f"room-events:{offer_id}"
    try:
        version = cache.get(key)
        if version is not None:
            return version
        if cache.add(key, "initial", timeout=600) is None:
            return None
        return cache.get(key)
    except Exception:
        return None


def signal_room_change(offer_id):
    if not offer_id:
        return
    try:
        cache.set(f"room-events:{offer_id}", uuid.uuid4().hex, timeout=600)
    except Exception:
        # 캐시 장애나 구 슬롯의 직접 기록도 주기적인 DB 재검사에서 회수한다.
        pass


def signal_after_commit(offer_id, using=None):
    if offer_id:
        transaction.on_commit(lambda: signal_room_change(offer_id), using=using)
