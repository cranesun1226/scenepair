"""인증과 제안의 상태 전이를 운영 화면과 사용자 API에 공통 적용한다."""

from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

from creators.models import Channel

from .constants import SHARED_FIELDS as SHARED_FIELDS
from .models import (
    CollaborationProfile,
    ContactPreference,
    MatchOffer,
    Notification,
    OperationLog,
)
from .validation import clean_fee_range

VISIBLE_OFFERS = {"APPLIED", "INTERESTED", "SELECTED", "CONFIRMED"}


def notify(user, surface, text, target=""):
    if user is not None and user.is_active:
        return Notification.objects.create(user=user, surface=surface, text=text, target=target)


def log(actor, action, business=None, offer=None, advertiser=None):
    OperationLog.objects.create(
        actor=actor,
        action=action,
        business=business,
        offer=offer,
        directory_entry=advertiser or (offer.advertiser if offer else None),
    )


# 읽기 전용 집계의 캐시 유효기간. 상태 전이는 시그널로 즉시 무효화한다.
REPUTATION_TIMEOUT = 60


def _creator_reputation_key(channel_id):
    return f"reputation:creator:v1:{channel_id}"


def _business_reputation_key(business_id):
    return f"reputation:business:v1:{business_id}"


def invalidate_creator_reputation(channel_id):
    if channel_id:
        cache.delete(_creator_reputation_key(channel_id))


def invalidate_business_reputation(business_id):
    if business_id:
        cache.delete(_business_reputation_key(business_id))


def creator_reputation_map(channels):
    """채널 목록의 완료·진행 건수를 캐시 적중분 외에는 한 쿼리로 센다."""
    ids = [channel.pk for channel in channels]
    found = cache.get_many([_creator_reputation_key(pk) for pk in ids])
    missing = [pk for pk in ids if _creator_reputation_key(pk) not in found]
    if missing:
        rows = (
            MatchOffer.objects.filter(channel_id__in=missing)
            .values("channel_id")
            .annotate(
                completed=Count("pk", filter=Q(progress="SETTLED")),
                active=Count("pk", filter=Q(status="CONFIRMED") & ~Q(progress="SETTLED")),
            )
        )
        fresh = {
            row["channel_id"]: {
                "completed_collabs": row["completed"],
                "active_collabs": row["active"],
            }
            for row in rows
        }
        for pk in missing:
            fresh.setdefault(pk, {"completed_collabs": 0, "active_collabs": 0})
        cache.set_many(
            {_creator_reputation_key(pk): value for pk, value in fresh.items()},
            timeout=REPUTATION_TIMEOUT,
        )
        found.update({_creator_reputation_key(pk): value for pk, value in fresh.items()})
    return {pk: found[_creator_reputation_key(pk)] for pk in ids}


def business_reputation_map(businesses):
    ids = [business.pk for business in businesses]
    rows = (
        MatchOffer.objects.filter(advertiser__linked_business_id__in=ids)
        .values("advertiser__linked_business_id")
        .annotate(
            completed=Count("pk", filter=Q(progress="SETTLED")),
            active=Count(
                "pk", filter=Q(status="CONFIRMED", closed_at=None) & ~Q(progress="SETTLED")
            ),
        )
    )
    result = {pk: {"completed_collabs": 0, "active_collabs": 0} for pk in ids}
    for row in rows:
        result[row["advertiser__linked_business_id"]] = {
            "completed_collabs": row["completed"],
            "active_collabs": row["active"],
        }
    return result


def creator_reputation(channel):
    """광고주가 후보를 비교하는 읽기 전용 완료·진행 건수."""
    return creator_reputation_map([channel])[channel.pk]


def business_reputation(business):
    """인플루언서가 광고주를 고르는 읽기 전용 완료·진행 건수."""
    return business_reputation_map([business])[business.pk]


def cpv(amount, avg_views):
    """확정가 ÷ 평균 조회수(원/회, 소수 첫째 자리). 분모가 없으면 None이다."""
    if not amount or not avg_views:
        return None
    return round(amount / avg_views, 1)


def channel_participating(channel):
    """기존 제안·지원의 참여 자격."""
    return CollaborationProfile.objects.filter(
        channel=channel, consented_at__isnull=False, prices__isnull=False
    ).exists()


def channel_listed(channel):
    """등록 후 탈퇴 전까지 노출. OAuth 수집 상태로 숨기지 않는다."""
    try:
        return channel.user.is_active and channel.collaboration.onboarded_at is not None
    except CollaborationProfile.DoesNotExist:
        return False


def channel_discoverable(channel):
    """새 협업 자격. 디렉터리 노출(channel_listed)과 구분한다."""
    if channel.status != "CONNECTED" or not channel_listed(channel):
        return False
    profile = channel.collaboration
    return profile.consented_at is not None and bool(profile.prices.all())


def participating_channel_ids(channels):
    """채널 목록의 참여 자격을 한 쿼리로 판정한다. 목록 조회 전용이다."""
    ids = [channel.pk for channel in channels]
    if not ids:
        return set()
    return set(
        CollaborationProfile.objects.filter(
            channel_id__in=ids, consented_at__isnull=False, prices__isnull=False
        ).values_list("channel_id", flat=True)
    )


def ensure_sourceable(offer):
    from .advertiser_services import require_collaboration_member

    require_collaboration_member(offer)
    if not channel_discoverable(offer.channel):
        raise ValidationError("채널 연결과 매칭 참여 동의를 확인해 주세요.")
    clean_fee_range(
        {"proposed_fee_min": offer.proposed_fee_min, "proposed_fee_max": offer.proposed_fee_max},
        "proposed_fee",
        "제안 보수",
    )
    if not offer.expires_at or offer.expires_at <= timezone.now():
        raise ValidationError("미래의 응답 기한이 필요합니다.")


@transaction.atomic
def publish_offer(offer_id, actor):
    offer = (
        MatchOffer.objects.select_for_update(of=("self",))
        .select_related("advertiser__linked_business__user", "channel")
        .get(pk=offer_id)
    )
    if offer.status != "DRAFT":
        raise ValidationError("운영 초안만 발송할 수 있습니다.")
    Channel.objects.select_for_update().get(pk=offer.channel_id)
    ensure_sourceable(offer)
    offer.status = "SENT"
    offer.save(update_fields=["status", "updated_at"])
    notify(
        offer.channel.user,
        "creator",
        "새 협업 제안이 도착했습니다. 조건을 확인하고 응답해 주세요.",
        target=f"offer:{offer.pk}",
    )
    log(actor, "비공개 섭외 제안 발송", offer=offer)


@transaction.atomic
def confirm_if_approved(offer):
    from .advertiser_services import require_collaboration_member

    if (
        offer.status == "SELECTED"
        and offer.terms_version > 0
        and offer.business_approved_version == offer.creator_approved_version == offer.terms_version
    ):
        require_collaboration_member(offer)
        offer.status = "CONFIRMED"
        offer.confirmed_at = timezone.now()
        offer.save()
        notify(
            offer.business.user,
            "business",
            "인플루언서와 최종 조건이 확정되었습니다.",
            target=f"offer:{offer.pk}",
        )
        notify(
            offer.channel.user,
            "creator",
            "광고주와 최종 조건이 확정되었습니다.",
            target=f"offer:{offer.pk}",
        )


def email_ready():
    return settings.MATCHING_EMAIL_ENABLED and bool(settings.EMAIL_HOST)


def dispatch_notifications():
    if email_ready():
        dispatch_emails()


def dispatch_emails():
    from django.core.mail import send_mail

    # 행 잠금으로 worker 중복 발송을 막고 실패는 원문 없이 재시도한다.
    for _ in range(30):
        with transaction.atomic():
            notification = (
                Notification.objects.select_for_update(skip_locked=True)
                .filter(email_status="PENDING")
                .filter(notification_due("next_email_at"))
                .order_by("created_at")
                .first()
            )
            if not notification:
                return
            preference = ContactPreference.objects.filter(user=notification.user).first()
            if (
                not preference
                or not preference.email_enabled
                or not preference.email_verified
                or not preference.email
            ):
                notification.email_status = "SKIPPED"
            else:
                try:
                    count = send_mail(
                        "[포투런] 새로운 진행 안내가 있습니다",
                        "새로운 인증·매칭 안내가 있습니다. 로그인 후 상세 내용을 확인해 주세요.\n"
                        + notification_url(notification),
                        settings.DEFAULT_FROM_EMAIL,
                        [preference.email],
                    )
                    if count != 1:
                        raise ValueError
                    notification.email_status = "SENT"
                except Exception:
                    notification.email_attempts += 1
                    notification.email_status = (
                        "FAILED" if notification.email_attempts >= 5 else "PENDING"
                    )
                    notification.next_email_at = timezone.now() + timedelta(
                        minutes=2**notification.email_attempts
                    )
            notification.save()


def surface_url(surface):
    return settings.ADVERTISER_SITE_URL if surface == "business" else settings.INFLUENCER_SITE_URL


def notification_url(notification):
    """알림 타깃에 맞는 콘솔 딥링크. 본문에는 화면 주소만 담고 내용은 담지 않는다."""
    base = surface_url(notification.surface)
    target = notification.target or ""
    if target.startswith(("offer:", "inquiry:", "session:")):
        return f"{base}/?tab=workspace&thread={target}"
    if target == "profile":
        if notification.surface == "business":
            return f"{base}/?tab=company"
        return f"{base}/?tab=channel&channelTab=profile"
    if target == "settings":
        return f"{base}/?tab=settings"
    return base + "/"


def notification_due(field):
    from django.db.models import Q

    return Q(**{field + "__isnull": True}) | Q(**{field + "__lte": timezone.now()})


def refresh_publications():
    """공개 단계 협업 영상의 조회수·좋아요·댓글을 모은다.

    채널 동기화가 모은 Video 행을 먼저 쓰고, 없으면 인플루언서 승인 토큰으로
    YouTube Data API를 호출한다. 6시간마다 다시 집계한다.
    """
    from creators import google

    from . import rooms
    from .models import Publication

    now = timezone.now()
    stale = now - timedelta(hours=6)
    candidates = (
        Publication.objects.select_related("offer__channel__grant")
        .filter(offer__progress=MatchOffer.Progress.LIVE, video_id__gt="")
        .filter(Q(metrics_at__isnull=True) | Q(metrics_at__lte=stale))
        .order_by("metrics_at")[:20]
    )
    for publication in candidates:
        channel = publication.offer.channel
        stats = None
        video = channel.videos.filter(youtube_id=publication.video_id).first()
        if video:
            stats = {
                "views": video.metadata.get("view_count"),
                "likes": video.metadata.get("like_count"),
                "comments": video.metadata.get("comment_count"),
            }
            stats = {
                key: int(value) for key, value in stats.items() if str(value).isdigit()
            } or None
        elif channel.grant_id and channel.grant.active and google.configured():
            try:
                token = google.access_token(channel.grant)
                items = (
                    google.data_api(
                        token, "videos", part="statistics", id=publication.video_id
                    ).get("items")
                    or []
                )
                raw = items[0].get("statistics", {}) if items else {}
                if raw:
                    stats = {
                        "views": int(raw.get("viewCount", 0)),
                        "likes": int(raw.get("likeCount", 0)),
                        "comments": int(raw.get("commentCount", 0)),
                    }
            except google.ProviderError:
                stats = None
        first = not publication.metrics and bool(stats)
        if stats:
            publication.metrics = {
                "views": stats.get("views", 0),
                "likes": stats.get("likes", 0),
                "comments": stats.get("comments", 0),
            }
        # 실패해도 시각을 올려 같은 영상을 매 틱 재시도하지 않는다.
        publication.metrics_at = now
        publication.save(update_fields=["metrics", "metrics_at"])
        if first:
            metrics = publication.metrics
            rooms.record(
                publication.offer,
                "공개 영상 성과 집계를 시작했습니다. "
                f"조회수 {metrics['views']:,}회 · 좋아요 {metrics['likes']:,} · 댓글 {metrics['comments']:,}",
            )


def housekeeping():
    from accounts.models import KakaoAttempt, WithdrawalRecord
    from compliance.advertiser_policy import (
        YOUTUBE_ORIGIN_ACTION,
        YOUTUBE_ORIGIN_ACTIONS,
        remember_youtube_origin,
    )
    from compliance.retention import purge_expired

    from .legacy_automatic_profiles import (
        LEGACY_AUTOMATIC_ORIGIN_ACTION,
        LEGACY_MANUAL_ORIGIN_ACTION,
        LEGACY_PUBLICATION_ACTION,
        LEGACY_PUBLICATION_REASON,
        remember_legacy_automatic_origins,
        remember_legacy_manual_origins,
    )

    purge_expired()

    now = timezone.now()
    KakaoAttempt.objects.filter(expires_at__lt=now).delete()
    Notification.objects.filter(created_at__lt=now - timedelta(days=90)).delete()
    WithdrawalRecord.objects.filter(created_at__lt=now - timedelta(days=365)).delete()
    # Only the static, non-personal source tombstone survives while its entry exists.
    # Ordinary audit rows (including same-action rows with actor/content) still expire.
    static_origin = Q(
        action__in=[
            YOUTUBE_ORIGIN_ACTION,
            LEGACY_AUTOMATIC_ORIGIN_ACTION,
            LEGACY_MANUAL_ORIGIN_ACTION,
        ],
        directory_entry__isnull=False,
        actor__isnull=True,
        business__isnull=True,
        offer__isnull=True,
        reason="",
    )
    expired = OperationLog.objects.filter(created_at__lt=now - timedelta(days=365 * 3))
    # 자동 출처 표식이 있어도 이후의 독립 수동 관리를 자동 전용으로 되돌리지 않는다.
    remember_legacy_manual_origins(
        company_ids=expired.filter(
            Q(action__in=["광고주 기업 등록", "광고주 기업 수정"])
            | (Q(action=LEGACY_PUBLICATION_ACTION) & ~Q(reason=LEGACY_PUBLICATION_REASON)),
            directory_entry__isnull=False,
        )
        .order_by("directory_entry_id")
        .values_list("directory_entry_id", flat=True)
        .distinct()
    )
    # 자동 공개만으로 생긴 이전 법인은 원문 전환 뒤 새 제안을 받지 않는다.
    # 운영자 권한이 없어도 개인 로그 삭제 전에 내용 없는 출처 사실을 보존한다.
    remember_legacy_automatic_origins(
        company_ids=expired.filter(
            action=LEGACY_PUBLICATION_ACTION,
            reason=LEGACY_PUBLICATION_REASON,
            directory_entry__isnull=False,
        )
        .order_by("directory_entry_id")
        .values_list("directory_entry_id", flat=True)
        .distinct()
    )
    # Existing review audits already prove origin. At their normal expiry, preserve
    # only that fact before deleting the personal audit; do not copy its contents.
    for entry_id in (
        expired.filter(action__in=YOUTUBE_ORIGIN_ACTIONS, directory_entry__isnull=False)
        .exclude(
            static_origin,
        )
        .order_by("directory_entry_id")
        .values_list("directory_entry_id", flat=True)
        .distinct()
    ):
        with transaction.atomic():
            remember_youtube_origin(entry_id)
    expired.exclude(static_origin).delete()
    ids = MatchOffer.objects.filter(
        closed_at=None, status__in=["APPLIED", "SENT", "COUNTER", "INTERESTED"], expires_at__lte=now
    ).values_list("pk", flat=True)
    for pk in ids.iterator():
        with transaction.atomic():
            offer = (
                MatchOffer.objects.select_for_update(of=("self",))
                .select_related("advertiser__linked_business__user", "channel__user")
                .filter(
                    pk=pk,
                    closed_at=None,
                    status__in=["APPLIED", "SENT", "COUNTER", "INTERESTED"],
                    expires_at__lte=now,
                )
                .first()
            )
            if not offer:
                continue
            offer.status = "EXPIRED"
            offer.save(update_fields=["status", "updated_at"])
            notify(
                offer.channel.user,
                "creator",
                "제안의 검토 기한이 지났습니다.",
                target=f"offer:{offer.pk}",
            )
            notify(
                offer.business.user if offer.business else None,
                "business",
                "검토 기한이 지난 제안이 종료되었습니다.",
                target=f"offer:{offer.pk}",
            )
