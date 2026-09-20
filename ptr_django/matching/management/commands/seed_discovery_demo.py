"""양방향 탐색 확인용 데모 데이터를 만든다. 로컬 DEBUG 전용이다."""

from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from creators.models import Channel, CreatorProfile
from matching.models import BusinessAccount, Campaign, CollaborationProfile
from matching.services import ACTIVE_CAMPAIGNS


class Command(BaseCommand):
    help = "탐색 탭 확인용 데모 기업·캠페인·채널을 만든다. DEBUG에서만 실행된다."

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("seed_discovery_demo는 DEBUG 환경에서만 실행할 수 있습니다.")
        now = timezone.now()
        brand_user, _ = get_user_model().objects.get_or_create(username="demo-brand")
        business, _ = BusinessAccount.objects.get_or_create(
            user=brand_user,
            defaults={
                "name": "데모 기업",
                "website": "https://demo-brand.example.com",
                "representative": "데모 담당자",
                "login_email": "demo@demo-brand.example.com",
                "contact_phone": "01000000000",
                "contact_email": "contact@demo-brand.example.com",
                "status": BusinessAccount.Status.REVIEW_APPROVED,
                "consented_at": now,
            },
        )
        Campaign.objects.get_or_create(
            business=business,
            title="데모 론칭 캠페인",
            defaults={
                "brand": "데모 브랜드",
                "category": "생활·리빙",
                "objective": "브랜드·제품 인지도",
                "audience": "상관 없음",
                "budget_min": 1000000,
                "budget_max": 2000000,
                "format": "롱폼 영상 PPL",
                "schedule": "협의",
                "deliverables": "소개 영상 1건",
                "rights": "2차 활용: 없음 · 경쟁사 제한: 없음",
                "revisions": 1,
                "status": Campaign.Status.RECEIVED,
                "mode": Campaign.Mode.DIRECT,
                "published_at": now,
                "public_note": "데모 캠페인입니다.",
            },
        )
        creator_user, _ = get_user_model().objects.get_or_create(username="demo-creator")
        CreatorProfile.objects.get_or_create(
            user=creator_user, defaults={"consented_at": now}
        )
        channel, _ = Channel.objects.get_or_create(
            youtube_id="demo-channel-1",
            defaults={
                "user": creator_user,
                "status": "CONNECTED",
                "metadata": {
                    "title": "데모 채널",
                    "thumbnail": "",
                    "country": "KR",
                    "subscriber_count": "12000",
                    "video_count": "48",
                    "view_count": "900000",
                },
                "next_sync_at": now + timedelta(days=365),
            },
        )
        CollaborationProfile.objects.get_or_create(
            channel=channel,
            defaults={
                "available": True,
                "categories": "생활·리빙",
                "formats": "롱폼 영상 PPL",
                "minimum_fee": 500000,
                "maximum_fee": 1500000,
                "availability": "제안별 협의",
                "consented_at": now,
            },
        )
        self.print_diagnostics()

    def print_diagnostics(self):
        lines = ["[기업: 승인 완료만 탐색에 노출된다]"]
        for business in BusinessAccount.objects.order_by("name"):
            visible = business.status == BusinessAccount.Status.REVIEW_APPROVED
            reason = "노출" if visible else f"숨김({business.get_status_display()}, Admin에서 승인 필요)"
            lines.append(f"- {business.name or '(기업명 없음)'}: {reason}")
        lines.append("[채널: 연결 + 협업 조건 저장 + 참여 동의만 노출된다]")
        for channel in Channel.objects.select_related("collaboration").order_by("youtube_id"):
            profile = getattr(channel, "collaboration", None)
            if channel.status != "CONNECTED":
                reason = f"숨김(채널 상태 {channel.status}, 연결 필요)"
            elif not profile or not profile.available:
                reason = "숨김(협업 조건 저장 필요)"
            elif not profile.consented_at:
                reason = "숨김(매칭 참여 동의 필요)"
            else:
                reason = "노출"
            lines.append(f"- {channel.metadata.get('title', channel.youtube_id)}: {reason}")
        lines.append("[캠페인: 승인 기업의 공개 직접 거래만 노출된다]")
        for campaign in Campaign.objects.select_related("business").order_by("title"):
            if campaign.business.status != BusinessAccount.Status.REVIEW_APPROVED:
                reason = "숨김(기업 승인 필요)"
            elif campaign.mode != "DIRECT":
                reason = "숨김(직접 거래만 노출)"
            elif not campaign.published_at:
                reason = "숨김(공개 필요)"
            elif campaign.status not in ACTIVE_CAMPAIGNS:
                reason = f"숨김(상태 {campaign.status})"
            else:
                reason = "노출"
            lines.append(f"- {campaign.title or campaign.brand}: {reason}")
        self.stdout.write("\n".join(lines))
