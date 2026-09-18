"""기업의 크리에이터 탐색·직접 제안 경로를 검증한다."""

import json
import uuid
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from creators.models import Channel, CreatorProfile

from .models import (
    Block,
    BusinessAccount,
    Campaign,
    CollaborationProfile,
    MatchOffer,
)

DIRECT_CAMPAIGN = {
    "brand": "역제안 브랜드",
    "category": "생활·리빙",
    "objective": "브랜드·제품 인지도",
    "audience": "상관 없음",
    "budget_min": 1000000,
    "budget_max": 2000000,
    "format": "롱폼 영상 PPL",
    "schedule": "협의",
    "deliverables": "영상 1건",
    "rights": "2차 활용: 없음 · 경쟁사 제한: 없음",
    "revisions": 1,
}


@override_settings(MATCHING_EMAIL_ENABLED=False)
class BusinessDirectoryTests(TestCase):
    def setUp(self):
        self.brand_user = get_user_model().objects.create_user(username="directory-business-test")
        self.creator_user = get_user_model().objects.create_user(username="directory-creator-test")
        self.business = BusinessAccount.objects.create(
            user=self.brand_user,
            name="탐색기업",
            website="https://directory.example.com",
            representative="탐색 담당자",
            login_email="manager@directory.example.com",
            status="EMAIL_CONFIRMED",
            consented_at=timezone.now(),
        )
        CreatorProfile.objects.create(user=self.creator_user, consented_at=timezone.now())
        self.channel = Channel.objects.create(
            user=self.creator_user,
            youtube_id="synthetic-directory-channel",
            metadata={"title": "탐색 채널"},
            next_sync_at=timezone.now() + timedelta(days=100),
        )
        CollaborationProfile.objects.create(
            channel=self.channel,
            available=True,
            categories="생활·리빙",
            formats="롱폼 영상 PPL",
            minimum_fee=500000,
            maximum_fee=1500000,
            availability="제안별 협의",
            consented_at=timezone.now(),
        )
        self.campaign = Campaign.objects.create(
            business=self.business,
            status="RECEIVED",
            mode="DIRECT",
            published_at=timezone.now(),
            title="역제안 캠페인",
            **DIRECT_CAMPAIGN,
        )
        self.brand = Client(HTTP_HOST="localhost:3200")
        self.brand.force_login(self.brand_user)
        self.brand.cookies["porturun_business_session"] = self.brand.cookies[
            "porturun_influencer_session"
        ].value

    def make_channel(self, youtube_id, **profile):
        channel = Channel.objects.create(
            user=self.creator_user,
            youtube_id=youtube_id,
            metadata={"title": f"탐색 채널 {youtube_id}"},
            next_sync_at=timezone.now() + timedelta(days=100),
        )
        defaults = {
            "available": True,
            "categories": "게임",
            "formats": "Shorts",
            "minimum_fee": 300000,
            "maximum_fee": 800000,
            "availability": "제안별 협의",
            "consented_at": timezone.now(),
        }
        CollaborationProfile.objects.create(channel=channel, **{**defaults, **profile})
        return channel

    def test_directory_lists_available_creator(self):
        payload = self.brand.get("/api/business/creators/").json()
        self.assertEqual(payload["total"], 1)
        item = payload["creators"][0]
        self.assertEqual(item["title"], "탐색 채널")
        self.assertEqual(item["youtube_id"], "synthetic-directory-channel")
        self.assertEqual(item["categories"], ["생활·리빙"])
        self.assertEqual(item["formats"], ["롱폼 영상 PPL"])
        self.assertEqual((item["minimum_fee"], item["maximum_fee"]), (500000, 1500000))
        self.assertEqual(
            item["reputation"], {"completed_collabs": 0, "active_collabs": 0}
        )
        self.assertIsNone(item["my_proposal"])
        self.assertNotIn("manager@directory.example.com", json.dumps(payload))

    def test_directory_filters_and_pagination(self):
        self.make_channel("second-directory-channel")
        self.assertEqual(
            self.brand.get("/api/business/creators/?category=게임").json()["total"], 1
        )
        self.assertEqual(
            self.brand.get("/api/business/creators/?format=Shorts").json()["total"], 1
        )
        self.assertEqual(
            self.brand.get("/api/business/creators/?category=뷰티·패션").json()["total"],
            0,
        )
        page = self.brand.get("/api/business/creators/?limit=1&offset=1").json()
        self.assertEqual(len(page["creators"]), 1)
        self.assertEqual(page["total"], 2)
        self.assertEqual(self.brand.get("/api/business/creators/?limit=x").status_code, 400)

    def test_directory_requires_verified_business(self):
        self.business.status = "UNVERIFIED"
        self.business.save()
        self.assertEqual(self.brand.get("/api/business/creators/").status_code, 400)
        self.assertEqual(
            self.brand.get(f"/api/business/creators/{self.channel.pk}/").status_code, 400
        )

    def test_directory_excludes_blocked_unavailable_and_own(self):
        Block.objects.create(user=self.brand_user, blocked_user=self.creator_user)
        self.assertEqual(self.brand.get("/api/business/creators/").json()["total"], 0)
        self.assertEqual(
            self.brand.get(f"/api/business/creators/{self.channel.pk}/").status_code, 404
        )
        Block.objects.all().delete()
        CollaborationProfile.objects.filter(channel=self.channel).update(available=False)
        self.assertEqual(self.brand.get("/api/business/creators/").json()["total"], 0)
        CollaborationProfile.objects.filter(channel=self.channel).update(available=True)
        self.channel.status = "PAUSED"
        self.channel.save()
        self.assertEqual(self.brand.get("/api/business/creators/").json()["total"], 0)
        self.channel.status = "CONNECTED"
        self.channel.user = self.brand_user
        self.channel.save()
        self.assertEqual(self.brand.get("/api/business/creators/").json()["total"], 0)

    def test_directory_detail(self):
        detail = self.brand.get(f"/api/business/creators/{self.channel.pk}/").json()[
            "creator"
        ]
        self.assertEqual(detail["title"], "탐색 채널")
        self.assertIsNone(detail["my_proposal"])
        self.assertEqual(
            self.brand.get(f"/api/business/creators/{uuid.uuid4()}/").status_code, 404
        )
        self.assertEqual(
            self.brand.get(
                f"/api/business/creators/{self.channel.pk}/?campaign_id=nope"
            ).status_code,
            400,
        )

    def test_directory_shows_existing_proposal_for_campaign(self):
        offer = MatchOffer.objects.create(
            campaign=self.campaign,
            channel=self.channel,
            status="SENT",
            source="BUSINESS_SOURCED",
            proposed_fee=1000000,
            expires_at=timezone.now() + timedelta(days=14),
        )
        payload = self.brand.get(
            f"/api/business/creators/?campaign_id={self.campaign.pk}"
        ).json()
        self.assertEqual(
            payload["creators"][0]["my_proposal"]["offer_id"], str(offer.pk)
        )
        self.assertEqual(payload["creators"][0]["my_proposal"]["status"], "SENT")
        other = Campaign.objects.create(
            business=self.business,
            status="RECEIVED",
            mode="DIRECT",
            published_at=timezone.now(),
            **DIRECT_CAMPAIGN,
        )
        payload = self.brand.get(f"/api/business/creators/?campaign_id={other.pk}").json()
        self.assertIsNone(payload["creators"][0]["my_proposal"])
