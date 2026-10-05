"""추정 분류 없이 공식 유형과 동일 공개 영상 표본으로 탐색 지표를 수집한다."""

import math
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from . import google
from .models import Channel, DiscoveryAudience, DiscoveryMetric, Video

CONTENT_TYPES = ("SHORTS", "VIDEO_ON_DEMAND")


def invalidate(channel_id):
    DiscoveryMetric.objects.filter(channel_id=channel_id).delete()


def collect_discovery(job, generation, token, end):
    from matching.audience import audience_ready

    from .sync import current_channel, normalize

    channel = current_channel(job, generation)
    if not channel or not audience_ready(channel):
        return
    start = end - timedelta(days=89)
    # 지원되는 공식 top-video 보고서에서만 콘텐츠 유형을 얻는다.
    try:
        typed = normalize(
            google.analytics(
                token,
                channel.youtube_id,
                start.isoformat(),
                end.isoformat(),
                metrics="views",
                dimensions="video,creatorContentType",
                sort="-views",
                maxResults=200,
            )
        )
    except google.ProviderError:
        with transaction.atomic():
            locked = Channel.objects.select_for_update().filter(pk=channel.pk).first()
            if locked and current_channel(job, generation):
                invalidate(channel.pk)
        raise
    types = {}
    for row in typed:
        if row.get("video"):
            types.setdefault(str(row["video"]), set()).add(row.get("creatorContentType"))
    public = list(Video.objects.filter(channel=channel).order_by("-metadata__published_at")[:50])
    cohorts = {kind: [] for kind in CONTENT_TYPES}
    for video in public:
        confirmed = types.get(video.youtube_id, set())
        kind = next(iter(confirmed)) if len(confirmed) == 1 else None
        if kind not in cohorts:
            continue
        try:
            views = int(video.metadata.get("view_count"))
        except (ValueError, TypeError):
            continue
        if views >= 0:
            cohorts[kind].append((video.youtube_id, views))
    results = {}
    failure = None
    for kind, cohort in cohorts.items():
        rows, available = [], False
        if cohort:
            try:
                # 각 유형의 같은 공개 영상 표본에 한정한다. 서로 다른 유형의
                # viewerPercentage를 합하거나 임의로 다시 정규화하지 않는다.
                rows = normalize(
                    google.analytics(
                        token,
                        channel.youtube_id,
                        start.isoformat(),
                        end.isoformat(),
                        metrics="viewerPercentage",
                        dimensions="ageGroup,gender",
                        filters="video==" + ",".join(video_id for video_id, _ in cohort),
                    )
                )
                available = bool(rows)
            except google.ProviderError as exc:
                failure = exc
        clean, seen = [], set()
        for row in rows:
            age, gender = row.get("ageGroup"), row.get("gender")
            try:
                pct = float(row.get("viewerPercentage"))
            except (TypeError, ValueError):
                available = False
                break
            cell = (age, gender)
            if (
                age
                not in (
                    "age13-17",
                    "age18-24",
                    "age25-34",
                    "age35-44",
                    "age45-54",
                    "age55-64",
                    "age65-",
                )
                or gender not in ("male", "female", "user_specified")
                or cell in seen
                or not math.isfinite(pct)
                or not 0 <= pct <= 100
            ):
                available = False
                break
            seen.add(cell)
            clean.append((age, gender, Decimal(str(pct))))
        if sum(row[2] for row in clean) > Decimal("100.01"):
            available = False
        results[kind] = (cohort, clean if available else [], available)
    with transaction.atomic():
        locked = Channel.objects.select_for_update().get(pk=channel.pk)
        if not current_channel(job, generation):
            return
        if not audience_ready(locked):
            invalidate(locked.pk)
            return
        invalidate(locked.pk)
        now = timezone.now()
        for kind, (cohort, cells, available) in results.items():
            metric = DiscoveryMetric.objects.create(
                channel=locked,
                content_type=kind,
                view_sum=sum(views for _, views in cohort),
                sample_count=len(cohort),
                generation=generation,
                collected_at=now,
                audience_at=now,
                audience_available=available,
            )
            DiscoveryAudience.objects.bulk_create(
                [
                    DiscoveryAudience(metric=metric, age_group=age, gender=gender, percentage=pct)
                    for age, gender, pct in cells
                ]
            )
        for video in public:
            kinds = types.get(video.youtube_id, set())
            video.metadata["content_type"] = next(iter(kinds)) if len(kinds) == 1 else "UNSPECIFIED"
        Video.objects.bulk_update(public, ["metadata"])
    if failure and failure.code in {"REAUTH_REQUIRED", "QUOTA_EXCEEDED"}:
        raise failure
