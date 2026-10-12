"""작은 배치로 발굴 채널을 등록·배정한다. 원문/연락처는 보관하지 않는다."""

import re
import uuid
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import YouTubeChannelCandidate

CHANNEL_ID = re.compile(r"UC[A-Za-z0-9_-]{22}")


def register(rows, source, *, limit=500):
    if not isinstance(rows, list) or len(rows) > limit:
        raise ValidationError("채널 목록 크기를 확인해 주세요.")
    merged = {}
    for row in rows:
        if (
            not isinstance(row, dict)
            or not isinstance(row.get("channel_id"), str)
            or not CHANNEL_ID.fullmatch(row["channel_id"])
        ):
            raise ValidationError("채널 식별자를 확인해 주세요.")
        hint = row.get("language_hint", "unknown")
        if hint not in {"ko", "unknown", "outside"}:
            raise ValidationError("채널 언어를 확인해 주세요.")
        prior = merged.get(row["channel_id"])
        merged[row["channel_id"]] = "ko" if hint == "ko" or prior == "ko" else hint
    now = timezone.now()
    created = [
        YouTubeChannelCandidate(
            channel_id=k,
            source=source,
            language_hint=v,
            priority=(0 if source == "existing-paid" else 1) if v == "ko" else 2,
            next_scan_at=now,
        )
        for k, v in merged.items()
    ]
    with transaction.atomic():
        YouTubeChannelCandidate.objects.bulk_create(created, ignore_conflicts=True, batch_size=500)
        korean = [k for k, v in merged.items() if v == "ko"]
        YouTubeChannelCandidate.objects.filter(channel_id__in=korean).exclude(
            language_hint="ko"
        ).update(language_hint="ko", priority=1, next_scan_at=now)
        if source == "existing-paid":
            YouTubeChannelCandidate.objects.filter(channel_id__in=korean).update(priority=0)
    return len(merged)


@transaction.atomic
def claim_channels(limit=50, exclude=()):
    # channels.list의 ID 묶음 크기에 맞춘 전송 단위이며 총 수집 상한이 아니다.
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValidationError("채널 전송 단위를 확인해 주세요.")
    if (
        not isinstance(exclude, (list, tuple))
        or len(exclude) > 50
        or any(not isinstance(c, str) or not CHANNEL_ID.fullmatch(c) for c in exclude)
    ):
        raise ValidationError("진행 중 채널 식별자를 확인해 주세요.")
    now = timezone.now()
    rows = list(
        YouTubeChannelCandidate.objects.select_for_update(skip_locked=True)
        .filter(language_hint__in=("ko", "unknown"), next_scan_at__lte=now)
        .filter(Q(claim_until__isnull=True) | Q(claim_until__lte=now))
        .exclude(channel_id__in=exclude)
        .order_by("priority", "next_scan_at", "channel_id")[:limit]
    )
    for row in rows:
        row.claim_token = uuid.uuid4()
        row.claim_until = now + timedelta(hours=1)
    YouTubeChannelCandidate.objects.bulk_update(rows, ["claim_token", "claim_until"])
    return [
        {
            "channel_id": r.channel_id,
            "token": str(r.claim_token),
            "backfill": r.last_backfill_at is None,
        }
        for r in rows
    ]


def complete_channel(body):
    channel_id, token = body.get("channel_id"), body.get("token")
    if not isinstance(channel_id, str) or not CHANNEL_ID.fullmatch(channel_id):
        raise ValidationError("채널 식별자를 확인해 주세요.")
    if not isinstance(token, str):
        raise ValidationError("채널 배정 토큰을 확인해 주세요.")
    try:
        token = uuid.UUID(token)
    except ValueError:
        raise ValidationError("채널 배정 토큰을 확인해 주세요.") from None
    state = body.get("state")
    if state not in {"complete", "unavailable"} or type(body.get("backfill", False)) is not bool:
        raise ValidationError("채널 수집 상태를 확인해 주세요.")
    now = timezone.now()
    values = {
        "status": "ACTIVE" if state == "complete" else "UNAVAILABLE",
        "last_scan_at": now,
        "next_scan_at": now + timedelta(days=1 if state == "complete" else 30),
        "claim_token": None,
        "claim_until": None,
    }
    if body.get("backfill") and state == "complete":
        values["last_backfill_at"] = now
    return YouTubeChannelCandidate.objects.filter(channel_id=channel_id, claim_token=token).update(
        **values
    )
