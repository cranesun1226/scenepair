"""인증과 제안의 상태 전이를 운영 화면과 사용자 API에 공통 적용한다."""

from datetime import timedelta
from urllib.parse import urlsplit

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import (
    Block,
    Campaign,
    ContactPreference,
    MatchOffer,
    Notification,
    OperationLog,
)

FREE_DOMAINS = {
    "gmail.com",
    "googlemail.com",
    "naver.com",
    "daum.net",
    "hanmail.net",
    "kakao.com",
    "nate.com",
    "outlook.com",
    "hotmail.com",
    "live.com",
    "yahoo.com",
    "yahoo.co.kr",
    "icloud.com",
    "me.com",
    "proton.me",
    "protonmail.com",
    "aol.com",
    "mail.com",
}
VISIBLE_OFFERS = {"APPLIED", "INTERESTED", "SELECTED", "CONFIRMED"}
ACTIVE_CAMPAIGNS = {"RECEIVED", "NEEDS_INFO", "SOURCING", "PROPOSED", "NEGOTIATING"}
SHARED_FIELDS = {"summary", "audience"}


def corporate_domain(email, website):
    validate_email(email)
    domain = email.rsplit("@", 1)[1].lower().encode("idna").decode()
    parsed = urlsplit(website)
    host = (parsed.hostname or "").lower().encode("idna").decode()
    if host.startswith("www."):
        host = host[4:]
    if (
        parsed.scheme not in ["http", "https"]
        or parsed.username
        or domain in FREE_DOMAINS
        or domain != host
    ):
        raise ValidationError(
            "회사 사이트와 이메일의 도메인이 일치해야 합니다. 회사 이메일이 없으면 자료 검수를 신청해 주세요."
        )
    return domain


def notify(user, surface, text, target=""):
    return Notification.objects.create(
        user=user, surface=surface, text=text, target=target
    )


def log(actor, action, campaign=None, business=None):
    OperationLog.objects.create(actor=actor, action=action, campaign=campaign, business=business)


def blocked_between(first_id, second_id):
    """어느 한쪽이라도 차단했으면 신규 접촉을 막는다. 기존 기록은 유지한다."""
    if not first_id or not second_id or first_id == second_id:
        return False
    return Block.objects.filter(
        Q(user_id=first_id, blocked_user_id=second_id)
        | Q(user_id=second_id, blocked_user_id=first_id)
    ).exists()


def creator_reputation(channel):
    """기업이 후보를 비교하는 읽기 전용 완료·진행 건수."""
    base = MatchOffer.objects.filter(channel=channel)
    return {
        "completed_collabs": base.filter(progress="SETTLED").count(),
        "active_collabs": base.filter(status="CONFIRMED").exclude(progress="SETTLED").count(),
    }


def business_reputation(business):
    """크리에이터가 캠페인을 고르는 읽기 전용 완료·진행 건수."""
    campaigns = Campaign.objects.filter(business=business)
    return {
        "completed_campaigns": campaigns.filter(status="COMPLETED").count(),
        "active_campaigns": campaigns.filter(status__in=ACTIVE_CAMPAIGNS).count(),
    }


def ensure_sourceable(offer):
    if offer.campaign.mode == "DIRECT":
        raise ValidationError("직접 거래 캠페인은 크리에이터 지원을 사용합니다.")
    if not offer.campaign.business.verified or offer.campaign.status not in ACTIVE_CAMPAIGNS:
        raise ValidationError("인증된 기업의 진행 중인 요청만 섭외할 수 있습니다.")
    if (
        offer.channel.status != "CONNECTED"
        or not hasattr(offer.channel, "collaboration")
        or not offer.channel.collaboration.available
    ):
        raise ValidationError("채널 연결과 매칭 참여 동의를 확인해 주세요.")
    if offer.expires_at <= timezone.now() or offer.proposed_fee <= 0:
        raise ValidationError("미래의 응답 기한과 양수의 제안 보수가 필요합니다.")


@transaction.atomic
def publish_offer(offer_id, actor):
    candidate = MatchOffer.objects.get(pk=offer_id)
    Campaign.objects.select_for_update().get(pk=candidate.campaign_id)
    offer = (
        MatchOffer.objects.select_for_update(of=("self",))
        .select_related("campaign__business", "channel")
        .get(pk=offer_id)
    )
    if offer.status != "DRAFT":
        raise ValidationError("운영 초안만 발송할 수 있습니다.")
    ensure_sourceable(offer)
    offer.status = "SENT"
    offer.save(update_fields=["status", "updated_at"])
    notify(
        offer.channel.user,
        "creator",
        "새 캠페인 제안이 도착했습니다. 조건을 확인하고 참여 의향을 알려주세요.",
        target=f"offer:{offer.pk}",
    )
    log(actor, "비공개 섭외 제안 발송", campaign=offer.campaign)


@transaction.atomic
def confirm_if_approved(offer):
    if (
        offer.status == "SELECTED"
        and offer.terms_version > 0
        and offer.business_approved_version == offer.creator_approved_version == offer.terms_version
    ):
        offer.status = "CONFIRMED"
        offer.confirmed_at = timezone.now()
        offer.save()
        campaign = Campaign.objects.select_for_update().get(pk=offer.campaign_id)
        campaign.status = "AGREED"
        campaign.published_at = None
        if campaign.mode == "DIRECT":
            campaign.public_note = "양쪽이 최종 조건을 확인했습니다. 계약과 지급은 외부에서 진행하며 완료 여부를 기록해 주세요."
            campaign.next_update_at = None
        else:
            campaign.public_note = "양쪽이 최종 조건을 확인했습니다. 계약과 지급은 외부에서 진행하며 포투런이 완료 여부를 확인합니다."
            campaign.next_update_at = timezone.now() + timedelta(days=3)
        campaign.save()
        for other in campaign.offers.exclude(pk=offer.pk).exclude(
            status__in=["DECLINED", "WITHDRAWN", "EXPIRED"]
        ):
            other.status = "WITHDRAWN"
            other.save(update_fields=["status", "updated_at"])
            notify(
                other.channel.user,
                "creator",
                "캠페인의 다른 후보와 조건이 확정되어 이번 제안이 종료되었습니다.",
                target=f"offer:{other.pk}",
            )
        notify(
            campaign.business.user,
            "business",
            "유튜버와 최종 조건이 확정되었습니다. 거래 조건을 확인해 주세요.",
            target=f"offer:{offer.pk}",
        )
        notify(
            offer.channel.user,
            "creator",
            "기업과 최종 조건이 확정되었습니다. 거래 조건을 확인해 주세요.",
            target=f"offer:{offer.pk}",
        )


def safe_document(upload):
    if not upload or upload.size > 5 * 1024 * 1024 or upload.size == 0:
        raise ValidationError("5MB 이하의 PDF·PNG·JPG 자료를 첨부해 주세요.")
    content = upload.read()
    if content.startswith(b"%PDF-") and upload.name.lower().endswith(".pdf"):
        content_type = "application/pdf"
    elif content.startswith(b"\x89PNG\r\n\x1a\n") and upload.name.lower().endswith(".png"):
        content_type = "image/png"
    elif content.startswith(b"\xff\xd8\xff") and upload.name.lower().endswith((".jpg", ".jpeg")):
        content_type = "image/jpeg"
    else:
        raise ValidationError("PDF·PNG·JPG 파일만 제출할 수 있습니다.")
    # 원본 파일명에 개인정보나 경로가 포함될 수 있어 저장하지 않는다.
    extension = {"application/pdf": "pdf", "image/png": "png", "image/jpeg": "jpg"}[content_type]
    return content, content_type, "기업인증자료." + extension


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
    return (
        settings.ADVERTISER_SITE_URL
        if surface == "business"
        else settings.INFLUENCER_SITE_URL
    )


def notification_url(notification):
    """알림 타깃에 맞는 콘솔 딥링크. 본문에는 화면 주소만 담고 내용은 담지 않는다."""
    base = surface_url(notification.surface)
    target = notification.target or ""
    if target.startswith("offer:"):
        return f"{base}/?tab=workspace&thread={target}"
    if target.startswith("campaign:"):
        campaign_id = target.split(":", 1)[1]
        return f"{base}/?tab=requests&request={campaign_id}"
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

    채널 동기화가 모은 Video 행을 먼저 쓰고, 없으면 유튜버 승인 토큰으로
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
        elif (
            channel.grant_id
            and channel.grant.active
            and google.configured()
        ):
            try:
                token = google.access_token(channel.grant)
                items = google.data_api(
                    token, "videos", part="statistics", id=publication.video_id
                ).get("items") or []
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

    from .models import CorporateEmailChallenge, VerificationDocument

    now = timezone.now()
    KakaoAttempt.objects.filter(expires_at__lt=now).delete()
    CorporateEmailChallenge.objects.filter(expires_at__lt=now).delete()
    VerificationDocument.objects.filter(business__reviewed_at__lt=now - timedelta(days=30)).exclude(
        business__status="IN_REVIEW"
    ).delete()
    Notification.objects.filter(created_at__lt=now - timedelta(days=90)).delete()
    WithdrawalRecord.objects.filter(created_at__lt=now - timedelta(days=365)).delete()
    OperationLog.objects.filter(created_at__lt=now - timedelta(days=365 * 3)).delete()
    for offer in MatchOffer.objects.filter(
        status__in=["APPLIED", "SENT", "COUNTER", "INTERESTED"], expires_at__lt=now
    ):
        with transaction.atomic():
            Campaign.objects.select_for_update().get(pk=offer.campaign_id)
            changed = MatchOffer.objects.filter(
                pk=offer.pk, status__in=["APPLIED", "SENT", "COUNTER", "INTERESTED"]
            ).update(status="EXPIRED")
            if changed:
                if offer.status == "APPLIED":
                    notify(
                        offer.channel.user,
                        "creator",
                        "캠페인 지원의 검토 기한이 지났습니다. 다른 캠페인에 지원해 보세요.",
                        target=f"offer:{offer.pk}",
                    )
                    notify(
                        offer.campaign.business.user,
                        "business",
                        "검토하지 않은 캠페인 지원이 만료되었습니다.",
                        target=f"offer:{offer.pk}",
                    )
                    continue
                direct = (
                    offer.source == "BUSINESS_SOURCED"
                    and offer.campaign.mode == "DIRECT"
                )
                notify(
                    offer.channel.user,
                    "creator",
                    "기업 직접 제안의 응답 기한이 지났습니다. 기업이 다시 제안하면 응답할 수 있습니다."
                    if direct
                    else "캠페인 제안의 응답 기한이 지났습니다. 필요한 경우 포투런에 재협의를 요청해 주세요.",
                    target=f"offer:{offer.pk}",
                )
                if direct and offer.status in ["SENT", "COUNTER"]:
                    notify(
                        offer.campaign.business.user,
                        "business",
                        "크리에이터가 응답하지 않아 직접 제안이 만료되었습니다.",
                        target=f"offer:{offer.pk}",
                    )
                if offer.status == "INTERESTED":
                    notify(
                        offer.campaign.business.user,
                        "business",
                        "직접 제안한 후보의 유효기간이 지났습니다. 필요하면 다시 제안해 주세요."
                        if direct
                        else "후보 제안의 유효기간이 지났습니다. 포투런이 진행 조건을 다시 확인합니다.",
                        target=f"offer:{offer.pk}",
                    )
