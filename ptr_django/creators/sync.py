"""보고서를 개별 수집하고 PostgreSQL 잠금으로 중복 실행을 방지한다."""

import logging
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from . import google
from .models import (
    Channel,
    MetricSnapshot,
    OAuthAttempt,
    OAuthGrant,
    PendingConnection,
    SyncJob,
    Video,
)
from .services import average_recent_views, channel_metadata, enqueue, new_lease

logger = logging.getLogger(__name__)

METRICS = "engagedViews,views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,subscribersGained,subscribersLost,likes,comments,shares"
REPORTS = {
    "daily": {"metrics": METRICS, "dimensions": "day", "sort": "day"},
    "summary": {"metrics": METRICS},
    "content": {
        "metrics": "engagedViews,views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage",
        "dimensions": "creatorContentType",
    },
    "demographics": {"metrics": "viewerPercentage", "dimensions": "ageGroup,gender"},
    "countries": {"metrics": "engagedViews,views", "dimensions": "country", "sort": "-views"},
    "devices": {"metrics": "engagedViews,views", "dimensions": "deviceType", "sort": "-views"},
    "traffic": {
        "metrics": "engagedViews,views",
        "dimensions": "insightTrafficSourceType",
        "sort": "-views",
    },
    "top_videos": {
        "metrics": METRICS,
        "dimensions": "video",
        "sort": "-views",
        "maxResults": 10,
    },
}


def normalize(data):
    headers = [column["name"] for column in data.get("columnHeaders", [])]
    return [dict(zip(headers, row)) for row in data.get("rows", [])]


def current_channel(job, generation):
    if not SyncJob.objects.filter(
        pk=job.pk, status="RUNNING", lease_token=job.lease_token, lease_until__gt=timezone.now()
    ).exists():
        return None
    return Channel.objects.filter(
        pk=job.channel_id, status="CONNECTED", data_generation=generation, grant__active=True
    ).first()


def store_report(job, generation, name, period, payload, successful):
    with transaction.atomic():
        channel = Channel.objects.select_for_update().filter(pk=job.channel_id).first()
        if not channel or not current_channel(job, generation):
            return
        snapshot = MetricSnapshot.objects.filter(
            channel=channel, report=name, period=period
        ).first()
        now = timezone.now()
        if not successful and snapshot:
            previous = snapshot.payload
            # 실패 시 이전 값의 기간과 수집 시각을 유지해 최신값으로 오인하지 않도록 한다.
            previous.update(
                {
                    "status": payload["status"],
                    "error_code": payload.get("error_code"),
                    "last_attempt_at": now.isoformat(),
                }
            )
            snapshot.payload = previous
            snapshot.save(update_fields=["payload"])
        else:
            MetricSnapshot.objects.update_or_create(
                channel=channel,
                report=name,
                period=period,
                defaults={"payload": payload, "collected_at": now},
            )
        if name == "demographics" and period == 90:
            from matching.audience import audience_ready, replace_audience_slices
            from matching.models import ChannelAudienceSlice

            if audience_ready(channel):
                replace_audience_slices(channel.pk, payload, now)
            else:
                ChannelAudienceSlice.objects.filter(channel=channel).delete()


def enrich_top_videos(job, generation, token):
    """최근 공개 영상 50개 밖의 상위 영상 제목을 별도 조회해 보고서에만 보관한다."""
    if not current_channel(job, generation):
        return
    snapshots = list(MetricSnapshot.objects.filter(channel_id=job.channel_id, report="top_videos"))
    ids = {
        str(row["video"])
        for snapshot in snapshots
        for row in snapshot.payload.get("rows", [])
        if row.get("video")
    }
    if not ids:
        return
    known = {
        video.youtube_id: video.metadata
        for video in Video.objects.filter(channel_id=job.channel_id, youtube_id__in=ids)
    }
    missing = sorted(ids - known.keys())
    if missing:
        try:
            fetched = google.data_api(
                token, "videos", part="snippet,status", id=",".join(missing[:50])
            ).get("items", [])
            known.update(
                {
                    item["id"]: {
                        "title": item.get("snippet", {}).get("title", ""),
                        "published_at": item.get("snippet", {}).get("publishedAt"),
                    }
                    for item in fetched
                    if item.get("status", {}).get("privacyStatus") == "public"
                }
            )
        except google.ProviderError as exc:
            # 제목 조회 실패는 이미 성공한 분석 보고서를 실패로 바꾸지 않는다.
            logger.warning("top video metadata unavailable: %s", exc.code)
    with transaction.atomic():
        channel = Channel.objects.select_for_update().filter(pk=job.channel_id).first()
        if not channel or not current_channel(job, generation):
            return
        for snapshot in snapshots:
            payload = snapshot.payload
            for row in payload.get("rows", []):
                metadata = known.get(str(row.get("video")), {})
                if metadata.get("title"):
                    row["title"] = metadata["title"]
                    row["published_at"] = metadata.get("published_at")
            snapshot.payload = payload
            snapshot.save(update_fields=["payload"])


@sensitive_variables()
def collect_public(job, channel, token, generation):
    data = google.data_api(
        token, "channels", part="snippet,statistics,contentDetails", id=channel.youtube_id
    )
    if not data.get("items"):
        raise google.ProviderError("CHANNEL_UNAVAILABLE")
    metadata = channel_metadata(data["items"][0])
    playlist = metadata.get("uploads_playlist")
    videos, page_token, seen_pages = [], "", {""}
    while playlist and len(videos) < 50:
        if not current_channel(job, generation):
            return
        page = {"pageToken": page_token} if page_token else {}
        uploaded = google.data_api(
            token,
            "playlistItems",
            part="contentDetails",
            playlistId=playlist,
            maxResults=50,
            **page,
        )
        ids = [item["contentDetails"]["videoId"] for item in uploaded.get("items", [])]
        if ids:
            if not current_channel(job, generation):
                return
            returned = google.data_api(
                token, "videos", part="snippet,statistics,contentDetails,status", id=",".join(ids)
            ).get("items", [])
            by_id = {item["id"]: item for item in returned}
            videos.extend(
                by_id[video_id]
                for video_id in ids
                if video_id in by_id
                and by_id[video_id].get("status", {}).get("privacyStatus") == "public"
            )
        page_token = uploaded.get("nextPageToken")
        if not page_token or len(videos) >= 50:
            break
        if page_token in seen_pages:
            raise google.ProviderError("PROVIDER_ERROR")
        seen_pages.add(page_token)
    with transaction.atomic():
        locked = Channel.objects.select_for_update().filter(pk=channel.pk).first()
        if not locked or not current_channel(job, generation):
            return
        now = timezone.now()
        locked.metadata, locked.metadata_at = metadata, now
        locked.save(update_fields=["metadata", "metadata_at"])
        locked.videos.all().delete()
        for item in videos[:50]:
            if item.get("status", {}).get("privacyStatus") != "public":
                continue
            snippet, stats = item.get("snippet", {}), item.get("statistics", {})
            Video.objects.create(
                channel=locked,
                youtube_id=item["id"],
                fetched_at=now,
                metadata={
                    "title": snippet.get("title", ""),
                    "published_at": snippet.get("publishedAt"),
                    "duration": item.get("contentDetails", {}).get("duration"),
                    "category_id": snippet.get("categoryId"),
                    "thumbnail": snippet.get("thumbnails", {}).get("medium", {}).get("url", ""),
                    "view_count": stats.get("viewCount"),
                    "like_count": stats.get("likeCount"),
                    "comment_count": stats.get("commentCount"),
                    "content_type": "UNSPECIFIED",
                },
            )
        # 평균 조회수는 영상 교체와 같은 트랜잭션에서 갱신한다. 수집 실패 시 기존값을 유지한다.
        locked.avg_views = average_recent_views(locked.videos.all())
        locked.avg_views_at = now
        locked.save(update_fields=["avg_views", "avg_views_at"])


@sensitive_variables()
def collect(job):
    channel = Channel.objects.select_related("grant").get(pk=job.channel_id)
    generation = channel.data_generation
    if not current_channel(job, generation):
        return
    token = google.access_token(channel.grant)
    public_error = ""
    try:
        collect_public(job, channel, token, generation)
    except google.ProviderError as exc:
        if exc.code in ["REAUTH_REQUIRED", "QUOTA_EXCEEDED", "CHANNEL_UNAVAILABLE"]:
            raise
        public_error = exc.code
    # 당일은 진행 중이므로 제외한다. 실제 데이터 종료일은 일별 보고서 응답으로 확인한다.
    requested_end = timezone.now().astimezone(ZoneInfo("America/Los_Angeles")).date() - timedelta(
        days=1
    )
    transient = public_error == "TRANSIENT_ERROR"
    partial = bool(public_error)
    for period in [28, 90, 365]:
        start = requested_end - timedelta(days=period - 1)
        actual_start = actual_end = None
        for name, params in REPORTS.items():
            if not current_channel(job, generation):
                return
            end = actual_end or requested_end.isoformat()
            payload = {
                "source": "YOUTUBE_ANALYTICS",
                "requested_start": start.isoformat(),
                "requested_end": requested_end.isoformat(),
                "query_end": end,
                "actual_start": actual_start,
                "actual_end": actual_end,
                "timezone": "America/Los_Angeles",
                "scope": "CHANNEL",
                "rows": [],
            }
            try:
                rows = normalize(
                    google.analytics(token, channel.youtube_id, start.isoformat(), end, **params)
                )
                if name == "daily" and rows:
                    actual_start, actual_end = rows[0]["day"], rows[-1]["day"]
                    payload.update(actual_start=actual_start, actual_end=actual_end)
                payload["rows"] = rows
                payload["status"] = "AVAILABLE" if rows else "EMPTY_OR_LIMITED"
                store_report(job, generation, name, period, payload, True)
            except google.ProviderError as exc:
                payload.update(status=exc.code, error_code=exc.code)
                store_report(job, generation, name, period, payload, False)
                if exc.code in ["REAUTH_REQUIRED", "QUOTA_EXCEEDED"]:
                    raise
                transient |= exc.code == "TRANSIENT_ERROR"
                partial = True
        # 평균 지표를 일별 평균으로 재계산하지 않고 직전 동기간 요약만 별도로 수집한다.
        # 현재 보고서의 실제 일별 범위에 맞춰 길이를 같게 하며, 실패해도 현재 수집을 보존한다.
        previous_start = (
            date.fromisoformat(actual_start) - timedelta(days=period) if actual_start else None
        )
        previous_end = (
            date.fromisoformat(actual_end) - timedelta(days=period) if actual_end else None
        )
        previous = {
            "source": "YOUTUBE_ANALYTICS",
            "scope": "CHANNEL",
            "requested_start": previous_start.isoformat() if previous_start else None,
            "requested_end": previous_end.isoformat() if previous_end else None,
            "query_end": previous_end.isoformat() if previous_end else None,
            "actual_start": None,
            "actual_end": None,
            "comparison_for_end": actual_end,
            "timezone": "America/Los_Angeles",
            "rows": [],
            "status": "EMPTY_OR_LIMITED",
        }
        if previous_start and previous_end and current_channel(job, generation):
            try:
                previous["rows"] = normalize(
                    google.analytics(
                        token,
                        channel.youtube_id,
                        previous_start.isoformat(),
                        previous_end.isoformat(),
                        metrics=METRICS,
                    )
                )
                previous["status"] = "AVAILABLE" if previous["rows"] else "EMPTY_OR_LIMITED"
                store_report(job, generation, "previous_summary", period, previous, True)
            except google.ProviderError as exc:
                previous.update(status=exc.code, error_code=exc.code)
                store_report(job, generation, "previous_summary", period, previous, False)
                if exc.code in ["REAUTH_REQUIRED", "QUOTA_EXCEEDED"]:
                    raise
                transient |= exc.code == "TRANSIENT_ERROR"
                partial = True
        else:
            store_report(job, generation, "previous_summary", period, previous, True)
    if settings.ADVERTISER_MONETIZATION_ENABLED:
        from matching.audience import audience_ready

        from .discovery_metrics import collect_discovery, invalidate

        if public_error or not audience_ready(channel):
            invalidate(channel.pk)
        else:
            collect_discovery(job, generation, token, requested_end)
    enrich_top_videos(job, generation, token)
    if transient:
        raise google.ProviderError("TRANSIENT_ERROR")
    if partial:
        raise google.ProviderError("PARTIAL_DATA")


def cleanup():
    now = timezone.now()
    threshold = now - timedelta(days=30)
    from matching.models import ChannelAudienceSlice

    ChannelAudienceSlice.objects.filter(collected_at__lte=threshold).delete()
    MetricSnapshot.objects.filter(collected_at__lte=threshold).delete()
    from .models import DiscoveryMetric

    DiscoveryMetric.objects.filter(collected_at__lte=threshold).delete()
    Video.objects.filter(fetched_at__lte=threshold).delete()
    Channel.objects.filter(metadata_at__lte=threshold).update(
        metadata={}, metadata_at=None, avg_views=None, avg_views_at=None
    )
    OAuthAttempt.objects.filter(expires_at__lt=now).delete()
    PendingConnection.objects.filter(expires_at__lt=now).delete()
    SyncJob.objects.filter(finished_at__lt=threshold).delete()
    with transaction.atomic():
        SyncJob.objects.filter(status="RUNNING", lease_until__lt=now).update(
            status="PENDING",
            lease_token=None,
            lease_until=None,
            run_at=now,
        )


def process_revocations():
    for grant in OAuthGrant.objects.filter(revoke_pending=True).filter(revoke_at__isnull=True)[:10]:
        attempt_revoke(grant)
    for grant in OAuthGrant.objects.filter(revoke_pending=True, revoke_at__lte=timezone.now())[:10]:
        attempt_revoke(grant)


@transaction.atomic
def invalidate_grant(grant_id, current_job=None):
    grant = OAuthGrant.objects.select_for_update().filter(pk=grant_id).first()
    if not grant:
        return
    affected = list(Channel.objects.filter(grant_id=grant_id).values_list("pk", flat=True))
    Channel.objects.filter(pk__in=affected).update(
        status="REAUTH_REQUIRED",
        data_generation=F("data_generation") + 1,
        metadata={},
        metadata_at=None,
        avg_views=None,
        avg_views_at=None,
        last_synced_at=None,
    )
    Video.objects.filter(channel_id__in=affected).delete()
    MetricSnapshot.objects.filter(channel_id__in=affected).delete()
    from .models import DiscoveryMetric

    DiscoveryMetric.objects.filter(channel_id__in=affected).delete()
    from matching.models import ChannelAudienceSlice

    ChannelAudienceSlice.objects.filter(channel_id__in=affected).delete()
    SyncJob.objects.filter(channel_id__in=affected, status__in=["PENDING", "RUNNING"]).exclude(
        pk=current_job
    ).delete()
    PendingConnection.objects.filter(user=grant.user).delete()
    grant.active = False
    grant.access_encrypted = grant.refresh_encrypted = ""
    grant.save(update_fields=["active", "access_encrypted", "refresh_encrypted"])


def attempt_revoke(grant):
    try:
        google.revoke(grant)
    except google.ProviderError:
        OAuthGrant.objects.filter(pk=grant.pk).update(
            revoke_at=timezone.now() + timedelta(hours=1), revoke_attempts=F("revoke_attempts") + 1
        )
        return
    # Google의 철회가 같은 주체의 다른 승인에 영향을 줄 수 있어 접근을 다시 확인한다.
    for affected_id in OAuthGrant.objects.filter(subject=grant.subject, active=True).values_list(
        "pk", flat=True
    ):
        invalidate_grant(affected_id)
    grant.delete()


def tick():
    cleanup()
    if not google.configured():
        return False
    process_revocations()
    now = timezone.now()
    for channel in Channel.objects.filter(
        status="CONNECTED", grant__active=True, next_sync_at__lte=now
    ).order_by("next_sync_at", "pk")[:100]:
        try:
            enqueue(channel.pk)
        except (google.ProviderError, Channel.DoesNotExist):
            continue
    with transaction.atomic():
        job = (
            SyncJob.objects.select_for_update(skip_locked=True)
            .filter(status="PENDING", run_at__lte=now)
            .order_by("run_at")
            .first()
        )
        if not job:
            return False
        job.status, job.lease_token = "RUNNING", new_lease()
        job.lease_until = now + timedelta(minutes=20)
        job.attempts += 1
        job.save()
    error = ""
    started_channel = Channel.objects.filter(pk=job.channel_id).first()
    if not started_channel:
        return True
    try:
        collect(job)
    except (Channel.DoesNotExist, SyncJob.DoesNotExist):
        return True
    except google.ProviderError as exc:
        error = exc.code
    except Exception:
        # 예외 문자열에 토큰이나 요청 URL이 섞일 수 있으므로 저장하지 않는다.
        error = "INTERNAL_ERROR"
    if error in ["REAUTH_REQUIRED", "TOKEN_UNAVAILABLE", "CHANNEL_UNAVAILABLE"]:
        valid_job = SyncJob.objects.filter(
            pk=job.pk,
            status="RUNNING",
            lease_token=job.lease_token,
            lease_until__gt=timezone.now(),
        ).exists()
        unchanged = Channel.objects.filter(
            pk=job.channel_id,
            grant_id=started_channel.grant_id,
            data_generation=started_channel.data_generation,
        ).exists()
        if valid_job and unchanged:
            invalidate_grant(started_channel.grant_id, current_job=job.pk)
    with transaction.atomic():
        locked = Channel.objects.select_for_update().filter(pk=job.channel_id).first()
        if (
            not locked
            or not SyncJob.objects.filter(
                pk=job.pk,
                lease_token=job.lease_token,
                status="RUNNING",
                lease_until__gt=timezone.now(),
            ).exists()
        ):
            return True
        if error in ["TRANSIENT_ERROR", "INTERNAL_ERROR"] and job.attempts < 3:
            SyncJob.objects.filter(pk=job.pk, lease_token=job.lease_token).update(
                status="PENDING",
                run_at=now + timedelta(minutes=[1, 5][job.attempts - 1]),
                lease_until=None,
                lease_token=None,
                error_code=error,
            )
        else:
            SyncJob.objects.filter(pk=job.pk, lease_token=job.lease_token).update(
                status="PARTIAL" if error == "PARTIAL_DATA" else "FAILED" if error else "DONE",
                finished_at=timezone.now(),
                error_code=error,
                lease_until=None,
                lease_token=None,
            )
            locked.next_sync_at = timezone.now() + timedelta(hours=24)
            if not error:
                locked.last_synced_at = timezone.now()
        locked.save(update_fields=["status", "next_sync_at", "last_synced_at"])
    return True
