"""광고주의 인플루언서 탐색·직접 제안 경로를 검증한다."""

import json
import uuid
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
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
    Notification,
)

DIRECT_CAMPAIGN = {
    "brand": "역제안 브랜드",
    "objective": "브랜드·제품 인지도",
    "audience": "상관 없음",
    "budget_min": 1000000,
    "budget_max": 2000000,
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
            name="탐색광고주",
            website="https://directory.example.com",
            representative="탐색 담당자",
            login_email="manager@directory.example.com",
            status="REVIEW_APPROVED",
            consented_at=timezone.now(),
        )
        CreatorProfile.objects.create(user=self.creator_user, consented_at=timezone.now())
        self.channel = Channel.objects.create(
            user=self.creator_user,
            youtube_id="synthetic-directory-channel",
            metadata={"title": "탐색 채널"},
            next_sync_at=timezone.now() + timedelta(days=100),
        )
        self.profile = CollaborationProfile.objects.create(
            channel=self.channel,
            available=True,
            consented_at=timezone.now(),
        )
        CollaborationPrice.objects.create(
            profile=self.profile, ppl_type="PLANNED", amount=500000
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

    def make_channel(self, youtube_id, prices=None, **profile):
        channel = Channel.objects.create(
            user=self.creator_user,
            youtube_id=youtube_id,
            metadata={"title": f"탐색 채널 {youtube_id}"},
            next_sync_at=timezone.now() + timedelta(days=100),
        )
        defaults = {"available": True, "consented_at": timezone.now()}
        created = CollaborationProfile.objects.create(
            channel=channel, **{**defaults, **profile}
        )
        for code, amount in (prices or {"SIMPLE": 300000}).items():
            CollaborationPrice.objects.create(
                profile=created, ppl_type=code, amount=amount
            )
        return channel

    def test_directory_lists_available_creator(self):
        payload = self.brand.get("/api/business/creators/").json()
        self.assertEqual(payload["total"], 1)
        item = payload["creators"][0]
        self.assertEqual(item["title"], "탐색 채널")
        self.assertEqual(item["youtube_id"], "synthetic-directory-channel")
        self.assertEqual(item["ppl_type"], "PLANNED")
        self.assertEqual(item["ppl_type_label"], "기획 PPL")
        self.assertEqual(item["price"], 500000)
        self.assertIsNone(item["avg_views"])
        self.assertIsNone(item["cpv"])
        self.assertEqual(
            item["reputation"], {"completed_collabs": 0, "active_collabs": 0}
        )
        self.assertIsNone(item["my_proposal"])
        self.assertNotIn("manager@directory.example.com", json.dumps(payload))

    def test_directory_expands_ppl_type_rows_with_cpv(self):
        CollaborationPrice.objects.create(
            profile=self.profile, ppl_type="SHORTS", amount=1500000
        )
        self.channel.avg_views = 75000
        self.channel.avg_views_at = timezone.now()
        self.channel.save()
        payload = self.brand.get("/api/business/creators/").json()
        self.assertEqual(payload["total"], 2)
        rows = {item["ppl_type"]: item for item in payload["creators"]}
        self.assertEqual(set(rows), {"PLANNED", "SHORTS"})
        self.assertEqual(rows["PLANNED"]["price"], 500000)
        self.assertEqual(rows["PLANNED"]["avg_views"], 75000)
        self.assertEqual(rows["PLANNED"]["cpv"], round(500000 / 75000, 1))
        self.assertEqual(rows["SHORTS"]["cpv"], round(1500000 / 75000, 1))
        shorts = self.brand.get("/api/business/creators/?ppl_type=SHORTS").json()
        self.assertEqual(shorts["total"], 1)
        self.assertEqual(shorts["creators"][0]["ppl_type"], "SHORTS")
        self.assertEqual(
            self.brand.get("/api/business/creators/?ppl_type=BOGUS").status_code, 400
        )

    def test_directory_orders_by_cpv_with_nulls_last(self):
        cheap = self.make_channel("cpv-cheap-channel", prices={"SIMPLE": 100000})
        cheap.avg_views = 10000
        cheap.save()
        pricey = self.make_channel("cpv-pricey-channel", prices={"BRANDED": 1000000})
        pricey.avg_views = 10000
        pricey.save()
        # 평균 0과 미집계는 CPV가 없어 정렬 뒤에 둔다.
        zero = self.make_channel("cpv-zero-channel", prices={"SIMPLE": 1000})
        zero.avg_views = 0
        zero.save()

        def keys(query):
            payload = self.brand.get(f"/api/business/creators/{query}").json()
            return [
                (item["channel_id"], item["ppl_type"], item["cpv"])
                for item in payload["creators"]
            ]

        asc = keys("?ordering=cpv_asc")
        # cheap 10.0 < pricey 100.0 < setup 미집계·zero 순(동점 NULL은 최신 조건 순).
        self.assertEqual([row[2] for row in asc[:2]], [10.0, 100.0])
        self.assertEqual([row[2] for row in asc[2:]], [None, None])
        desc = keys("?ordering=cpv_desc")
        self.assertEqual([row[2] for row in desc[:2]], [100.0, 10.0])
        self.assertEqual([row[2] for row in desc[2:]], [None, None])

    def test_directory_hides_channels_without_prices(self):
        CollaborationPrice.objects.all().delete()
        self.assertEqual(self.brand.get("/api/business/creators/").json()["total"], 0)
        self.assertEqual(
            self.brand.get(f"/api/business/creators/{self.channel.pk}/").status_code,
            404,
        )

    def test_directory_filters_and_pagination(self):
        self.make_channel("second-directory-channel")
        self.assertEqual(
            self.brand.get("/api/business/creators/?keyword=second-directory-channel").json()["total"],
            1,
        )
        self.assertEqual(
            self.brand.get("/api/business/creators/?fee_min=100000&fee_max=200000").json()["total"],
            0,
        )
        page = self.brand.get("/api/business/creators/?limit=1&offset=1").json()
        self.assertEqual(len(page["creators"]), 1)
        self.assertEqual(page["total"], 2)
        self.assertEqual(self.brand.get("/api/business/creators/?limit=x").status_code, 400)

    def test_directory_requires_verified_business(self):
        self.business.status = "UNVERIFIED"
        self.business.save()
        self.assertEqual(self.brand.get("/api/business/creators/").status_code, 403)
        self.assertEqual(
            self.brand.get(f"/api/business/creators/{self.channel.pk}/").status_code, 403
        )

    def test_directory_excludes_blocked_unavailable_and_own(self):
        Block.objects.create(user=self.brand_user, blocked_user=self.creator_user)
        self.assertEqual(self.brand.get("/api/business/creators/").json()["total"], 0)
        self.assertEqual(
            self.brand.get(f"/api/business/creators/{self.channel.pk}/").status_code, 404
        )
        Block.objects.all().delete()
        CollaborationProfile.objects.filter(channel=self.channel).update(consented_at=None)
        self.assertEqual(self.brand.get("/api/business/creators/").json()["total"], 0)
        CollaborationProfile.objects.filter(channel=self.channel).update(consented_at=timezone.now())
        CollaborationPrice.objects.filter(profile__channel=self.channel).delete()
        self.assertEqual(self.brand.get("/api/business/creators/").json()["total"], 0)
        CollaborationPrice.objects.create(
            profile=CollaborationProfile.objects.get(channel=self.channel),
            ppl_type="PLANNED",
            amount=500000,
        )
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
        self.assertEqual(
            detail["prices"],
            [
                {
                    "ppl_type": "PLANNED",
                    "ppl_type_label": "기획 PPL",
                    "price": 500000,
                    "cpv": None,
                    "target_cpv": None,
                }
            ],
        )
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
            proposed_fee_min=1000000, proposed_fee_max=1000000,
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


@override_settings(MATCHING_EMAIL_ENABLED=False)
class BusinessProposalTests(TestCase):
    def setUp(self):
        self.brand_user = get_user_model().objects.create_user(username="proposal-business-test")
        self.creator_user = get_user_model().objects.create_user(username="proposal-creator-test")
        self.business = BusinessAccount.objects.create(
            user=self.brand_user,
            name="역제안광고주",
            website="https://proposal.example.com",
            representative="역제안 담당자",
            login_email="manager@proposal.example.com",
            status="REVIEW_APPROVED",
            consented_at=timezone.now(),
        )
        CreatorProfile.objects.create(user=self.creator_user, consented_at=timezone.now())
        self.channel = Channel.objects.create(
            user=self.creator_user,
            youtube_id="synthetic-proposal-channel",
            metadata={"title": "역제안 채널"},
            next_sync_at=timezone.now() + timedelta(days=100),
        )
        profile = CollaborationProfile.objects.create(
            channel=self.channel,
            available=True,
            consented_at=timezone.now(),
        )
        CollaborationPrice.objects.create(
            profile=profile, ppl_type="PLANNED", amount=500000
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
        self.creator = Client(HTTP_HOST="localhost:3100")
        self.brand.force_login(self.brand_user)
        self.brand.cookies["porturun_business_session"] = self.brand.cookies[
            "porturun_influencer_session"
        ].value
        self.creator.force_login(self.creator_user)

    def post(self, client, path, data):
        return client.post(path, json.dumps(data), content_type="application/json")

    def propose(self, **extra):
        payload = {
            "campaign_id": str(self.campaign.pk),
            "channel_id": str(self.channel.pk),
            "proposed_fee_min": 1000000, "proposed_fee_max": 1000000,
            "business_note": "역제안 메시지",
        }
        payload.update(extra)
        return self.post(self.brand, "/api/business/offers/propose/", payload)

    def offer_action(self, client, offer_id, payload):
        prefix = "business" if client == self.brand else "matching"
        return self.post(client, f"/api/{prefix}/offers/{offer_id}/action/", payload)

    def respond_interested(self, offer):
        return self.offer_action(
            self.creator,
            offer.pk,
            {
                "action": "interested",
                "creator_fee": 1000000, "ppl_type": "PLANNED",
                "idea": "수락 아이디어",
                "available_schedule": "수락 일정",
                "shared_fields": ["summary"],
            },
        )

    def test_rejects_pitch_shell_as_outbound_campaign(self):
        self.campaign.origin = "PITCH"
        self.campaign.published_at = None
        self.campaign.save()
        self.assertEqual(self.propose().status_code, 400)
        self.assertFalse(self.campaign.offers.exists())

    def test_proposal_rejects_lossy_and_out_of_range_fees(self):
        for value in [True, 1.9, 2**53, 2**64, float("inf")]:
            for field in ["proposed_fee_min", "proposed_fee_max"]:
                with self.subTest(value=value, field=field):
                    self.assertEqual(self.propose(**{field: value}).status_code, 400)
        self.assertFalse(self.campaign.offers.exists())

    def test_reusing_saved_offer_instance_does_not_erase_fee_range(self):
        offer = MatchOffer.objects.create(
            campaign=self.campaign, channel=self.channel, proposed_fee_min=1000000,
            proposed_fee_max=2000000, expires_at=timezone.now() + timedelta(days=1),
        )
        offer.idea = "후속 안내"
        offer.save()
        offer.refresh_from_db()
        self.assertEqual((offer.proposed_fee_min, offer.proposed_fee_max, offer.proposed_fee), (1000000, 2000000, 2000000))
        offer.proposed_fee_max = 3000000
        offer.save(update_fields=["proposed_fee_max"])
        offer.idea = "범위 수정 후 안내"
        offer.save()
        offer.refresh_from_db()
        self.assertEqual((offer.proposed_fee_min, offer.proposed_fee_max, offer.proposed_fee), (1000000, 3000000, 3000000))

    def test_propose_and_inboxes(self):
        response = self.propose()
        self.assertEqual(response.status_code, 201)
        offer = response.json()["offer"]
        self.assertEqual(offer["status"], "SENT")
        self.assertEqual(offer["source"], "BUSINESS_SOURCED")
        self.assertEqual(offer["business_note"], "역제안 메시지")
        self.assertIsNotNone(offer["expires_at"])
        mine = self.creator.get("/api/matching/offers/").json()["offers"]
        self.assertEqual(len(mine), 1)
        self.assertEqual(mine[0]["business_note"], "역제안 메시지")
        alerts = Notification.objects.filter(user=self.creator_user)
        self.assertEqual(alerts.count(), 1)
        self.assertIn("직접 보낸", alerts.first().text)
        outbox = self.brand.get("/api/business/offers/").json()["offers"]
        self.assertEqual(len(outbox), 1)
        self.assertEqual(outbox[0]["channel_title"], "역제안 채널")
        self.assertEqual(outbox[0]["channel_youtube_id"], "synthetic-proposal-channel")
        self.assertEqual(outbox[0]["reports"], {})
        self.assertIsNone(outbox[0]["creator_reputation"])

    def test_propose_stores_ppl_type_reference(self):
        response = self.propose(ppl_type="SHORTS")
        self.assertEqual(response.status_code, 201)
        offer = response.json()["offer"]
        self.assertEqual(offer["ppl_type"], "SHORTS")
        self.assertEqual(offer["ppl_type_label"], "쇼츠 PPL")
        self.assertEqual(self.propose(ppl_type="BOGUS").status_code, 400)

    def test_propose_guards(self):
        self.assertEqual(self.propose(proposed_fee_min=0, proposed_fee_max=0).status_code, 400)
        self.assertEqual(self.propose(business_note="").status_code, 400)
        self.assertEqual(self.propose(business_note="가" * 5001).status_code, 400)
        self.assertEqual(self.propose(campaign_id="not-a-uuid").status_code, 400)
        self.assertEqual(self.propose(channel_id="not-a-uuid").status_code, 400)
        self.assertEqual(self.propose(channel_id=str(uuid.uuid4())).status_code, 404)
        self.business.status = "UNVERIFIED"
        self.business.save()
        self.assertEqual(self.propose().status_code, 403)
        self.business.status = "REVIEW_APPROVED"
        self.business.save()
        self.campaign.status = "DRAFT"
        self.campaign.save()
        self.assertEqual(self.propose().status_code, 400)
        self.campaign.status = "RECEIVED"
        self.campaign.mode = "OPERATOR"
        self.campaign.save()
        self.assertEqual(self.propose().status_code, 400)
        self.campaign.mode = "DIRECT"
        self.campaign.save()
        other = BusinessAccount.objects.create(
            user=get_user_model().objects.create_user(username="proposal-other-test"),
            name="다른광고주",
            website="https://other.example.com",
            representative="다른 담당자",
            status="REVIEW_APPROVED",
        )
        foreign = Campaign.objects.create(
            business=other, status="RECEIVED", mode="DIRECT", **DIRECT_CAMPAIGN
        )
        self.assertEqual(self.propose(campaign_id=str(foreign.pk)).status_code, 404)
        self.channel.user = self.brand_user
        self.channel.save()
        self.assertEqual(self.propose().status_code, 400)
        self.channel.user = self.creator_user
        self.channel.save()
        Block.objects.create(user=self.creator_user, blocked_user=self.brand_user)
        self.assertEqual(self.propose().status_code, 400)
        Block.objects.all().delete()
        CollaborationProfile.objects.filter(channel=self.channel).update(consented_at=None)
        self.assertEqual(self.propose().status_code, 400)
        CollaborationProfile.objects.filter(channel=self.channel).update(consented_at=timezone.now())
        CollaborationPrice.objects.filter(profile__channel=self.channel).delete()
        self.assertEqual(self.propose().status_code, 400)
        CollaborationPrice.objects.create(
            profile=CollaborationProfile.objects.get(channel=self.channel),
            ppl_type="PLANNED",
            amount=500000,
        )
        self.channel.status = "PAUSED"
        self.channel.save()
        self.assertEqual(self.propose().status_code, 400)
        self.channel.status = "CONNECTED"
        self.channel.save()
        self.assertEqual(self.propose().status_code, 201)
        self.assertEqual(self.propose().status_code, 400)

    @patch("matching.views.MAX_BUSINESS_PROPOSALS_PER_DAY", 0)
    def test_propose_daily_cap(self):
        self.assertEqual(self.propose().status_code, 400)

    def test_repropose_after_decline(self):
        self.assertEqual(self.propose().status_code, 201)
        offer = MatchOffer.objects.get()
        self.assertEqual(
            self.offer_action(self.creator, offer.pk, {"action": "decline"}).status_code,
            200,
        )
        response = self.propose(business_note="다시 보낸 메시지")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["offer"]["business_note"], "다시 보낸 메시지")
        self.assertEqual(MatchOffer.objects.count(), 1)

    def test_repropose_after_expiry(self):
        self.assertEqual(self.propose().status_code, 201)
        offer = MatchOffer.objects.get()
        offer.status = "COUNTER"
        offer.expires_at = timezone.now() - timedelta(seconds=1)
        offer.save()
        response = self.propose(business_note="기한 만료 후 다시 보낸 메시지")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["offer"]["status"], "SENT")
        self.assertEqual(MatchOffer.objects.count(), 1)

    def test_business_withdraw(self):
        self.assertEqual(self.propose().status_code, 201)
        offer = MatchOffer.objects.get()
        self.assertEqual(
            self.offer_action(self.brand, offer.pk, {"action": "withdraw"}).status_code,
            200,
        )
        offer.refresh_from_db()
        self.assertEqual(offer.status, "WITHDRAWN")
        self.assertTrue(
            Notification.objects.filter(
                user=self.creator_user, target=f"offer:{offer.pk}"
            ).exists()
        )
        self.assertEqual(
            self.offer_action(self.brand, offer.pk, {"action": "withdraw"}).status_code,
            404,
        )

    def test_withdraw_after_interested_and_select_guards(self):
        self.assertEqual(self.propose().status_code, 201)
        offer = MatchOffer.objects.get()
        self.assertEqual(self.respond_interested(offer).status_code, 200)
        self.assertEqual(
            self.offer_action(self.brand, offer.pk, {"action": "withdraw"}).status_code,
            200,
        )
        offer.refresh_from_db()
        self.assertEqual(offer.status, "WITHDRAWN")
        self.assertEqual(self.propose().status_code, 201)
        offer = MatchOffer.objects.get()
        self.assertEqual(self.respond_interested(offer).status_code, 200)
        self.assertEqual(
            self.offer_action(self.brand, offer.pk, {"action": "select"}).status_code,
            200,
        )
        self.assertEqual(
            self.offer_action(self.brand, offer.pk, {"action": "withdraw"}).status_code,
            400,
        )

    def test_full_flow_to_confirm(self):
        self.assertEqual(self.propose().status_code, 201)
        offer = MatchOffer.objects.get()
        self.assertEqual(self.respond_interested(offer).status_code, 200)
        self.assertEqual(
            self.offer_action(self.brand, offer.pk, {"action": "select"}).status_code,
            200,
        )
        self.assertEqual(
            self.offer_action(
                self.brand, offer.pk, {"action": "propose_terms", "final_terms": "역제안 조건"}
            ).status_code,
            200,
        )
        self.assertEqual(
            self.offer_action(
                self.brand, offer.pk, {"action": "approve_terms", "terms_version": 1}
            ).status_code,
            200,
        )
        self.assertEqual(
            self.offer_action(
                self.creator, offer.pk, {"action": "approve_terms", "terms_version": 1}
            ).status_code,
            200,
        )
        offer.refresh_from_db()
        self.campaign.refresh_from_db()
        self.assertEqual(offer.status, "CONFIRMED")
        self.assertEqual(self.campaign.status, "AGREED")

    def test_housekeeping_does_not_expire_an_offer_renewed_after_scan(self):
        offer_id = self.propose().json()["offer"]["id"]
        MatchOffer.objects.filter(pk=offer_id).update(expires_at=timezone.now() - timedelta(days=1))
        future = timezone.now() + timedelta(days=14)

        def renew_before_lock(**kwargs):
            MatchOffer.objects.filter(pk=offer_id).update(expires_at=future)
            return Campaign.objects.get(**kwargs)

        with patch("matching.services.Campaign.objects.select_for_update") as locked:
            locked.return_value.get.side_effect = renew_before_lock
            from .services import housekeeping
            housekeeping()
        offer = MatchOffer.objects.get(pk=offer_id)
        self.assertEqual((offer.status, offer.expires_at), ("SENT", future))

    def test_expiry_messages_for_direct_proposal(self):
        from matching.services import housekeeping

        self.assertEqual(self.propose().status_code, 201)
        offer = MatchOffer.objects.get()
        offer.expires_at = timezone.now() - timedelta(minutes=1)
        offer.save()
        housekeeping()
        creator_text = Notification.objects.filter(user=self.creator_user).order_by("-id").first().text
        self.assertIn("직접 제안", creator_text)
        self.assertNotIn("포투런", creator_text)
        self.assertTrue(
            Notification.objects.filter(user=self.brand_user).exclude(
                text__contains="지원"
            ).exists()
        )
        offer.refresh_from_db()
        self.assertEqual(offer.status, "EXPIRED")

    def test_expiry_message_for_accepted_direct_proposal(self):
        from matching.services import housekeeping

        self.assertEqual(self.propose().status_code, 201)
        offer = MatchOffer.objects.get()
        self.assertEqual(self.respond_interested(offer).status_code, 200)
        offer.refresh_from_db()
        offer.expires_at = timezone.now() - timedelta(minutes=1)
        offer.save()
        housekeeping()
        business_text = (
            Notification.objects.filter(user=self.brand_user).order_by("-id").first().text
        )
        self.assertIn("다시 제안", business_text)
        self.assertNotIn("포투런", business_text)

    def test_campaign_next_action_for_sent_proposal(self):
        self.assertEqual(self.propose().status_code, 201)
        campaign = self.brand.get("/api/business/campaigns/").json()["campaigns"][0]
        self.assertEqual(campaign["next_action"]["label"], "제안 응답 대기")
        offer = MatchOffer.objects.get()
        self.assertEqual(
            self.offer_action(self.creator, offer.pk, {"action": "decline"}).status_code,
            200,
        )
        campaign = self.brand.get("/api/business/campaigns/").json()["campaigns"][0]
        self.assertEqual(campaign["next_action"]["label"], "지원 도착 대기")
