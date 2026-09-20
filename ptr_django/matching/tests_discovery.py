"""양방향 탐색(통합 피드·필터·역제안) 경로를 검증한다."""

import json
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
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
from .services import housekeeping

PITCH_CAMPAIGN = {
    "brand": "역제안 테스트 브랜드",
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

PITCH_BODY = {
    "category": "생활·리빙",
    "format": "롱폼 영상 PPL",
    "creator_fee": 1200000,
    "idea": "역제안 아이디어",
    "available_schedule": "10월 중순 공개 가능",
    "shared_fields": ["summary"],
}


def make_business(user, name, status="REVIEW_APPROVED"):
    return BusinessAccount.objects.create(
        user=user,
        name=name,
        website="https://pitch.example.com",
        representative="역제안 담당자",
        login_email="manager@pitch.example.com",
        contact_phone="01012345678",
        contact_email="contact@pitch.example.com",
        status=status,
        consented_at=timezone.now(),
    )


def make_channel(user, youtube_id, title, subscriber_count="12000", **profile):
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
    defaults = {
        "available": True,
        "categories": "생활·리빙",
        "formats": "롱폼 영상 PPL",
        "minimum_fee": 500000,
        "maximum_fee": 1500000,
        "availability": "제안별 협의",
        "consented_at": timezone.now(),
    }
    CollaborationProfile.objects.create(channel=channel, **{**defaults, **profile})
    return channel


@override_settings(MATCHING_EMAIL_ENABLED=False)
class DiscoverFeedTests(TestCase):
    def setUp(self):
        self.brand_user = get_user_model().objects.create_user(username="pitch-business-test")
        self.creator_user = get_user_model().objects.create_user(username="pitch-creator-test")
        self.other_user = get_user_model().objects.create_user(username="pitch-other-test")
        self.business = make_business(self.brand_user, "역제안기업")
        self.quiet = make_business(self.other_user, "조용한기업")
        CreatorProfile.objects.create(user=self.creator_user, consented_at=timezone.now())
        self.channel = make_channel(self.creator_user, "synthetic-pitch-channel", "역제안 채널")
        self.campaign = Campaign.objects.create(
            business=self.business,
            status="RECEIVED",
            mode="DIRECT",
            published_at=timezone.now(),
            title="역제안 공개 캠페인",
            **PITCH_CAMPAIGN,
        )
        Campaign.objects.create(
            business=self.business, status="DRAFT", mode="DIRECT", title="초안", **PITCH_CAMPAIGN
        )
        self.creator = Client(HTTP_HOST="localhost:3100")
        self.creator.force_login(self.creator_user)

    def kinds(self, payload):
        return [(entry["kind"], entry[entry["kind"]].get("title") or entry[entry["kind"]].get("name")) for entry in payload["items"]]

    def test_mixes_campaigns_and_companies(self):
        payload = self.creator.get("/api/matching/discover/").json()
        self.assertEqual(payload["total"], 3)
        kinds = sorted(entry["kind"] for entry in payload["items"])
        self.assertEqual(kinds, ["campaign", "company", "company"])
        campaign = next(entry["campaign"] for entry in payload["items"] if entry["kind"] == "campaign")
        self.assertEqual(campaign["title"], "역제안 공개 캠페인")
        self.assertEqual(campaign["company_name"], "역제안기업")
        self.assertIsNone(campaign["my_application"])
        company = next(
            entry["company"] for entry in payload["items"]
            if entry["kind"] == "company" and entry["company"]["id"] == self.business.pk
        )
        self.assertEqual(company["name"], "역제안기업")
        self.assertEqual(company["website"], "https://pitch.example.com")
        self.assertEqual(company["categories"], ["생활·리빙"])
        self.assertEqual(company["formats"], ["롱폼 영상 PPL"])
        self.assertEqual((company["budget_min"], company["budget_max"]), (1000000, 2000000))
        self.assertEqual(len(company["open_campaigns"]), 1)
        self.assertEqual(
            company["reputation"], {"completed_campaigns": 0, "active_campaigns": 1}
        )
        self.assertIsNone(company["my_pitch"])
        raw = json.dumps(payload)
        for secret in ["역제안 담당자", "manager@pitch.example.com", "contact@pitch.example.com", "01012345678"]:
            self.assertNotIn(secret, raw)

    def test_company_without_campaigns_stays_visible(self):
        payload = self.creator.get("/api/matching/discover/").json()
        company = next(
            entry["company"] for entry in payload["items"]
            if entry["kind"] == "company" and entry["company"]["id"] == self.quiet.pk
        )
        self.assertEqual(company["categories"], [])
        self.assertEqual(company["open_campaigns"], [])
        self.assertIsNone(company["budget_min"])

    def test_excludes_unverified_blocked_and_own(self):
        self.quiet.status = "WAITLIST"
        self.quiet.save()
        self.assertEqual(self.creator.get("/api/matching/discover/").json()["total"], 2)
        self.quiet.status = "REVIEW_APPROVED"
        self.quiet.save()
        Block.objects.create(user=self.creator_user, blocked_user=self.brand_user)
        payload = self.creator.get("/api/matching/discover/").json()
        self.assertEqual(payload["total"], 1)
        self.assertEqual(payload["items"][0]["company"]["id"], self.quiet.pk)
        Block.objects.all().delete()
        mine = make_business(self.creator_user, "내 기업")
        payload = self.creator.get("/api/matching/discover/").json()
        company_ids = [entry["company"]["id"] for entry in payload["items"] if entry["kind"] == "company"]
        self.assertNotIn(mine.pk, company_ids)

    def test_shared_filters_and_ordering(self):
        self.assertEqual(
            self.creator.get("/api/matching/discover/?category=게임").json()["total"], 0
        )
        payload = self.creator.get("/api/matching/discover/?category=생활·리빙&format=롱폼 영상 PPL").json()
        self.assertEqual(payload["total"], 2)
        self.assertEqual(
            self.creator.get("/api/matching/discover/?keyword=조용한").json()["total"], 1
        )
        budgeted = self.creator.get("/api/matching/discover/?budget_min=50000&budget_max=300000").json()
        self.assertEqual(budgeted["total"], 0)
        rich = self.creator.get("/api/matching/discover/?budget_min=500000").json()
        self.assertEqual(rich["total"], 2)
        ordered = self.creator.get("/api/matching/discover/?ordering=budget_desc").json()["items"]
        self.assertEqual(ordered[0]["kind"], "campaign")
        self.assertEqual(self.creator.get("/api/matching/discover/?ordering=nope").status_code, 400)
        self.assertEqual(self.creator.get("/api/matching/discover/?category=없는업종").status_code, 400)
        page = self.creator.get("/api/matching/discover/?limit=2&offset=2").json()
        self.assertEqual((page["total"], len(page["items"])), (3, 1))

    def test_hide_contacted_covers_applications_and_pitches(self):
        MatchOffer.objects.create(
            campaign=self.campaign, channel=self.channel, status="APPLIED", source="CREATOR_APPLIED",
            creator_fee=1500000, share_consented_at=timezone.now(),
            expires_at=timezone.now() + timedelta(days=14),
        )
        other_campaign = Campaign.objects.create(
            business=self.quiet, status="RECEIVED", mode="DIRECT",
            published_at=timezone.now(), title="조용한 캠페인",
            **{**PITCH_CAMPAIGN, "budget_min": 100000, "budget_max": 200000},
        )
        Campaign.objects.create(
            business=self.quiet, status="RECEIVED", mode="DIRECT",
            published_at=timezone.now(), title="조용한 캠페인 2",
            **{**PITCH_CAMPAIGN, "budget_min": 100000, "budget_max": 200000},
        )
        MatchOffer.objects.create(
            campaign=other_campaign, channel=self.channel, status="APPLIED", source="CREATOR_PITCHED",
            creator_fee=150000, share_consented_at=timezone.now(),
            expires_at=timezone.now() + timedelta(days=14),
        )
        payload = self.creator.get("/api/matching/discover/?hide_contacted=1").json()
        kinds = sorted(entry["kind"] for entry in payload["items"])
        # 지원한 캠페인과 역제안한 기업·캠페인이 함께 빠진다.
        self.assertEqual(payload["total"], 2)
        self.assertEqual(kinds, ["campaign", "company"])
        campaign = next(entry["campaign"] for entry in payload["items"] if entry["kind"] == "campaign")
        self.assertEqual(campaign["title"], "조용한 캠페인 2")
        company = next(entry["company"] for entry in payload["items"] if entry["kind"] == "company")
        self.assertEqual(company["name"], "역제안기업")

    def test_requires_verified_creator(self):
        self.channel.status = "PAUSED"
        self.channel.save()
        self.assertEqual(self.creator.get("/api/matching/discover/").status_code, 403)


@override_settings(MATCHING_EMAIL_ENABLED=False)
class SeedDiscoveryDemoTests(TestCase):
    @override_settings(DEBUG=True)
    def test_seed_exposes_bidirectional_counterparts_idempotently(self):
        viewer = get_user_model().objects.create_user(username="seed-viewer-creator")
        CreatorProfile.objects.create(user=viewer, consented_at=timezone.now())
        make_channel(viewer, "synthetic-seed-viewer", "조회 채널")
        brand_viewer = get_user_model().objects.create_user(username="seed-viewer-brand")
        make_business(brand_viewer, "조회 기업")
        creator = Client(HTTP_HOST="localhost:3100")
        creator.force_login(viewer)
        brand = Client(HTTP_HOST="localhost:3200")
        brand.force_login(brand_viewer)
        brand.cookies["porturun_business_session"] = brand.cookies[
            "porturun_influencer_session"
        ].value

        call_command("seed_discovery_demo")
        feed = creator.get("/api/matching/discover/").json()
        names = [
            entry[entry["kind"]].get("title") or entry[entry["kind"]].get("name")
            for entry in feed["items"]
        ]
        self.assertIn("데모 론칭 캠페인", names)
        self.assertIn("데모 기업", names)
        directory = brand.get("/api/business/creators/").json()
        self.assertIn("데모 채널", [item["title"] for item in directory["creators"]])

        call_command("seed_discovery_demo")
        self.assertEqual(BusinessAccount.objects.filter(user__username="demo-brand").count(), 1)
        self.assertEqual(Campaign.objects.filter(title="데모 론칭 캠페인").count(), 1)
        self.assertEqual(Channel.objects.filter(youtube_id="demo-channel-1").count(), 1)

    def test_seed_refuses_without_debug(self):
        with self.assertRaises(CommandError):
            call_command("seed_discovery_demo")


@override_settings(MATCHING_EMAIL_ENABLED=False)
class CreatorDirectoryFilterTests(TestCase):
    def setUp(self):
        self.brand_user = get_user_model().objects.create_user(username="filter-business-test")
        self.creator_user = get_user_model().objects.create_user(username="filter-creator-test")
        self.business = make_business(self.brand_user, "필터기업")
        CreatorProfile.objects.create(user=self.creator_user, consented_at=timezone.now())
        self.channel = make_channel(self.creator_user, "synthetic-filter-a", "가 채널", "12000")
        make_channel(
            self.creator_user, "synthetic-filter-b", "나 채널", "800",
            categories="게임", formats="Shorts", minimum_fee=100000, maximum_fee=200000,
            availability="상시 가능",
        )
        make_channel(
            self.creator_user, "synthetic-filter-c", "다 채널", None,
            minimum_fee=5000000, maximum_fee=None, availability="2026-10-01 ~ 2026-10-31",
        )
        self.campaign = Campaign.objects.create(
            business=self.business,
            status="RECEIVED",
            mode="DIRECT",
            published_at=timezone.now(),
            title="필터 캠페인",
            **PITCH_CAMPAIGN,
        )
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

    def test_fee_overlap_and_availability(self):
        total, titles = self.titles("?fee_min=100000&fee_max=300000")
        self.assertEqual((total, titles), (1, ["나 채널"]))
        total, _ = self.titles("?fee_min=6000000")
        self.assertEqual(total, 1)
        total, titles = self.titles("?availability=상시 가능")
        self.assertEqual((total, titles), (1, ["나 채널"]))
        total, titles = self.titles("?availability=기간 지정")
        self.assertEqual((total, titles), (1, ["다 채널"]))
        self.assertEqual(self.brand.get("/api/business/creators/?fee_min=5&fee_max=1").status_code, 400)

    def test_subscriber_filter_and_ordering(self):
        total, titles = self.titles("?min_subscribers=1000")
        self.assertEqual((total, titles), (1, ["가 채널"]))
        total, titles = self.titles("?ordering=subscribers_desc")
        self.assertEqual(titles, ["가 채널", "나 채널", "다 채널"])
        total, titles = self.titles("?ordering=fee_asc")
        self.assertEqual(titles, ["나 채널", "가 채널", "다 채널"])
        self.assertEqual(self.brand.get("/api/business/creators/?ordering=nope").status_code, 400)

    def test_keyword_and_hide_contacted(self):
        total, titles = self.titles("?keyword=나 채널")
        self.assertEqual((total, titles), (1, ["나 채널"]))
        MatchOffer.objects.create(
            campaign=self.campaign,
            channel=self.channel,
            status="SENT",
            source="BUSINESS_SOURCED",
            proposed_fee=1000000,
            expires_at=timezone.now() + timedelta(days=14),
        )
        total, titles = self.titles(f"?hide_contacted=1&campaign_id={self.campaign.pk}")
        self.assertEqual(total, 2)
        self.assertNotIn("가 채널", titles)


@override_settings(MATCHING_EMAIL_ENABLED=False)
class PitchTests(TestCase):
    def setUp(self):
        self.brand_user = get_user_model().objects.create_user(username="pitcher-business-test")
        self.creator_user = get_user_model().objects.create_user(username="pitcher-creator-test")
        self.business = make_business(self.brand_user, "피치기업")
        CreatorProfile.objects.create(user=self.creator_user, consented_at=timezone.now())
        self.channel = make_channel(self.creator_user, "synthetic-pitcher-channel", "피치 채널")
        self.brand = Client(HTTP_HOST="localhost:3200")
        self.creator = Client(HTTP_HOST="localhost:3100")
        self.brand.force_login(self.brand_user)
        self.brand.cookies["porturun_business_session"] = self.brand.cookies[
            "porturun_influencer_session"
        ].value
        self.creator.force_login(self.creator_user)

    def post(self, client, path, data):
        return client.post(path, json.dumps(data), content_type="application/json")

    def pitch(self, business=None, channel=None, **extra):
        business = business if business is not None else self.business
        business_id = business.pk if business is not None else 999999
        body = {**PITCH_BODY, "channel_id": str((channel or self.channel).pk), **extra}
        return self.post(self.creator, f"/api/matching/companies/{business_id}/pitch/", body)

    def offer_action(self, client, offer_id, payload):
        prefix = "business" if client == self.brand else "matching"
        return self.post(client, f"/api/{prefix}/offers/{offer_id}/action/", payload)

    def test_pitch_creates_shell_and_offer_visible_both_sides(self):
        response = self.pitch()
        self.assertEqual(response.status_code, 201)
        payload = response.json()
        offer = MatchOffer.objects.get(pk=payload["offer"]["id"])
        self.assertEqual((offer.status, offer.source), ("APPLIED", "CREATOR_PITCHED"))
        self.assertEqual(offer.creator_fee, 1200000)
        self.assertIsNotNone(offer.share_consented_at)
        campaign = offer.campaign
        self.assertEqual(campaign.origin, "PITCH")
        self.assertEqual(campaign.status, "RECEIVED")
        self.assertIsNone(campaign.published_at)
        self.assertEqual((campaign.budget_min, campaign.budget_max), (1200000, 1200000))
        self.assertEqual(payload["offer"]["next_action"]["label"], "역제안 검토")
        self.assertEqual(payload["campaign"]["origin"], "PITCH")
        mine = self.creator.get("/api/matching/offers/").json()["offers"]
        self.assertEqual(len(mine), 1)
        inbox = self.brand.get("/api/business/offers/").json()["offers"]
        self.assertEqual(len(inbox), 1)
        self.assertEqual(inbox[0]["channel_title"], "피치 채널")
        requests = self.brand.get("/api/business/campaigns/").json()["campaigns"]
        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0]["next_action"], {"label": "역제안 검토", "actor": "business", "due_at": None, "key": "shortlist"})
        room = self.creator.get(f"/api/matching/offers/{offer.pk}/room/").json()
        self.assertTrue(room["room"]["open"])
        detail = self.creator.get(f"/api/matching/companies/{self.business.pk}/").json()["company"]
        self.assertEqual(detail["my_pitch"]["offer_id"], str(offer.pk))
        feed = self.creator.get("/api/matching/discover/").json()
        company = next(entry["company"] for entry in feed["items"] if entry["kind"] == "company")
        self.assertEqual(company["my_pitch"]["offer_id"], str(offer.pk))

    def test_pitch_shell_never_leaks_to_feed(self):
        self.assertEqual(self.pitch().status_code, 201)
        payload = self.creator.get("/api/matching/discover/").json()
        kinds = [entry["kind"] for entry in payload["items"]]
        self.assertNotIn("campaign", kinds)

    def test_pitch_guards(self):
        self.assertEqual(self.pitch(channel_id="not-a-uuid").status_code, 400)
        self.assertEqual(self.pitch(category="없는업종").status_code, 400)
        self.assertEqual(self.pitch(format="없는형식").status_code, 400)
        self.assertEqual(self.pitch(creator_fee=0).status_code, 400)
        self.channel.status = "PAUSED"
        self.channel.save()
        self.assertEqual(self.pitch().status_code, 403)
        self.channel.status = "CONNECTED"
        self.channel.save()
        CollaborationProfile.objects.filter(channel=self.channel).update(available=False)
        self.assertEqual(self.pitch().status_code, 400)
        CollaborationProfile.objects.filter(channel=self.channel).update(available=True)
        self.business.status = "WAITLIST"
        self.business.save()
        self.assertEqual(self.pitch().status_code, 404)
        self.business.status = "REVIEW_APPROVED"
        self.business.save()
        Block.objects.create(user=self.creator_user, blocked_user=self.brand_user)
        self.assertEqual(self.pitch().status_code, 400)
        Block.objects.all().delete()
        own = make_business(self.creator_user, "내 피치기업")
        self.assertEqual(self.pitch(business=own).status_code, 400)

    def test_pitch_rejects_second_open_pitch_but_allows_after_decline(self):
        self.assertEqual(self.pitch().status_code, 201)
        self.assertEqual(self.pitch(client_key="second-try").status_code, 400)
        offer = MatchOffer.objects.get()
        self.assertEqual(self.offer_action(self.brand, offer.pk, {"action": "decline"}).status_code, 200)
        offer.refresh_from_db()
        self.assertEqual(offer.status, "DECLINED")
        offer.campaign.refresh_from_db()
        self.assertEqual(offer.campaign.status, "CLOSED")
        self.assertEqual(self.pitch(client_key="after-decline").status_code, 201)
        self.assertEqual(MatchOffer.objects.count(), 2)

    def test_pitch_idempotent_client_key(self):
        first = self.pitch(client_key="pitch-key-1")
        self.assertEqual(first.status_code, 201)
        second = self.pitch(client_key="pitch-key-1")
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.json()["offer"]["id"], second.json()["offer"]["id"])
        self.assertEqual(Campaign.objects.count(), 1)

    @patch("matching.views.MAX_PITCHES_PER_DAY", 0)
    def test_pitch_daily_cap(self):
        self.assertEqual(self.pitch().status_code, 400)

    def test_preaccept_chat_free_for_pitch_but_limited_for_apply(self):
        self.assertEqual(self.pitch().status_code, 201)
        pitch_offer = MatchOffer.objects.get()
        for index in range(2):
            response = self.post(
                self.creator,
                f"/api/matching/offers/{pitch_offer.pk}/room/messages/",
                {"text": f"역제안 문의 {index}", "client_key": f"pitch-chat-{index}"},
            )
            self.assertEqual(response.status_code, 201)
        campaign = Campaign.objects.create(
            business=self.business, status="RECEIVED", mode="DIRECT",
            published_at=timezone.now(), title="일반 캠페인", **PITCH_CAMPAIGN,
        )
        applied = self.post(
            self.creator,
            f"/api/matching/campaigns/{campaign.pk}/apply/",
            {
                "channel_id": str(self.channel.pk), "creator_fee": 900000,
                "idea": "일반 지원", "available_schedule": "협의", "shared_fields": [],
            },
        )
        self.assertEqual(applied.status_code, 201)
        apply_offer = applied.json()["offer"]["id"]
        first = self.post(
            self.creator, f"/api/matching/offers/{apply_offer}/room/messages/",
            {"text": "첫 문의", "client_key": "apply-chat-1"},
        )
        self.assertEqual(first.status_code, 201)
        second = self.post(
            self.creator, f"/api/matching/offers/{apply_offer}/room/messages/",
            {"text": "두 번째 문의", "client_key": "apply-chat-2"},
        )
        self.assertEqual(second.status_code, 400)

    def test_shortlist_moves_pitch_to_negotiation(self):
        self.assertEqual(self.pitch().status_code, 201)
        offer = MatchOffer.objects.get()
        self.assertEqual(self.offer_action(self.brand, offer.pk, {"action": "shortlist"}).status_code, 200)
        offer.refresh_from_db()
        offer.campaign.refresh_from_db()
        self.assertEqual((offer.status, offer.campaign.status), ("INTERESTED", "PROPOSED"))

    def test_withdraw_closes_pitch_shell(self):
        self.assertEqual(self.pitch().status_code, 201)
        offer = MatchOffer.objects.get()
        self.assertEqual(self.offer_action(self.creator, offer.pk, {"action": "withdraw"}).status_code, 200)
        offer.campaign.refresh_from_db()
        self.assertEqual(offer.campaign.status, "CLOSED")

    def test_shell_edit_save_but_not_submit_or_publish(self):
        self.assertEqual(self.pitch().status_code, 201)
        campaign = Campaign.objects.get()
        saved = self.post(
            self.brand, f"/api/business/campaigns/{campaign.pk}/save/",
            {"brand": "보완된 브랜드", "budget_min": 1200000, "budget_max": 1800000},
        )
        self.assertEqual(saved.status_code, 200)
        campaign.refresh_from_db()
        self.assertEqual((campaign.brand, campaign.budget_max), ("보완된 브랜드", 1800000))
        self.assertIsNone(campaign.published_at)
        submitted = self.post(
            self.brand, f"/api/business/campaigns/{campaign.pk}/save/",
            {"brand": "보완된 브랜드", "submit": True},
        )
        self.assertEqual(submitted.status_code, 400)
        published = self.post(
            self.brand, f"/api/business/campaigns/{campaign.pk}/publish/", {"publish": True}
        )
        self.assertEqual(published.status_code, 400)

    def test_pitch_expiry_closes_shell(self):
        self.assertEqual(self.pitch().status_code, 201)
        offer = MatchOffer.objects.get()
        offer.expires_at = timezone.now() - timedelta(seconds=1)
        offer.save()
        housekeeping()
        offer.refresh_from_db()
        offer.campaign.refresh_from_db()
        self.assertEqual(offer.status, "EXPIRED")
        self.assertEqual(offer.campaign.status, "CLOSED")
