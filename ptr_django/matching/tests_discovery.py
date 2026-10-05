"""양방향 탐색(통합 피드·필터·역제안) 경로를 검증한다."""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from creators.models import Channel, CreatorProfile

from .models import Block, BusinessAccount, CollaborationPrice, CollaborationProfile, MatchOffer
from .test_factories import advertiser_for

PITCH_BODY = {
    "creator_fee": 1000000,
    "ppl_type": "PLANNED",
    "idea": "역제안 아이디어",
    "available_schedule": "10월 중순 공개 가능",
    "shared_fields": ["summary"],
}


@transaction.atomic
def make_business(user, name, status="REVIEW_APPROVED"):
    business = BusinessAccount.objects.create(
        user=user,
        name=name,
        website="https://pitch.example.com",
        representative="역제안 담당자",
        login_email=f"manager-{user.username}@pitch.example.com",
        contact_phone="01012345678",
        contact_email="contact@pitch.example.com",
        status=status,
        consented_at=timezone.now(),
    )
    from compliance.test_factories import verified

    verified(business)
    return business


def make_channel(user, youtube_id, title, subscriber_count="12000", prices=None, **profile):
    channel = Channel.objects.create(
        user=user,
        youtube_id=youtube_id,
        metadata={
            "title": title,
            "thumbnail": "https://img.example.com/t.jpg",
            "country": "KR",
            "subscriber_count": subscriber_count,
            "video_count": "48",
            "view_count": "900000",
        },
        next_sync_at=timezone.now() + timedelta(days=100),
    )
    defaults = {"available": True, "consented_at": timezone.now()}
    created = CollaborationProfile.objects.create(channel=channel, **{**defaults, **profile})
    for code, amount in (prices or {"PLANNED": 500000}).items():
        CollaborationPrice.objects.create(profile=created, ppl_type=code, amount=amount)
    return channel


@override_settings(MATCHING_EMAIL_ENABLED=False)
class CreatorDirectoryFilterTests(TestCase):
    def setUp(self):
        self.brand_user = get_user_model().objects.create_user(username="filter-business-test")
        self.creator_user = get_user_model().objects.create_user(username="filter-creator-test")
        self.business = make_business(self.brand_user, "필터광고주")
        CreatorProfile.objects.create(user=self.creator_user, consented_at=timezone.now())
        self.channel = make_channel(self.creator_user, "synthetic-filter-a", "가 채널", "12000")
        make_channel(
            self.creator_user,
            "synthetic-filter-b",
            "나 채널",
            "800",
            prices={"SIMPLE": 100000},
        )
        make_channel(
            self.creator_user,
            "synthetic-filter-c",
            "다 채널",
            None,
            prices={"BRANDED": 5000000},
        )
        self.advertiser = advertiser_for(self.business)
        self.brand = Client(HTTP_HOST="localhost:3200")
        self.brand.force_login(self.brand_user)
        self.brand.cookies["porturun_business_session"] = self.brand.cookies[
            "porturun_influencer_session"
        ].value

    def titles(self, query):
        payload = self.brand.get(f"/api/business/creators/{query}").json()
        return payload["total"], [c["title"] for c in payload["creators"]]

    def test_exposes_public_stats(self):
        payload = self.brand.get("/api/business/creators/").json()
        item = next(c for c in payload["creators"] if c["title"] == "가 채널")
        self.assertEqual(item["thumbnail"], "https://img.example.com/t.jpg")
        self.assertEqual(item["country"], "KR")
        self.assertEqual(item["subscriber_count"], "12000")
        self.assertEqual(item["video_count"], "48")

    def test_fee_contains_exact_price(self):
        total, titles = self.titles("?fee_min=100000&fee_max=300000")
        self.assertEqual((total, titles), (1, ["나 채널"]))
        # 단일 확정가는 창 안에 들어와야 한다. 상한 없는 꼬리는 없다.
        total, _ = self.titles("?fee_min=6000000")
        self.assertEqual(total, 0)
        total, titles = self.titles("?fee_min=4000000")
        self.assertEqual((total, titles), (1, ["다 채널"]))
        self.assertEqual(
            self.brand.get("/api/business/creators/?fee_min=5&fee_max=1").status_code, 400
        )

    def test_subscriber_filter_and_ordering(self):
        self.assertEqual(
            self.brand.get("/api/business/creators/?ordering=subscribers_desc").status_code, 400
        )
        total, titles = self.titles("?ordering=fee_asc")
        self.assertEqual(titles, ["나 채널", "가 채널", "다 채널"])
        self.assertEqual(self.brand.get("/api/business/creators/?ordering=nope").status_code, 400)

    def test_keyword_and_hide_contacted(self):
        total, titles = self.titles("?keyword=나 채널")
        self.assertEqual((total, titles), (1, ["나 채널"]))
        MatchOffer.objects.create(
            advertiser=self.advertiser,
            channel=self.channel,
            status="SENT",
            source="BUSINESS_SOURCED",
            proposed_fee_min=1000000,
            proposed_fee_max=1000000,
            expires_at=timezone.now() + timedelta(days=14),
        )
        total, titles = self.titles("?hide_contacted=1")
        self.assertEqual(total, 2)
        self.assertNotIn("가 채널", titles)

    def test_my_proposal_badge_shared_per_channel(self):
        CollaborationPrice.objects.create(
            profile=self.channel.collaboration, ppl_type="SHORTS", amount=300000
        )
        MatchOffer.objects.create(
            advertiser=self.advertiser,
            channel=self.channel,
            status="SENT",
            source="BUSINESS_SOURCED",
            proposed_fee_min=1000000,
            proposed_fee_max=1000000,
            ppl_type="PLANNED",
            expires_at=timezone.now() + timedelta(days=14),
        )
        payload = self.brand.get("/api/business/creators/").json()
        rows = [c for c in payload["creators"] if c["title"] == "가 채널"]
        self.assertEqual(len(rows), 2)
        self.assertEqual({row["ppl_type"] for row in rows}, {"PLANNED", "SHORTS"})
        for row in rows:
            self.assertEqual(row["my_proposal"]["status"], "SENT")

    def test_channel_list_groups_prices_before_pagination_and_keeps_offer_status(self):
        CollaborationPrice.objects.create(
            profile=self.channel.collaboration, ppl_type="SHORTS", amount=300000
        )
        offer = MatchOffer.objects.create(
            advertiser=self.advertiser,
            channel=self.channel,
            status="SENT",
            source="BUSINESS_SOURCED",
            proposed_fee_min=1000000,
            proposed_fee_max=1000000,
            expires_at=timezone.now() + timedelta(days=14),
        )
        payload = self.brand.get(
            "/api/business/creator-channels/?ordering=fee_asc&limit=1&offset=1"
        ).json()
        self.assertEqual(payload["total"], 3)
        self.assertEqual(len(payload["creators"]), 1)
        first = payload["creators"][0]
        self.assertEqual(first["channel_id"], str(self.channel.pk))
        self.assertEqual({p["ppl_type"] for p in first["prices"]}, {"PLANNED", "SHORTS"})
        self.assertEqual(first["my_proposal"]["offer_id"], str(offer.pk))
        self.assertIn("avg_views_at", first)

    def test_channel_list_filters_same_price_and_respects_access(self):
        CollaborationPrice.objects.create(
            profile=self.channel.collaboration, ppl_type="SHORTS", amount=300000
        )
        self.assertEqual(
            self.brand.get("/api/business/creator-channels/?ppl_type=SHORTS&fee_min=400000").json()[
                "total"
            ],
            0,
        )
        found = self.brand.get(
            "/api/business/creator-channels/?ppl_type=SHORTS&fee_max=400000"
        ).json()
        self.assertEqual(found["total"], 1)
        self.assertEqual(found["creators"][0]["channel_id"], str(self.channel.pk))
        self.assertEqual(
            self.brand.get("/api/business/creator-channels/?ordering=subscribers_desc").status_code,
            400,
        )
        Block.objects.create(user=self.brand_user, blocked_user=self.creator_user)
        self.assertEqual(self.brand.get("/api/business/creator-channels/").json()["total"], 3)
