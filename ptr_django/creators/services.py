"""소유권 확인, 채널 연결과 데이터 삭제를 처리한다."""

import uuid
from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from . import google
from .models import Channel, OAuthAttempt, OAuthGrant, PendingConnection, SyncJob


def average_recent_views(videos):
    """수집 영상의 공개 누적 조회수 평균. 유효값이 없으면 None이다.

    쇼츠·롱폼을 나누지 않은 채널 단위 추정치라 CPV 분모로만 쓰고 성과를 보장하지 않는다.
    """
    counts = []
    for video in videos:
        try:
            count = int((video.metadata or {}).get("view_count"))
        except (TypeError, ValueError):
            continue
        if count >= 0:
            counts.append(count)
    if not counts:
        return None
    return sum(counts) // len(counts)


def channel_metadata(item):
    snippet = item.get("snippet", {})
    stats = item.get("statistics", {})
    return {
        "title": snippet.get("title", ""),
        "description": snippet.get("description", ""),
        "thumbnail": snippet.get("thumbnails", {}).get("default", {}).get("url", ""),
        "country": snippet.get("country"),
        "subscriber_count": (
            stats.get("subscriberCount") if not stats.get("hiddenSubscriberCount") else None
        ),
        "video_count": stats.get("videoCount"),
        "view_count": stats.get("viewCount"),
        "uploads_playlist": item.get("contentDetails", {})
        .get("relatedPlaylists", {})
        .get("uploads"),
    }


@sensitive_variables()
def verified_channels(token):
    response = google.data_api(
        token, "channels", part="snippet,statistics,contentDetails", mine="true", maxResults=50
    )
    items = response.get("items", [])
    if not items:
        raise google.ProviderError("NO_CHANNEL")
    verified = []
    end = (timezone.now().date() - timedelta(days=3)).isoformat()
    for item in items:
        # 분석 결과가 비어 있어도 소유자 권한의 요청이 성공하면 연결할 수 있다.
        google.analytics(token, item["id"], end, end, "views")
        verified.append(item)
    return verified


@transaction.atomic
@sensitive_variables()
def connect_channels(user, tokens, identity, items, target=None):
    now = timezone.now()
    ids = [item["id"] for item in items]
    if Channel.objects.filter(youtube_id__in=ids).exclude(user=user).exists():
        raise google.ProviderError("CHANNEL_CONFLICT")
    target_channel = None
    if target:
        target_channel = Channel.objects.select_for_update().filter(pk=target, user=user).first()
        if not target_channel or (
            target_channel.youtube_id and target_channel.youtube_id not in ids
        ):
            raise google.ProviderError("WRONG_CHANNEL")
    # 채널별 승인이 반환될 수 있어 subject만으로 토큰을 덮어쓰지 않는다.
    grant = OAuthGrant.objects.create(
        user=user,
        subject=identity["sub"],
        scopes=tokens.get("scope", "").split(),
        access_encrypted=google.encrypt(tokens["access_token"]),
        refresh_encrypted=google.encrypt(tokens["refresh_token"])
        if tokens.get("refresh_token")
        else "",
        expires_at=now + timedelta(seconds=int(tokens.get("expires_in", 3600))),
    )
    old_grants = set()
    for item in items:
        channel = (
            Channel.objects.select_for_update().filter(user=user, youtube_id=item["id"]).first()
        )
        if not channel and target_channel and not target_channel.youtube_id:
            channel, target_channel = target_channel, None
        if not channel:
            channel = Channel(user=user, next_sync_at=now)
        if channel.grant_id:
            old_grants.add(channel.grant_id)
            if (
                not grant.refresh_encrypted
                and channel.grant.active
                and channel.grant.subject == identity["sub"]
            ):
                grant.refresh_encrypted = channel.grant.refresh_encrypted
                grant.save(update_fields=["refresh_encrypted"])
        channel.grant = grant
        channel.youtube_id = item["id"]
        channel.metadata = channel_metadata(item)
        channel.metadata_at = now
        channel.status = "CONNECTED"
        channel.next_sync_at = now
        channel.data_generation += 1
        channel.save()
        # 재승인 전 실행 결과는 generation과 lease 검사로 폐기한다.
        channel.jobs.filter(status__in=["PENDING", "RUNNING"]).delete()
        SyncJob.objects.create(channel=channel, run_at=now)
    # 재승인으로 교체한 토큰을 철회하면 새로운 승인까지 만료될 수 있다.
    OAuthGrant.objects.filter(pk__in=old_grants, channels__isnull=True).delete()


@transaction.atomic
def enqueue(channel_id, user=None, manual=False):
    channel = Channel.objects.select_for_update().get(pk=channel_id)
    if user and channel.user_id != user.pk:
        raise google.ProviderError("NOT_FOUND")
    if channel.status != "CONNECTED" or not channel.grant_id or not channel.grant.active:
        raise google.ProviderError("REAUTH_REQUIRED")
    active = channel.jobs.filter(status__in=["PENDING", "RUNNING"]).first()
    if active:
        return active
    now = timezone.now()
    if (
        manual
        and channel.last_requested_at
        and channel.last_requested_at > now - timedelta(minutes=10)
    ):
        raise google.ProviderError("SYNC_COOLDOWN")
    if manual:
        channel.last_requested_at = now
    channel.next_sync_at = now + timedelta(hours=24)
    channel.save(update_fields=["last_requested_at", "next_sync_at"])
    return SyncJob.objects.create(channel=channel, run_at=now)


class ChannelHasOffers(Exception):
    """제안 기록이 있는 채널은 완전히 삭제할 수 없다."""


def remove_channel(channel_id, user, keep_placeholder=False, protect_offers=False):
    with transaction.atomic():
        channel = Channel.objects.select_for_update().get(pk=channel_id, user=user)
        if protect_offers:
            from matching.models import InquiryThread, MatchOffer

            if MatchOffer.objects.filter(channel=channel).exists() or InquiryThread.objects.filter(channel=channel).exists():
                raise ChannelHasOffers
        PendingConnection.objects.filter(user=user).delete()
        OAuthAttempt.objects.filter(user=user, consumed=False).delete()
        grant_id = channel.grant_id
        channel.jobs.all().delete()
        channel.videos.all().delete()
        channel.snapshots.all().delete()
        if keep_placeholder:
            from matching.models import ChannelAudienceSlice, CollaborationProfile

            ChannelAudienceSlice.objects.filter(channel=channel).delete()
            CollaborationProfile.objects.filter(channel=channel).update(
                analytics_consent_version="", analytics_consented_at=None
            )
            channel.grant = None
            channel.youtube_id = None
            channel.metadata = {}
            channel.metadata_at = None
            channel.avg_views = None
            channel.avg_views_at = None
            channel.last_synced_at = None
            channel.status = "PAUSED"
            channel.data_generation += 1
            channel.save()
        else:
            channel.delete()
        if grant_id and not Channel.objects.filter(grant_id=grant_id).exists():
            OAuthGrant.objects.filter(pk=grant_id).update(
                active=False, revoke_pending=True, updated_at=timezone.now()
            )
    # 네트워크 철회는 worker에서 재시도하며, 로컬 수집은 위 트랜잭션에서 즉시 중지한다.


@transaction.atomic
def scrub_channel_for_withdrawal(channel_id, user):
    """거래 기록이 남은 채널의 수집 데이터·토큰만 파기하고 골격은 남긴다."""
    channel = Channel.objects.select_for_update().get(pk=channel_id, user=user)
    PendingConnection.objects.filter(user=user).delete()
    OAuthAttempt.objects.filter(user=user, consumed=False).delete()
    grant_id = channel.grant_id
    channel.jobs.all().delete()
    channel.videos.all().delete()
    channel.snapshots.all().delete()
    from matching.models import ChannelAudienceSlice, CollaborationProfile

    ChannelAudienceSlice.objects.filter(channel=channel).delete()
    CollaborationProfile.objects.filter(channel=channel).update(
        analytics_consent_version="", analytics_consented_at=None
    )
    channel.grant = None
    channel.youtube_id = None
    channel.metadata = {}
    channel.metadata_at = None
    channel.avg_views = None
    channel.avg_views_at = None
    channel.last_synced_at = None
    channel.status = "WITHDRAWN"
    channel.data_generation += 1
    channel.save()
    if grant_id and not Channel.objects.filter(grant_id=grant_id).exists():
        OAuthGrant.objects.filter(pk=grant_id).update(
            active=False, revoke_pending=True, updated_at=timezone.now()
        )


def new_lease():
    return uuid.uuid4()
