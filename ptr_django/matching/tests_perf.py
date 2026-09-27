"""목록 API의 쿼리 수를 고정해 N+1 회귀를 막는다."""

from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from creators.models import Channel, CreatorProfile

from .models import (
    BusinessAccount,
    Campaign,
    CampaignMessage,
    CollaborationPrice,
    CollaborationProfile,
    ContactPreference,
    MatchOffer,
    Message,
    Notification,
)


def campaign_kwargs(**overrides):
    base = {
        "title": "성능 캠페인",
        "mode": "DIRECT",
        "brand": "성능 브랜드",
        "objective": "브랜드·제품 인지도",
        "audience": "상관 없음",
        "budget_min": 1000000,
        "budget_max": 2000000,
        "schedule": "협의",
        "deliverables": "영상 1건",
        "rights": "2차 활용: 없음 · 경쟁사 제한: 없음",
        "status": "RECEIVED",
        "published_at": timezone.now(),
    }
    base.update(overrides)
    return base


@override_settings(MATCHING_EMAIL_ENABLED=False)
class ListQueryBudgetTests(TestCase):
    # DB 세션은 요청당 세션 조회 1회를 더 쓴다. 캐시 세션은 Redis에서 읽는다.
    session_queries = (
        0 if "cached_db" in settings.SESSION_ENGINE else 1
    )

    def budget(self, base):
        return base + self.session_queries

    def setUp(self):
        self.brand_user = get_user_model().objects.create_user(username="perf-business")
        self.creator_user = get_user_model().objects.create_user(username="perf-creator")
        self.other_user = get_user_model().objects.create_user(username="perf-other")
        self.business = BusinessAccount.objects.create(
            user=self.brand_user,
            name="성능광고주",
            status="REVIEW_APPROVED",
            consented_at=timezone.now(),
            started_at=timezone.now(),
        )
        self.other_business = BusinessAccount.objects.create(
            user=self.other_user,
            name="이웃광고주",
            status="REVIEW_APPROVED",
            consented_at=timezone.now(),
            started_at=timezone.now(),
        )
        CreatorProfile.objects.create(user=self.creator_user, consented_at=timezone.now())
        self.second_creator = get_user_model().objects.create_user(username="perf-creator-2")
        CreatorProfile.objects.create(user=self.second_creator, consented_at=timezone.now())
        second_channel = Channel.objects.create(
            user=self.second_creator,
            youtube_id="perf-channel-2",
            metadata={"title": "성능 채널 2"},
            next_sync_at=timezone.now() + timedelta(days=100),
        )
        second_profile = CollaborationProfile.objects.create(
            channel=second_channel, available=True, consented_at=timezone.now()
        )
        CollaborationPrice.objects.create(
            profile=second_profile, ppl_type="BRANDED", amount=700000
        )
        CollaborationPrice.objects.create(
            profile=second_profile, ppl_type="SHORTS", amount=300000
        )
        self.channel = Channel.objects.create(
            user=self.creator_user,
            youtube_id="perf-channel",
            metadata={"title": "성능 채널"},
            next_sync_at=timezone.now() + timedelta(days=100),
        )
        profile = CollaborationProfile.objects.create(
            channel=self.channel, available=True, consented_at=timezone.now()
        )
        CollaborationPrice.objects.create(profile=profile, ppl_type="PLANNED", amount=500000)
        self.campaigns = [
            Campaign.objects.create(business=self.business, **campaign_kwargs(title=f"캠페인 {i}"))
            for i in range(5)
        ]
        Campaign.objects.create(business=self.other_business, **campaign_kwargs(title="이웃 캠페인"))
        self.offers = []
        for index, campaign in enumerate(self.campaigns):
            offer = MatchOffer.objects.create(
                campaign=campaign,
                channel=self.channel,
                status="SELECTED" if index == 0 else "APPLIED",
                source="CREATOR_APPLIED",
                proposed_fee_min=1000000,
                proposed_fee_max=1000000,
                creator_fee=1000000,
                ppl_type="PLANNED",
                idea="아이디어",
                available_schedule="일정",
                shared_fields=["summary"],
                share_consented_at=timezone.now(),
                creator_contact_consent=True,
                business_contact_consent=True,
                final_terms="조건" if index == 0 else "",
                terms_version=1 if index == 0 else 0,
                expires_at=timezone.now() + timedelta(days=3),
            )
            self.offers.append(offer)
            for row in range(3):
                Message.objects.create(
                    offer=offer, side="creator", text=f"메시지 {row}", payload={}
                )
            CampaignMessage.objects.create(
                campaign=campaign, side="operator", text="상담 안내"
            )
        ContactPreference.objects.create(
            user=self.creator_user, email="creator@example.com",
            email_enabled=True, email_verified=True,
        )
        ContactPreference.objects.create(
            user=self.brand_user, email="brand@example.com",
            email_enabled=True, email_verified=True,
        )
        for row in range(5):
            Notification.objects.create(
                user=self.brand_user, surface="business", text=f"알림 {row}"
            )
        self.brand = Client(HTTP_HOST="localhost:3200")
        self.creator = Client(HTTP_HOST="localhost:3100")
        self.brand.force_login(self.brand_user)
        self.brand.cookies["porturun_business_session"] = self.brand.cookies[
            "porturun_influencer_session"
        ].value
        self.creator.force_login(self.creator_user)

    def test_business_campaigns_query_budget(self):
        with self.assertNumQueries(self.budget(11)):
            response = self.brand.get("/api/business/campaigns/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()["campaigns"]), 5)

    def test_business_offers_query_budget(self):
        with self.assertNumQueries(self.budget(19)):
            response = self.brand.get("/api/business/offers/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()["offers"]), 5)

    def test_creator_offers_query_budget(self):
        with self.assertNumQueries(self.budget(17)):
            response = self.creator.get("/api/matching/offers/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()["offers"]), 5)

    def test_discover_feed_query_budget(self):
        with self.assertNumQueries(self.budget(14)):
            response = self.creator.get("/api/matching/discover/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("items", response.json())

    def test_creator_directory_query_budget(self):
        with self.assertNumQueries(self.budget(10)):
            response = self.brand.get("/api/business/creators/")
        self.assertEqual(response.status_code, 200)
        # 2개 채널·3개 확정가 행을 같은 쿼리 수로 읽는다.
        self.assertEqual(len(response.json()["creators"]), 3)

    def test_notifications_query_budget(self):
        with self.assertNumQueries(self.budget(5)):
            response = self.brand.get("/api/business/notifications/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()["notifications"]), 5)

    def test_business_offers_pagination(self):
        response = self.brand.get("/api/business/offers/?limit=2")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(len(payload["offers"]), 2)
        self.assertTrue(payload["has_more"])
        self.assertEqual(payload["limit"], 2)
        self.assertEqual(payload["offset"], 0)
        tail = self.brand.get("/api/business/offers/?limit=2&offset=4").json()
        self.assertEqual(len(tail["offers"]), 1)
        self.assertFalse(tail["has_more"])

    def test_reputation_cache_invalidates_on_save(self):
        from .services import business_reputation, creator_reputation

        self.assertEqual(
            creator_reputation(self.channel),
            {"completed_collabs": 0, "active_collabs": 0},
        )
        offer = self.offers[0]
        offer.progress = "SETTLED"
        offer.save()
        self.assertEqual(
            creator_reputation(self.channel),
            {"completed_collabs": 1, "active_collabs": 0},
        )
        self.assertEqual(
            business_reputation(self.business)["completed_campaigns"], 0
        )
        campaign = self.campaigns[0]
        campaign.status = "COMPLETED"
        campaign.save()
        self.assertEqual(
            business_reputation(self.business)["completed_campaigns"], 1
        )
