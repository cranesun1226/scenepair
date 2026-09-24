"""양방향 탐색(통합 피드·필터·역제안) 경로를 검증한다."""

import json
import uuid
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import IntegrityError
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from creators.models import Channel, CreatorProfile

from .models import (
    Block,
    BusinessAccount,
    Campaign,
    CollaborationPrice,
    CollaborationProfile,
    MatchOffer,
)
from .services import housekeeping

PITCH_CAMPAIGN = {
    "brand": "역제안 테스트 브랜드",
    "objective": "브랜드·제품 인지도",
    "audience": "상관 없음",
    "budget_min": 1000000,
    "budget_max": 2000000,
    "schedule": "협의",
    "deliverables": "영상 1건",
    "rights": "2차 활용: 없음 · 경쟁사 제한: 없음",
    "revisions": 1,
}

PITCH_BODY = {
    "creator_fee": 1000000,
    "ppl_type": "PLANNED",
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
        login_email=f"manager-{user.username}@pitch.example.com",
        contact_phone="01012345678",
        contact_email="contact@pitch.example.com",
        status=status,
        consented_at=timezone.now(),
    )


def make_channel(
    user, youtube_id, title, subscriber_count="12000", prices=None, **profile
):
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
    created = CollaborationProfile.objects.create(
        channel=channel, **{**defaults, **profile}
    )
    for code, amount in (prices or {"PLANNED": 500000}).items():
        CollaborationPrice.objects.create(profile=created, ppl_type=code, amount=amount)
    return channel


@override_settings(MATCHING_EMAIL_ENABLED=False)
class DiscoverFeedTests(TestCase):
    def setUp(self):
        self.brand_user = get_user_model().objects.create_user(username="pitch-business-test")
        self.creator_user = get_user_model().objects.create_user(username="pitch-creator-test")
        self.other_user = get_user_model().objects.create_user(username="pitch-other-test")
        self.business = make_business(self.brand_user, "역제안광고주")
        self.quiet = make_business(self.other_user, "조용한광고주")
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

    def test_company_filters_require_same_campaign_for_type_and_budget(self):
        self.campaign.desired_ppl_type = "SHORTS"
        self.campaign.save()
        Campaign.objects.create(
            business=self.business, mode="DIRECT", status="RECEIVED", published_at=timezone.now(),
            **{**PITCH_CAMPAIGN, "desired_ppl_type": "BRANDED", "budget_min": 5000000, "budget_max": 6000000},
        )
        payload = self.creator.get("/api/matching/discover/?ppl_type=BRANDED&budget_max=2000000").json()
        self.assertEqual(payload["total"], 0)
        payload = self.creator.get("/api/matching/discover/?ppl_type=SHORTS&budget_max=2000000").json()
        self.assertEqual(payload["total"], 2)

    def test_mixes_campaigns_and_companies(self):
        payload = self.creator.get("/api/matching/discover/").json()
        self.assertEqual(payload["total"], 3)
        kinds = sorted(entry["kind"] for entry in payload["items"])
        self.assertEqual(kinds, ["campaign", "company", "company"])
        campaign = next(entry["campaign"] for entry in payload["items"] if entry["kind"] == "campaign")
        self.assertEqual(campaign["title"], "역제안 공개 캠페인")
        self.assertEqual(campaign["company_name"], "역제안광고주")
        self.assertIsNone(campaign["my_application"])
        company = next(
            entry["company"] for entry in payload["items"]
            if entry["kind"] == "company" and entry["company"]["id"] == self.business.pk
        )
        self.assertEqual(company["name"], "역제안광고주")
        self.assertEqual(company["website"], "https://pitch.example.com")
        self.assertNotIn("categories", company)
        self.assertNotIn("formats", company)
        self.assertEqual((company["budget_min"], company["budget_max"]), (1000000, 2000000))
        self.assertEqual(len(company["open_campaigns"]), 1)
        self.assertEqual(
            company["reputation"], {"completed_campaigns": 0, "active_campaigns": 1}
        )
        self.assertIsNone(company["my_pitch"])
        raw = json.dumps(payload)
        for secret in ["역제안 담당자", "manager@pitch.example.com", "contact@pitch.example.com", "01012345678"]:
            self.assertNotIn(secret, raw)

    def test_company_list_groups_campaigns_and_preserves_quiet_advertisers(self):
        second = Campaign.objects.create(
            business=self.business, status="RECEIVED", mode="DIRECT",
            published_at=timezone.now() + timedelta(minutes=1),
            title="두 번째 공개 캠페인", **PITCH_CAMPAIGN,
        )
        third = Campaign.objects.create(
            business=self.business, status="RECEIVED", mode="DIRECT",
            published_at=timezone.now() + timedelta(minutes=2),
            title="세 번째 공개 캠페인", **PITCH_CAMPAIGN,
        )
        payload = self.creator.get("/api/matching/companies/").json()
        self.assertEqual(payload["total"], 2)
        company = next(c for c in payload["companies"] if c["id"] == self.business.pk)
        quiet = next(c for c in payload["companies"] if c["id"] == self.quiet.pk)
        self.assertEqual(company["open_campaign_count"], 3)
        self.assertEqual([c["id"] for c in company["open_campaigns"]], [str(third.pk), str(second.pk)])
        expanded = self.creator.get(
            f"/api/matching/companies/{self.business.pk}/campaigns/?limit=2&offset=2"
        ).json()
        self.assertEqual(expanded["total"], 3)
        self.assertEqual([c["id"] for c in expanded["campaigns"]], [str(self.campaign.pk)])
        self.assertEqual(quiet["open_campaign_count"], 0)
        self.assertEqual(quiet["open_campaigns"], [])
        self.assertNotIn("contact_email", json.dumps(payload))

    def test_company_list_filters_on_one_campaign_and_expands_all_public_campaigns(self):
        self.campaign.desired_ppl_type = "SHORTS"
        self.campaign.save()
        Campaign.objects.create(
            business=self.business, status="RECEIVED", mode="DIRECT",
            published_at=timezone.now(),
            title="고예산 브랜드 캠페인",
            **{**PITCH_CAMPAIGN, "desired_ppl_type": "BRANDED", "budget_min": 5000000, "budget_max": 6000000},
        )
        self.assertEqual(
            self.creator.get("/api/matching/companies/?ppl_type=BRANDED&budget_max=2000000").json()["total"], 0
        )
        match = self.creator.get("/api/matching/companies/?keyword=역제안 공개&budget_max=2000000").json()
        self.assertEqual(match["total"], 1)
        self.assertEqual(match["companies"][0]["open_campaign_count"], 2)
        self.assertEqual(match["companies"][0]["open_campaigns"][0]["id"], str(self.campaign.pk))
        expanded = self.creator.get(f"/api/matching/companies/{self.business.pk}/campaigns/?limit=1&offset=1").json()
        self.assertEqual(expanded["total"], 2)
        self.assertEqual(len(expanded["campaigns"]), 1)
        self.assertIn("rights", expanded["campaigns"][0])
        self.assertEqual(
            self.creator.get(f"/api/matching/companies/{self.business.pk}/campaigns/?offset=bad").status_code, 400
        )

    def test_company_list_and_expansion_exclude_blocked_business(self):
        Block.objects.create(user=self.creator_user, blocked_user=self.brand_user)
        payload = self.creator.get("/api/matching/companies/").json()
        self.assertEqual(payload["total"], 1)
        self.assertEqual(payload["companies"][0]["id"], self.quiet.pk)
        self.assertEqual(
            self.creator.get(f"/api/matching/companies/{self.business.pk}/campaigns/").status_code, 404
        )

    def test_campaign_carries_company_panel_fields(self):
        payload = self.creator.get("/api/matching/discover/").json()
        campaign = next(entry["campaign"] for entry in payload["items"] if entry["kind"] == "campaign")
        self.assertEqual(campaign["company_id"], self.business.pk)
        self.assertEqual(campaign["company_website"], "https://pitch.example.com")
        detail = self.creator.get(f"/api/matching/campaigns/{campaign['id']}/").json()["campaign"]
        self.assertEqual(detail["company_id"], self.business.pk)
        self.assertEqual(detail["company_website"], "https://pitch.example.com")

    def test_company_without_campaigns_stays_visible(self):
        payload = self.creator.get("/api/matching/discover/").json()
        company = next(
            entry["company"] for entry in payload["items"]
            if entry["kind"] == "company" and entry["company"]["id"] == self.quiet.pk
        )
        self.assertNotIn("categories", company)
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
        mine = make_business(self.creator_user, "내 광고주")
        payload = self.creator.get("/api/matching/discover/").json()
        company_ids = [entry["company"]["id"] for entry in payload["items"] if entry["kind"] == "company"]
        self.assertNotIn(mine.pk, company_ids)

    def test_shared_filters_and_ordering(self):
        self.assertEqual(
            self.creator.get("/api/matching/discover/?keyword=없는키워드").json()["total"], 0
        )
        payload = self.creator.get("/api/matching/discover/?keyword=역제안").json()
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
        self.assertEqual(self.creator.get("/api/matching/discover/?budget_min=x").status_code, 400)
        page = self.creator.get("/api/matching/discover/?limit=2&offset=2").json()
        self.assertEqual((page["total"], len(page["items"])), (3, 1))

    def test_hide_contacted_covers_applications_and_pitches(self):
        MatchOffer.objects.create(
            campaign=self.campaign, channel=self.channel, status="APPLIED", source="CREATOR_APPLIED",
            creator_fee=1500000, ppl_type="PLANNED", share_consented_at=timezone.now(),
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
            creator_fee=150000, ppl_type="SIMPLE", share_consented_at=timezone.now(),
            expires_at=timezone.now() + timedelta(days=14),
        )
        payload = self.creator.get("/api/matching/discover/?hide_contacted=1").json()
        kinds = sorted(entry["kind"] for entry in payload["items"])
        # 지원한 캠페인과 역제안한 광고주·캠페인이 함께 빠진다.
        self.assertEqual(payload["total"], 2)
        self.assertEqual(kinds, ["campaign", "company"])
        campaign = next(entry["campaign"] for entry in payload["items"] if entry["kind"] == "campaign")
        self.assertEqual(campaign["title"], "조용한 캠페인 2")
        company = next(entry["company"] for entry in payload["items"] if entry["kind"] == "company")
        self.assertEqual(company["name"], "역제안광고주")

    def test_discover_filters_by_desired_type(self):
        self.campaign.desired_ppl_type = "PLANNED"
        self.campaign.save()
        Campaign.objects.create(
            business=self.quiet, status="RECEIVED", mode="DIRECT",
            published_at=timezone.now(), title="조용한 쇼츠 캠페인",
            **{**PITCH_CAMPAIGN, "desired_ppl_type": "SHORTS"},
        )
        shorts = self.creator.get("/api/matching/discover/?ppl_type=SHORTS").json()
        self.assertEqual(
            sorted(entry["kind"] for entry in shorts["items"]), ["campaign", "company"]
        )
        campaign = next(
            entry["campaign"] for entry in shorts["items"] if entry["kind"] == "campaign"
        )
        self.assertEqual(campaign["title"], "조용한 쇼츠 캠페인")
        self.assertEqual(campaign["desired_ppl_type_label"], "쇼츠 PPL")
        company = next(
            entry["company"] for entry in shorts["items"] if entry["kind"] == "company"
        )
        self.assertEqual(company["name"], "조용한광고주")
        planned = self.creator.get("/api/matching/discover/?ppl_type=PLANNED").json()
        self.assertEqual(
            sorted(entry["kind"] for entry in planned["items"]), ["campaign", "company"]
        )
        self.assertEqual(
            self.creator.get("/api/matching/discover/?ppl_type=BOGUS").status_code, 400
        )

    def test_keyword_matches_business_name_on_campaigns(self):
        self.campaign.title = "여름 신상 알리기"
        self.campaign.brand = "여름브랜드"
        self.campaign.save()
        payload = self.creator.get("/api/matching/discover/?keyword=역제안광고주").json()
        self.assertEqual(
            sorted(entry["kind"] for entry in payload["items"]), ["campaign", "company"]
        )
        campaign = next(
            entry["campaign"] for entry in payload["items"] if entry["kind"] == "campaign"
        )
        self.assertEqual(campaign["title"], "여름 신상 알리기")

    def test_unspecified_desired_type_matches_any_ppl_filter(self):
        self.assertIsNone(self.campaign.desired_ppl_type)
        payload = self.creator.get("/api/matching/discover/?ppl_type=SHORTS").json()
        self.assertEqual(
            sorted(entry["kind"] for entry in payload["items"]), ["campaign", "company"]
        )

    def test_company_filters_ignore_unpublished_campaigns(self):
        Campaign.objects.create(
            business=self.quiet, status="NEEDS_INFO", mode="DIRECT",
            published_at=None, title="미공개 캠페인",
            **{**PITCH_CAMPAIGN, "budget_min": 100, "budget_max": 200},
        )
        budgeted = self.creator.get(
            "/api/matching/discover/?budget_min=50&budget_max=300"
        ).json()
        self.assertEqual(budgeted["total"], 0)

    def test_requires_verified_creator(self):
        self.channel.status = "PAUSED"
        self.channel.save()
        self.assertEqual(self.creator.get("/api/matching/discover/").status_code, 403)


@override_settings(MATCHING_EMAIL_ENABLED=False)
class CreatorDirectoryFilterTests(TestCase):
    def setUp(self):
        self.brand_user = get_user_model().objects.create_user(username="filter-business-test")
        self.creator_user = get_user_model().objects.create_user(username="filter-creator-test")
        self.business = make_business(self.brand_user, "필터광고주")
        CreatorProfile.objects.create(user=self.creator_user, consented_at=timezone.now())
        self.channel = make_channel(self.creator_user, "synthetic-filter-a", "가 채널", "12000")
        make_channel(
            self.creator_user, "synthetic-filter-b", "나 채널", "800",
            prices={"SIMPLE": 100000},
        )
        make_channel(
            self.creator_user, "synthetic-filter-c", "다 채널", None,
            prices={"BRANDED": 5000000},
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

    def test_fee_contains_exact_price(self):
        total, titles = self.titles("?fee_min=100000&fee_max=300000")
        self.assertEqual((total, titles), (1, ["나 채널"]))
        # 단일 확정가는 창 안에 들어와야 한다. 상한 없는 꼬리는 없다.
        total, _ = self.titles("?fee_min=6000000")
        self.assertEqual(total, 0)
        total, titles = self.titles("?fee_min=4000000")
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
            proposed_fee_min=1000000,
            proposed_fee_max=1000000,
            expires_at=timezone.now() + timedelta(days=14),
        )
        total, titles = self.titles(f"?hide_contacted=1&campaign_id={self.campaign.pk}")
        self.assertEqual(total, 2)
        self.assertNotIn("가 채널", titles)

    def test_my_proposal_badge_shared_per_channel(self):
        CollaborationPrice.objects.create(
            profile=self.channel.collaboration, ppl_type="SHORTS", amount=300000
        )
        MatchOffer.objects.create(
            campaign=self.campaign,
            channel=self.channel,
            status="SENT",
            source="BUSINESS_SOURCED",
            proposed_fee_min=1000000,
            proposed_fee_max=1000000,
            ppl_type="PLANNED",
            expires_at=timezone.now() + timedelta(days=14),
        )
        payload = self.brand.get(
            f"/api/business/creators/?campaign_id={self.campaign.pk}"
        ).json()
        rows = [c for c in payload["creators"] if c["title"] == "가 채널"]
        self.assertEqual(len(rows), 2)
        self.assertEqual({row["ppl_type"] for row in rows}, {"PLANNED", "SHORTS"})
        for row in rows:
            self.assertEqual(row["my_proposal"]["status"], "SENT")

    def test_channel_list_groups_prices_before_pagination_and_keeps_campaign_status(self):
        CollaborationPrice.objects.create(
            profile=self.channel.collaboration, ppl_type="SHORTS", amount=300000
        )
        offer = MatchOffer.objects.create(
            campaign=self.campaign, channel=self.channel, status="SENT",
            source="BUSINESS_SOURCED", proposed_fee_min=1000000,
            proposed_fee_max=1000000, expires_at=timezone.now() + timedelta(days=14),
        )
        payload = self.brand.get(
            f"/api/business/creator-channels/?campaign_id={self.campaign.pk}&ordering=fee_asc&limit=1&offset=1"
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
            self.brand.get("/api/business/creator-channels/?ppl_type=SHORTS&fee_min=400000").json()["total"], 0
        )
        found = self.brand.get("/api/business/creator-channels/?ppl_type=SHORTS&fee_max=400000").json()
        self.assertEqual(found["total"], 1)
        self.assertEqual(found["creators"][0]["channel_id"], str(self.channel.pk))
        self.assertEqual(
            self.brand.get("/api/business/creator-channels/?ordering=subscribers_desc").status_code, 400
        )
        Block.objects.create(user=self.brand_user, blocked_user=self.creator_user)
        self.assertEqual(self.brand.get("/api/business/creator-channels/").json()["total"], 0)


@override_settings(MATCHING_EMAIL_ENABLED=False)
class PitchTests(TestCase):
    def setUp(self):
        self.brand_user = get_user_model().objects.create_user(username="pitcher-business-test")
        self.creator_user = get_user_model().objects.create_user(username="pitcher-creator-test")
        self.business = make_business(self.brand_user, "피치광고주")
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
        body = {
            "client_key": f"pitch-{uuid.uuid4()}",
            **PITCH_BODY,
            "channel_id": str((channel or self.channel).pk),
            **extra,
        }
        return self.post(self.creator, f"/api/matching/companies/{business_id}/pitch/", body)

    def offer_action(self, client, offer_id, payload):
        prefix = "business" if client == self.brand else "matching"
        return self.post(client, f"/api/{prefix}/offers/{offer_id}/action/", payload)

    @patch("matching.views.MAX_CAMPAIGNS_PER_BUSINESS", 1)
    @patch("matching.views.MAX_ACTIVE_PITCHES_PER_BUSINESS", 1)
    def test_received_pitch_does_not_exhaust_business_campaign_quota(self):
        self.assertEqual(self.pitch().status_code, 201)
        response = self.post(self.brand, "/api/business/campaigns/save/", PITCH_CAMPAIGN)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(self.business.campaigns.filter(origin="BUSINESS").count(), 1)
        self.assertEqual(self.post(self.brand, "/api/business/campaigns/save/", PITCH_CAMPAIGN).status_code, 400)

    @patch("matching.views.MAX_ACTIVE_PITCHES_PER_BUSINESS", 1)
    def test_closed_pitch_history_does_not_block_future_pitches(self):
        offer_id = self.pitch().json()["offer"]["id"]
        self.assertEqual(self.offer_action(self.brand, offer_id, {"action": "decline"}).status_code, 200)
        self.assertEqual(self.pitch().status_code, 201)
        self.assertEqual(self.business.campaigns.filter(origin="PITCH").count(), 2)

    def test_idempotency_key_cannot_silently_target_another_business(self):
        self.assertEqual(self.pitch(client_key="same-target-key").status_code, 201)
        user = get_user_model().objects.create_user(username="other-pitch-target")
        other = make_business(user, "다른 광고주")
        response = self.pitch(business=other, client_key="same-target-key")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(other.campaigns.exists())

    def test_invalid_exact_prices_are_rejected_without_writes(self):
        for amount in [True, 1.9, 2**53, 2**64, float("inf")]:
            with self.subTest(amount=amount):
                self.assertEqual(self.pitch(creator_fee=amount).status_code, 400)
                response = self.post(self.creator, f"/api/matching/channels/{self.channel.pk}/profile/save/", {
                    "available": True, "prices": {"PLANNED": amount},
                })
                self.assertEqual(response.status_code, 400)
        self.assertFalse(self.business.campaigns.exists())
        self.assertEqual(self.channel.collaboration.prices.get(ppl_type="PLANNED").amount, 500000)

    def test_pitch_creates_shell_and_offer_visible_both_sides(self):
        response = self.pitch()
        self.assertEqual(response.status_code, 201)
        payload = response.json()
        offer = MatchOffer.objects.get(pk=payload["offer"]["id"])
        self.assertEqual((offer.status, offer.source), ("APPLIED", "CREATOR_PITCHED"))
        self.assertEqual((offer.creator_fee, offer.ppl_type), (1000000, "PLANNED"))
        self.assertIsNotNone(offer.share_consented_at)
        campaign = offer.campaign
        self.assertEqual(campaign.origin, "PITCH")
        self.assertEqual(campaign.status, "RECEIVED")
        self.assertIsNone(campaign.published_at)
        self.assertEqual((campaign.budget_min, campaign.budget_max), (1000000, 1000000))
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
        self.assertEqual(self.pitch(creator_fee=0).status_code, 400)
        self.assertEqual(self.pitch(creator_fee=True).status_code, 400)
        self.assertEqual(self.pitch(creator_fee=100.5).status_code, 400)
        self.assertEqual(self.pitch(ppl_type="BOGUS").status_code, 400)
        self.assertEqual(self.pitch(ppl_type="").status_code, 400)
        self.channel.status = "PAUSED"
        self.channel.save()
        self.assertEqual(self.pitch().status_code, 403)
        self.channel.status = "CONNECTED"
        self.channel.save()
        CollaborationProfile.objects.filter(channel=self.channel).update(consented_at=None)
        self.assertEqual(self.pitch().status_code, 400)
        CollaborationProfile.objects.filter(channel=self.channel).update(consented_at=timezone.now())
        CollaborationPrice.objects.filter(profile__channel=self.channel).delete()
        self.assertEqual(self.pitch().status_code, 400)
        CollaborationPrice.objects.create(
            profile=CollaborationProfile.objects.get(channel=self.channel),
            ppl_type="PLANNED",
            amount=500000,
        )
        self.business.status = "WAITLIST"
        self.business.save()
        self.assertEqual(self.pitch().status_code, 404)
        self.business.status = "REVIEW_APPROVED"
        self.business.save()
        Block.objects.create(user=self.creator_user, blocked_user=self.brand_user)
        self.assertEqual(self.pitch().status_code, 400)
        Block.objects.all().delete()
        own = make_business(self.creator_user, "내 피치광고주")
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

    def test_pitch_requires_client_key(self):
        body = {**PITCH_BODY, "channel_id": str(self.channel.pk)}
        response = self.post(
            self.creator, f"/api/matching/companies/{self.business.pk}/pitch/", body
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.pitch(client_key="").status_code, 400)
        self.assertEqual(self.pitch(client_key="k" * 65).status_code, 400)
        self.assertEqual(MatchOffer.objects.count(), 0)
        self.assertEqual(Campaign.objects.count(), 0)

    @patch("matching.views.MAX_ACTIVE_PITCHES_PER_BUSINESS", 0)
    def test_pitch_respects_active_inbound_cap(self):
        self.assertEqual(self.pitch().status_code, 400)
        self.assertEqual(Campaign.objects.count(), 0)
        self.assertEqual(MatchOffer.objects.count(), 0)

    def test_pitch_offer_failure_leaves_no_shell(self):
        with patch.object(
            MatchOffer.objects, "create", side_effect=IntegrityError("boom")
        ):
            self.assertEqual(self.pitch().status_code, 404)
        self.assertEqual(Campaign.objects.count(), 0)

    def test_pitch_shell_stays_out_of_company_budgets(self):
        self.assertEqual(self.pitch().status_code, 201)
        detail = self.creator.get(
            f"/api/matching/companies/{self.business.pk}/"
        ).json()["company"]
        self.assertEqual(detail["open_campaigns"], [])
        self.assertIsNone(detail["budget_min"])
        self.assertIsNone(detail["budget_max"])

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
                "channel_id": str(self.channel.pk), "creator_fee": 900000, "ppl_type": "SIMPLE",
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
