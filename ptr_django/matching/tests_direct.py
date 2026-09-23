"""직접 거래 모드·신고·차단·횟수 제한의 경계를 검증한다."""

import json
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.db import IntegrityError, connection
from django.forms import modelform_factory
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from creators.models import Channel, CreatorProfile

from .admin import CampaignAdminForm, OfferAdminForm, ReportAdmin, SchedulePlanAdminForm
from .models import (
    Block,
    BusinessAccount,
    Campaign,
    CampaignMessage,
    CollaborationPrice,
    CollaborationProfile,
    MatchOffer,
    OperationLog,
    Report,
    SchedulePlan,
)
from .services import blocked_between, publish_offer


@override_settings(MATCHING_EMAIL_ENABLED=False)
class DirectSafetyTests(TestCase):
    def setUp(self):
        self.brand_user = get_user_model().objects.create_user(username="direct-business-test")
        self.creator_user = get_user_model().objects.create_user(username="direct-creator-test")
        self.other = get_user_model().objects.create_user(username="direct-other-test")
        self.business = BusinessAccount.objects.create(
            user=self.brand_user,
            name="검증광고주",
            website="https://brand.example.com",
            representative="검증 담당자",
            login_email="manager@brand.example.com",
            status="REVIEW_APPROVED",
            consented_at=timezone.now(),
        )
        CreatorProfile.objects.create(user=self.creator_user, consented_at=timezone.now())
        CreatorProfile.objects.create(user=self.other, consented_at=timezone.now())
        self.channel = Channel.objects.create(
            user=self.creator_user,
            youtube_id="synthetic-direct-channel",
            metadata={"title": "검증 채널"},
            next_sync_at=timezone.now() + timedelta(days=100),
        )
        # 무관한 사용자의 접근 범위 검증이 인증 게이트에 가려지지 않게 한다.
        Channel.objects.create(
            user=self.other,
            youtube_id="synthetic-direct-stranger-channel",
            metadata={"title": "무관한 채널"},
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
            status="SOURCING",
            title="검증용 캠페인",
            mode="OPERATOR",
            brand="검증용 브랜드",
            objective="브랜드·제품 인지도",
            audience="상관 없음",
            budget_min=1000000,
            budget_max=2000000,
            schedule="협의",
            deliverables="영상 1건",
            rights="2차 활용: 없음 · 경쟁사 제한: 없음",
        )
        self.offer = MatchOffer.objects.create(
            campaign=self.campaign,
            channel=self.channel,
            proposed_fee_min=1000000, proposed_fee_max=1000000,
            expires_at=timezone.now() + timedelta(days=3),
        )
        self.brand = Client(HTTP_HOST="localhost:3200")
        self.creator = Client(HTTP_HOST="localhost:3100")
        self.stranger = Client(HTTP_HOST="localhost:3100")
        self.brand.force_login(self.brand_user)
        self.brand.cookies["porturun_business_session"] = self.brand.cookies[
            "porturun_influencer_session"
        ].value
        self.creator.force_login(self.creator_user)
        self.stranger.force_login(self.other)

    def post(self, client, path, data):
        return client.post(path, json.dumps(data), content_type="application/json")

    def respond(self):
        return self.post(
            self.creator,
            f"/api/matching/offers/{self.offer.pk}/action/",
            {
                "action": "interested",
                "creator_fee": 1000000, "ppl_type": "PLANNED",
                "idea": "검증 아이디어",
                "available_schedule": "검증 일정",
                "shared_fields": ["summary"],
            },
        )

    def test_new_campaign_defaults_to_direct_mode(self):
        response = self.post(
            self.brand,
            "/api/business/campaigns/save/",
            {
                "brand": "신규 브랜드",
                "objective": "브랜드·제품 인지도",
                "audience": "상관 없음",
                "budget_min": 1000000,
                "budget_max": 2000000,
                "schedule": "협의",
                "deliverables": "영상 1건",
                "rights": "2차 활용: 없음 · 경쟁사 제한: 없음",
            },
        )
        self.assertEqual(response.status_code, 201)
        campaign = response.json()["campaign"]
        self.assertEqual(campaign["mode"], "DIRECT")
        self.assertEqual(campaign["mode_label"], "직접 거래")
        self.assertIsNone(campaign["published_at"])
        self.assertEqual(Campaign.objects.get(pk=campaign["id"]).mode, "DIRECT")

    def test_admin_note_requirement_only_for_operator_mode(self):
        form_class = modelform_factory(Campaign, form=CampaignAdminForm, fields="__all__")
        payload = {
            "business": self.business.pk,
            "title": "검증용 캠페인",
            "brand": "검증용 브랜드",
            "objective": "브랜드·제품 인지도",
            "audience": "상관 없음",
            "budget_min": 1000000,
            "budget_max": 2000000,
            "schedule": "협의",
            "deliverables": "영상 1건",
            "rights": "2차 활용: 없음 · 경쟁사 제한: 없음",
            "revisions": 1,
            "status": "SOURCING",
            "origin": "BUSINESS",
            "public_note": "",
            "reply_text": "",
        }
        direct = form_class({**payload, "mode": "DIRECT"}, instance=self.campaign)
        self.assertTrue(direct.is_valid(), direct.errors)
        operator = form_class({**payload, "mode": "OPERATOR"}, instance=self.campaign)
        self.assertFalse(operator.is_valid())
        self.assertIn("진행 안내", " ".join(operator.non_field_errors()))

    def test_report_offer_and_guards(self):
        publish_offer(self.offer.pk, self.brand_user)
        response = self.post(
            self.creator,
            "/api/matching/reports/",
            {"offer_id": str(self.offer.pk), "reason": "SPAM", "detail": "검증 신고"},
        )
        self.assertEqual(response.status_code, 201)
        report = Report.objects.get()
        self.assertEqual(report.reported_user, self.brand_user)
        self.assertEqual(report.campaign, self.campaign)
        self.assertEqual(report.status, "PENDING")
        listed = self.creator.get("/api/matching/reports/").json()["reports"]
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["reason_label"], "스팸·도배")
        self.assertEqual(
            self.post(
                self.creator,
                "/api/matching/reports/",
                {"offer_id": str(self.offer.pk), "reason": "SPAM"},
            ).status_code,
            400,
        )
        for payload, _ in [
            ({"offer_id": str(self.offer.pk), "reason": "WRONG"}, "사유"),
            ({"offer_id": str(self.offer.pk), "reason": "SPAM", "detail": "가" * 1001}, "내용"),
            ({"reason": "SPAM"}, "대상"),
            ({"offer_id": "not-a-uuid", "reason": "SPAM"}, "대상"),
        ]:
            self.assertEqual(
                self.post(self.creator, "/api/matching/reports/", payload).status_code, 400
            )
        self.assertEqual(
            self.post(
                self.stranger,
                "/api/matching/reports/",
                {"offer_id": str(self.offer.pk), "reason": "SPAM"},
            ).status_code,
            404,
        )

    def test_report_campaign_path_and_business_offer_path(self):
        publish_offer(self.offer.pk, self.brand_user)
        self.assertEqual(self.respond().status_code, 200)
        response = self.post(
            self.brand,
            "/api/business/reports/",
            {"offer_id": str(self.offer.pk), "reason": "OFF_PLATFORM"},
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(Report.objects.get(reporter=self.brand_user).reported_user, self.creator_user)
        self.assertEqual(
            self.post(
                self.brand,
                "/api/business/reports/",
                {"campaign_id": str(self.campaign.pk), "reason": "SPAM"},
            ).status_code,
            400,
        )
        other_campaign = Campaign.objects.create(
            business=self.business,
            status="SOURCING",
            brand="두 번째 브랜드",
            mode="OPERATOR",
            objective="브랜드·제품 인지도",
            audience="상관 없음",
            budget_min=1000000,
            budget_max=2000000,
            schedule="협의",
            deliverables="영상 1건",
            rights="2차 활용: 없음 · 경쟁사 제한: 없음",
        )
        other_offer = MatchOffer.objects.create(
            campaign=other_campaign,
            channel=self.channel,
            proposed_fee_min=500000, proposed_fee_max=500000,
            expires_at=timezone.now() + timedelta(days=3),
        )
        publish_offer(other_offer.pk, self.brand_user)
        response = self.post(
            self.creator,
            "/api/matching/reports/",
            {"campaign_id": str(other_campaign.pk), "reason": "INAPPROPRIATE"},
        )
        self.assertEqual(response.status_code, 201)
        self.assertIsNone(response.json()["report"]["offer_id"])

    @patch("matching.views.MAX_REPORTS_PER_DAY", 0)
    def test_report_daily_cap(self):
        publish_offer(self.offer.pk, self.brand_user)
        self.assertEqual(
            self.post(
                self.creator,
                "/api/matching/reports/",
                {"offer_id": str(self.offer.pk), "reason": "SPAM"},
            ).status_code,
            400,
        )

    def test_block_and_unblock(self):
        publish_offer(self.offer.pk, self.brand_user)
        self.assertEqual(self.respond().status_code, 200)
        response = self.post(
            self.creator, "/api/matching/blocks/", {"offer_id": str(self.offer.pk)}
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["block"]["display"], "검증광고주")
        self.assertTrue(blocked_between(self.creator_user.pk, self.brand_user.pk))
        self.assertTrue(blocked_between(self.brand_user.pk, self.creator_user.pk))
        self.assertFalse(blocked_between(self.creator_user.pk, self.creator_user.pk))
        listed = self.creator.get("/api/matching/blocks/").json()["blocks"]
        self.assertEqual(len(listed), 1)
        self.assertEqual(
            self.post(
                self.creator, "/api/matching/blocks/", {"offer_id": str(self.offer.pk)}
            ).status_code,
            400,
        )
        response = self.post(
            self.brand, "/api/business/blocks/", {"offer_id": str(self.offer.pk)}
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["block"]["display"], "검증 채널")
        self.assertEqual(
            self.post(
                self.stranger, "/api/matching/blocks/", {"offer_id": str(self.offer.pk)}
            ).status_code,
            404,
        )
        self.assertEqual(self.post(self.creator, "/api/matching/blocks/", {}).status_code, 400)
        block_id = Block.objects.get(user=self.creator_user).pk
        self.assertEqual(
            self.post(self.creator, f"/api/matching/blocks/{block_id}/delete/", {}).status_code,
            200,
        )
        self.assertFalse(Block.objects.filter(user=self.creator_user).exists())

    def test_message_minute_limit(self):
        publish_offer(self.offer.pk, self.brand_user)
        self.assertEqual(self.respond().status_code, 200)
        path = f"/api/matching/offers/{self.offer.pk}/room/messages/"
        for index in range(20):
            response = self.post(
                self.creator, path, {"text": f"검증 메시지 {index}", "client_key": f"key-{index}"}
            )
            self.assertEqual(response.status_code, 201)
        self.assertEqual(
            self.post(self.creator, path, {"text": "스물한 번째", "client_key": "key-last"}).status_code,
            400,
        )

    def test_report_admin_action_marks_status(self):
        report = Report.objects.create(
            reporter=self.creator_user,
            reported_user=self.brand_user,
            offer=self.offer,
            campaign=self.campaign,
            reason="SPAM",
        )
        tool = ReportAdmin(Report, admin.site)
        tool.mark_actioned(SimpleNamespace(user=self.brand_user), Report.objects.all())
        report.refresh_from_db()
        self.assertEqual(report.status, "ACTIONED")
        self.assertTrue(
            OperationLog.objects.filter(action="직접 거래 신고 처리: ACTIONED").exists()
        )

DIRECT_CAMPAIGN = {
    "brand": "지원형 브랜드",
    "desired_ppl_type": "PLANNED",
    "objective": "브랜드·제품 인지도",
    "audience": "상관 없음",
    "budget_min": 1000000,
    "budget_max": 2000000,
    "schedule": "협의",
    "deliverables": "영상 1건",
    "rights": "2차 활용: 없음 · 경쟁사 제한: 없음",
    "revisions": 1,
}

DIRECT_PITCH = {
    "creator_fee": 1200000, "ppl_type": "PLANNED",
    "idea": "지원 아이디어",
    "available_schedule": "지원 일정",
    "shared_fields": ["summary"],
}


@override_settings(MATCHING_EMAIL_ENABLED=False)
class DirectMarketTests(TestCase):
    def setUp(self):
        self.brand_user = get_user_model().objects.create_user(username="market-business-test")
        self.creator_user = get_user_model().objects.create_user(username="market-creator-test")
        self.business = BusinessAccount.objects.create(
            user=self.brand_user,
            name="지원형광고주",
            website="https://market.example.com",
            representative="지원 담당자",
            login_email="manager@market.example.com",
            status="REVIEW_APPROVED",
            consented_at=timezone.now(),
        )
        CreatorProfile.objects.create(user=self.creator_user, consented_at=timezone.now())
        self.channel = Channel.objects.create(
            user=self.creator_user,
            youtube_id="synthetic-market-channel",
            metadata={"title": "지원 채널"},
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
            title="지원형 캠페인",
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

    def apply(self, campaign=None, channel=None, **extra):
        campaign = campaign or self.campaign
        channel = channel or self.channel
        return self.post(
            self.creator,
            f"/api/matching/campaigns/{campaign.pk}/apply/",
            {"channel_id": str(channel.pk), **DIRECT_PITCH, **extra},
        )

    def make_channel(self, youtube_id):
        channel = Channel.objects.create(
            user=self.creator_user,
            youtube_id=youtube_id,
            metadata={"title": f"지원 채널 {youtube_id}"},
            next_sync_at=timezone.now() + timedelta(days=100),
        )
        profile = CollaborationProfile.objects.create(
            channel=channel,
            available=True,
            consented_at=timezone.now(),
        )
        CollaborationPrice.objects.create(
            profile=profile, ppl_type="PLANNED", amount=500000
        )
        return channel

    def offer_action(self, client, offer_id, payload):
        prefix = "business" if client == self.brand else "matching"
        return self.post(client, f"/api/{prefix}/offers/{offer_id}/action/", payload)

    def test_submit_publishes_direct_only(self):
        response = self.post(
            self.brand, "/api/business/campaigns/save/", {**DIRECT_CAMPAIGN, "submit": True}
        )
        self.assertEqual(response.status_code, 201)
        campaign = response.json()["campaign"]
        self.assertEqual(campaign["status"], "RECEIVED")
        self.assertIsNotNone(campaign["published_at"])
        self.assertIn("공개", campaign["public_note"])
        operator = Campaign.objects.create(
            business=self.business, status="DRAFT", mode="OPERATOR", **DIRECT_CAMPAIGN
        )
        response = self.post(
            self.brand,
            f"/api/business/campaigns/{operator.pk}/save/",
            {**DIRECT_CAMPAIGN, "submit": True},
        )
        self.assertEqual(response.status_code, 200)
        submitted = response.json()["campaign"]
        self.assertIsNone(submitted["published_at"])
        self.assertIn("포투런", submitted["public_note"])

    def test_publish_toggle(self):
        path = f"/api/business/campaigns/{self.campaign.pk}/publish/"
        self.assertEqual(self.post(self.brand, path, {"publish": False}).status_code, 200)
        self.campaign.refresh_from_db()
        self.assertIsNone(self.campaign.published_at)
        self.assertEqual(self.post(self.brand, path, {"publish": True}).status_code, 200)
        self.campaign.refresh_from_db()
        self.assertIsNotNone(self.campaign.published_at)
        self.assertEqual(self.post(self.brand, path, {}).status_code, 400)
        draft = Campaign.objects.create(
            business=self.business, status="DRAFT", mode="DIRECT", **DIRECT_CAMPAIGN
        )
        self.assertEqual(
            self.post(self.brand, f"/api/business/campaigns/{draft.pk}/publish/", {"publish": True}).status_code,
            400,
        )
        self.campaign.mode = "OPERATOR"
        self.campaign.save()
        self.assertEqual(self.post(self.brand, path, {"publish": False}).status_code, 400)

    def test_discover_feed_masks_filters_and_paginates(self):
        hidden = Campaign.objects.create(
            business=self.business,
            status="RECEIVED",
            mode="DIRECT",
            published_at=None,
            title="비공개 캠페인",
            **{**DIRECT_CAMPAIGN, "budget_min": 5000000, "budget_max": 6000000},
        )
        payload = self.creator.get("/api/matching/discover/").json()
        self.assertEqual(payload["total"], 2)
        kinds = sorted(item["kind"] for item in payload["items"])
        self.assertEqual(kinds, ["campaign", "company"])
        item = next(entry["campaign"] for entry in payload["items"] if entry["kind"] == "campaign")
        self.assertEqual(item["company_name"], "지원형광고주")
        self.assertEqual(item["company_verification"], "승인 완료")
        self.assertNotIn("manager@market.example.com", json.dumps(item))
        self.assertIsNone(item["my_application"])
        company = next(entry["company"] for entry in payload["items"] if entry["kind"] == "company")
        self.assertEqual(company["name"], "지원형광고주")
        self.assertNotIn("manager@market.example.com", json.dumps(company))
        self.assertEqual(
            self.creator.get("/api/matching/discover/?keyword=없는키워드").json()["total"], 0
        )
        pricey = self.creator.get("/api/matching/discover/?budget_min=5000000").json()
        # 미공개 캠페인의 예산으로는 광고주도 매칭되지 않는다. 공개해야 양쪽에 뜬다.
        self.assertEqual(pricey["items"], [])
        hidden.published_at = timezone.now()
        hidden.save()
        published = self.creator.get("/api/matching/discover/?budget_min=5000000").json()
        self.assertEqual(published["total"], 2)
        self.assertEqual(
            self.creator.get("/api/matching/discover/?budget_min=x").status_code, 400
        )
        page = self.creator.get("/api/matching/discover/?limit=1&offset=1").json()
        self.assertEqual((page["total"], len(page["items"])), (3, 1))
        self.assertEqual(self.creator.get("/api/matching/discover/?limit=x").status_code, 400)
        detail = self.creator.get(f"/api/matching/campaigns/{self.campaign.pk}/").json()["campaign"]
        self.assertEqual(detail["brand"], "지원형 브랜드")
        Block.objects.create(user=self.creator_user, blocked_user=self.brand_user)
        self.assertEqual(self.creator.get("/api/matching/discover/").json()["total"], 0)
        self.assertEqual(
            self.creator.get(f"/api/matching/campaigns/{self.campaign.pk}/").status_code, 404
        )

    def test_own_business_campaign_is_excluded(self):
        business = BusinessAccount.objects.create(
            user=self.creator_user,
            name="겸직광고주",
            website="https://dual.example.com",
            representative="겸직 담당자",
            status="REVIEW_APPROVED",
        )
        own = Campaign.objects.create(
            business=business,
            status="RECEIVED",
            mode="DIRECT",
            published_at=timezone.now(),
            **DIRECT_CAMPAIGN,
        )
        payload = self.creator.get("/api/matching/discover/").json()
        campaign_ids = [
            entry["campaign"]["id"] for entry in payload["items"] if entry["kind"] == "campaign"
        ]
        company_ids = [
            entry["company"]["id"] for entry in payload["items"] if entry["kind"] == "company"
        ]
        self.assertNotIn(str(own.pk), campaign_ids)
        self.assertNotIn(business.pk, company_ids)
        self.assertEqual(
            self.post(
                self.creator,
                f"/api/matching/campaigns/{own.pk}/apply/",
                {"channel_id": str(self.channel.pk), **DIRECT_PITCH},
            ).status_code,
            400,
        )

    def test_apply_allows_type_mismatch_with_desired(self):
        # 희망 유형은 참고 표시라 오퍼 유형과 달라도 지원된다.
        self.assertEqual(self.campaign.desired_ppl_type, "PLANNED")
        response = self.apply(ppl_type="SHORTS")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["offer"]["ppl_type"], "SHORTS")

    def test_apply_and_business_inbox(self):
        response = self.apply()
        self.assertEqual(response.status_code, 201)
        offer = response.json()["offer"]
        self.assertEqual(offer["status"], "APPLIED")
        self.assertEqual(offer["source"], "CREATOR_APPLIED")
        self.assertIsNotNone(offer["expires_at"])
        inbox = self.brand.get("/api/business/offers/").json()["offers"]
        self.assertEqual(len(inbox), 1)
        self.assertEqual(inbox[0]["channel_title"], "지원 채널")
        self.assertEqual(inbox[0]["idea"], "지원 아이디어")
        filtered = self.brand.get(
            f"/api/business/offers/?campaign_id={self.campaign.pk}"
        ).json()["offers"]
        self.assertEqual(len(filtered), 1)
        self.assertEqual(self.brand.get("/api/business/offers/?campaign_id=nope").status_code, 400)
        feed = self.creator.get("/api/matching/discover/").json()["items"]
        mine = next(entry["campaign"] for entry in feed if entry["kind"] == "campaign")["my_application"]
        self.assertEqual(mine["status"], "APPLIED")

    def test_apply_guards(self):
        self.assertEqual(self.apply(channel_id="not-a-uuid").status_code, 400)
        self.channel.status = "PAUSED"
        self.channel.save()
        self.assertEqual(self.apply().status_code, 403)
        self.channel.status = "CONNECTED"
        self.channel.save()
        CollaborationProfile.objects.filter(channel=self.channel).update(consented_at=None)
        self.assertEqual(self.apply().status_code, 400)
        CollaborationProfile.objects.filter(channel=self.channel).update(consented_at=timezone.now())
        CollaborationPrice.objects.filter(profile__channel=self.channel).delete()
        self.assertEqual(self.apply().status_code, 400)
        CollaborationPrice.objects.create(
            profile=CollaborationProfile.objects.get(channel=self.channel),
            ppl_type="PLANNED",
            amount=500000,
        )
        self.assertEqual(self.apply(creator_fee=0).status_code, 400)
        self.assertEqual(self.apply(ppl_type="BOGUS").status_code, 400)
        self.assertEqual(self.apply(shared_fields=["unknown"]).status_code, 400)
        self.business.status = "UNVERIFIED"
        self.business.save()
        self.assertEqual(self.apply().status_code, 400)
        self.business.status = "REVIEW_APPROVED"
        self.business.save()
        self.assertEqual(self.apply().status_code, 201)
        self.assertEqual(self.apply().status_code, 400)
        Block.objects.create(user=self.brand_user, blocked_user=self.creator_user)
        self.assertEqual(self.apply(channel=self.make_channel("blocked-channel")).status_code, 400)

    @patch("matching.views.MAX_APPLICATIONS_PER_DAY", 0)
    def test_apply_daily_cap(self):
        self.assertEqual(self.apply().status_code, 400)

    def test_reapply_after_decline(self):
        self.assertEqual(self.apply().status_code, 201)
        offer = MatchOffer.objects.get()
        self.assertEqual(
            self.offer_action(self.brand, offer.pk, {"action": "decline"}).status_code, 200
        )
        response = self.apply(idea="다시 쓴 아이디어")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["offer"]["idea"], "다시 쓴 아이디어")
        self.assertEqual(MatchOffer.objects.count(), 1)

    @patch("matching.views.MAX_APPLICATIONS_PER_DAY", 2)
    def test_reapplications_count_toward_daily_limit(self):
        for _ in range(2):
            self.assertEqual(self.apply().status_code, 201)
            offer = MatchOffer.objects.get()
            self.assertEqual(
                self.offer_action(self.creator, offer.pk, {"action": "withdraw"}).status_code,
                200,
            )
        self.assertEqual(self.apply().status_code, 400)
        self.assertEqual(MatchOffer.objects.count(), 1)

    def test_expired_application_can_reapply_before_housekeeping(self):
        self.assertEqual(self.apply().status_code, 201)
        offer = MatchOffer.objects.get()
        offer.expires_at = timezone.now() - timedelta(seconds=1)
        offer.business_contact_consent = offer.creator_contact_consent = True
        offer.save()
        self.assertEqual(self.apply().status_code, 201)
        offer.refresh_from_db()
        self.assertGreater(offer.expires_at, timezone.now())
        self.assertFalse(offer.business_contact_consent)
        self.assertFalse(offer.creator_contact_consent)

    def test_expired_counter_can_reapply(self):
        self.assertEqual(self.apply().status_code, 201)
        offer = MatchOffer.objects.get()
        offer.status = "COUNTER"
        offer.expires_at = timezone.now() - timedelta(seconds=1)
        offer.save()
        response = self.apply()
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["offer"]["status"], "APPLIED")
        self.assertEqual(MatchOffer.objects.count(), 1)

    def test_direct_counter_does_not_hide_shortlisted_candidate(self):
        self.assertEqual(self.apply().status_code, 201)
        offer = MatchOffer.objects.get()
        self.offer_action(self.brand, offer.pk, {"action": "shortlist"})
        response = self.offer_action(
            self.creator, offer.pk, {"action": "counter", **DIRECT_PITCH}
        )
        self.assertEqual(response.status_code, 400)
        offer.refresh_from_db()
        self.assertEqual(offer.status, "INTERESTED")
        self.assertEqual(len(self.brand.get("/api/business/offers/").json()["offers"]), 1)

    def test_operator_cannot_send_a_direct_offer(self):
        offer = MatchOffer.objects.create(
            campaign=self.campaign, channel=self.channel, proposed_fee_min=1000000, proposed_fee_max=1000000,
            expires_at=timezone.now() + timedelta(days=3),
        )
        from django.core.exceptions import ValidationError

        with self.assertRaises(ValidationError):
            publish_offer(offer.pk, self.brand_user)
        offer.refresh_from_db()
        self.assertEqual(offer.status, "DRAFT")

    def test_shortlist_opens_room_and_withdraw_update(self):
        self.assertEqual(self.apply().status_code, 201)
        offer = MatchOffer.objects.get()
        self.assertEqual(
            self.offer_action(self.brand, offer.pk, {"action": "shortlist"}).status_code, 200
        )
        offer.refresh_from_db()
        self.campaign.refresh_from_db()
        self.assertEqual(offer.status, "INTERESTED")
        self.assertEqual(self.campaign.status, "PROPOSED")
        message = self.post(
            self.creator,
            f"/api/matching/offers/{offer.pk}/room/messages/",
            {"text": "협의 메시지", "client_key": "shortlist-room"},
        )
        self.assertEqual(message.status_code, 201)
        second = self.make_channel("second-channel")
        self.assertEqual(self.apply(channel=second).status_code, 201)
        second_offer = MatchOffer.objects.get(channel=second)
        self.assertEqual(
            self.offer_action(
                self.creator, second_offer.pk, {"action": "update_application", **DIRECT_PITCH, "idea": "수정한 아이디어"}
            ).status_code,
            200,
        )
        second_offer.refresh_from_db()
        self.assertEqual(second_offer.idea, "수정한 아이디어")
        self.assertEqual(
            self.offer_action(self.creator, second_offer.pk, {"action": "withdraw"}).status_code, 200
        )
        second_offer.refresh_from_db()
        self.assertEqual(second_offer.status, "WITHDRAWN")
        self.assertEqual(
            self.offer_action(self.creator, offer.pk, {"action": "withdraw"}).status_code, 400
        )

    def test_shortlist_and_update_require_participation(self):
        self.assertEqual(self.apply().status_code, 201)
        offer = MatchOffer.objects.get()
        CollaborationPrice.objects.filter(profile__channel=self.channel).delete()
        self.assertEqual(
            self.offer_action(self.brand, offer.pk, {"action": "shortlist"}).status_code, 400
        )
        # 거절은 언제나 가능하다.
        self.assertEqual(
            self.offer_action(self.brand, offer.pk, {"action": "decline"}).status_code, 200
        )
        second = self.make_channel("paused-channel")
        self.assertEqual(self.apply(channel=second).status_code, 201)
        second_offer = MatchOffer.objects.get(channel=second)
        CollaborationPrice.objects.filter(profile__channel=second).delete()
        self.assertEqual(
            self.offer_action(
                self.creator,
                second_offer.pk,
                {"action": "update_application", **DIRECT_PITCH, "idea": "중단 중 수정"},
            ).status_code,
            400,
        )
        # 공유가 끊긴 지원은 조건 복귀 후 수정으로 다시 공유된다.
        MatchOffer.objects.filter(pk=second_offer.pk).update(share_consented_at=None)
        CollaborationPrice.objects.create(
            profile=second.collaboration, ppl_type="PLANNED", amount=500000
        )
        self.assertEqual(
            self.offer_action(
                self.creator,
                second_offer.pk,
                {"action": "update_application", **DIRECT_PITCH, "idea": "복귀 후 수정"},
            ).status_code,
            200,
        )
        second_offer.refresh_from_db()
        self.assertIsNotNone(second_offer.share_consented_at)
        inbox = self.brand.get("/api/business/offers/").json()["offers"]
        self.assertIn(str(second_offer.pk), [entry["id"] for entry in inbox])

    def test_close_and_confirm_unpublish(self):
        self.assertEqual(self.apply().status_code, 201)
        offer = MatchOffer.objects.get()
        self.assertEqual(
            self.offer_action(self.brand, offer.pk, {"action": "shortlist"}).status_code, 200
        )
        self.assertEqual(
            self.offer_action(self.brand, offer.pk, {"action": "select"}).status_code, 200
        )
        offer.refresh_from_db()
        offer.final_terms = "직접 조건"
        offer.terms_version = 1
        offer.save()
        self.assertEqual(
            self.offer_action(self.brand, offer.pk, {"action": "approve_terms", "terms_version": 1}).status_code,
            200,
        )
        self.assertEqual(
            self.offer_action(
                self.creator, offer.pk, {"action": "approve_terms", "terms_version": 1}
            ).status_code,
            200,
        )
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.status, "AGREED")
        self.assertIsNone(self.campaign.published_at)
        feed = self.creator.get("/api/matching/discover/").json()["items"]
        self.assertNotIn("campaign", [entry["kind"] for entry in feed])
        closing = Campaign.objects.create(
            business=self.business,
            status="RECEIVED",
            mode="DIRECT",
            published_at=timezone.now(),
            **DIRECT_CAMPAIGN,
        )
        self.assertEqual(
            self.post(self.brand, f"/api/business/campaigns/{closing.pk}/close/", {}).status_code,
            200,
        )
        closing.refresh_from_db()
        self.assertIsNone(closing.published_at)

    def test_applied_expiry(self):
        from matching.services import housekeeping

        self.assertEqual(self.apply().status_code, 201)
        offer = MatchOffer.objects.get()
        offer.expires_at = timezone.now() - timedelta(minutes=1)
        offer.save()
        housekeeping()
        offer.refresh_from_db()
        self.assertEqual(offer.status, "EXPIRED")

    def test_direct_next_actions(self):
        feed = self.creator.get("/api/matching/discover/").json()["items"]
        item = next(entry["campaign"] for entry in feed if entry["kind"] == "campaign")
        self.assertEqual(item["next_action"]["label"], "지원 도착 대기")
        self.assertEqual(item["next_action"]["actor"], "none")
        self.assertEqual(self.apply().status_code, 201)
        campaign = self.brand.get("/api/business/campaigns/").json()["campaigns"][0]
        self.assertEqual(campaign["next_action"]["label"], "지원 검토")
        self.assertEqual(campaign["next_action"]["key"], "shortlist")
        offer = self.brand.get("/api/business/offers/").json()["offers"][0]
        self.assertEqual(offer["next_action"]["label"], "지원 검토")
        self.campaign.published_at = None
        self.campaign.save()
        campaign = self.brand.get("/api/business/campaigns/").json()["campaigns"][0]
        self.assertEqual(campaign["next_action"]["label"], "지원 검토")
        applied = MatchOffer.objects.get()
        self.assertEqual(
            self.offer_action(self.creator, applied.pk, {"action": "withdraw"}).status_code, 200
        )
        campaign = self.brand.get("/api/business/campaigns/").json()["campaigns"][0]
        self.assertEqual(campaign["next_action"]["label"], "캠페인 공개")


@override_settings(MATCHING_EMAIL_ENABLED=False)
class DirectNegotiationTests(TestCase):
    def setUp(self):
        self.brand_user = get_user_model().objects.create_user(username="deal-business-test")
        self.creator_user = get_user_model().objects.create_user(username="deal-creator-test")
        self.business = BusinessAccount.objects.create(
            user=self.brand_user,
            name="협의광고주",
            website="https://deal.example.com",
            representative="협의 담당자",
            login_email="manager@deal.example.com",
            status="REVIEW_APPROVED",
            consented_at=timezone.now(),
        )
        CreatorProfile.objects.create(user=self.creator_user, consented_at=timezone.now())
        self.channel = Channel.objects.create(
            user=self.creator_user,
            youtube_id="synthetic-deal-channel",
            metadata={"title": "협의 채널"},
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
            title="협의 캠페인",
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

    def offer_action(self, client, offer_id, payload):
        prefix = "business" if client == self.brand else "matching"
        return self.post(client, f"/api/{prefix}/offers/{offer_id}/action/", payload)

    def prepare_selected(self):
        apply = self.post(
            self.creator,
            f"/api/matching/campaigns/{self.campaign.pk}/apply/",
            {"channel_id": str(self.channel.pk), **DIRECT_PITCH},
        )
        self.assertEqual(apply.status_code, 201)
        offer = MatchOffer.objects.get()
        self.assertEqual(
            self.offer_action(self.brand, offer.pk, {"action": "shortlist"}).status_code, 200
        )
        self.assertEqual(
            self.offer_action(self.brand, offer.pk, {"action": "select"}).status_code, 200
        )
        offer.refresh_from_db()
        self.assertEqual(offer.status, "SELECTED")
        return offer

    def propose_schedule(self, client, offer_id, payload):
        prefix = "business" if client == self.brand else "matching"
        return self.post(client, f"/api/{prefix}/offers/{offer_id}/schedule/propose/", payload)

    def test_propose_terms_both_sides_and_confirm(self):
        offer = self.prepare_selected()
        response = self.offer_action(
            self.brand, offer.pk, {"action": "propose_terms", "final_terms": "광고주 제안 조건"}
        )
        self.assertEqual(response.status_code, 200)
        offer.refresh_from_db()
        self.assertEqual((offer.final_terms, offer.terms_version), ("광고주 제안 조건", 1))
        self.assertTrue(offer.messages.filter(payload__card="terms").exists())
        self.assertEqual(
            self.offer_action(
                self.brand, offer.pk, {"action": "approve_terms", "terms_version": 1}
            ).status_code,
            200,
        )
        response = self.offer_action(
            self.creator, offer.pk, {"action": "propose_terms", "final_terms": "수정 제안 조건"}
        )
        self.assertEqual(response.status_code, 200)
        offer.refresh_from_db()
        self.assertEqual(offer.terms_version, 2)
        self.assertEqual((offer.business_approved_version, offer.creator_approved_version), (0, 0))
        self.assertEqual(
            self.offer_action(
                self.brand, offer.pk, {"action": "approve_terms", "terms_version": 2}
            ).status_code,
            200,
        )
        self.assertEqual(
            self.offer_action(
                self.creator, offer.pk, {"action": "approve_terms", "terms_version": 2}
            ).status_code,
            200,
        )
        offer.refresh_from_db()
        self.campaign.refresh_from_db()
        self.assertEqual(offer.status, "CONFIRMED")
        self.assertEqual(self.campaign.status, "AGREED")

    def test_propose_terms_guards(self):
        offer = self.prepare_selected()
        self.assertEqual(
            self.offer_action(self.brand, offer.pk, {"action": "propose_terms", "final_terms": ""}).status_code,
            400,
        )
        self.assertEqual(
            self.offer_action(
                self.brand, offer.pk, {"action": "propose_terms", "final_terms": "가" * 5001}
            ).status_code,
            400,
        )
        self.campaign.mode = "OPERATOR"
        self.campaign.save()
        self.assertEqual(
            self.offer_action(
                self.brand, offer.pk, {"action": "propose_terms", "final_terms": "운영 모드 제안"}
            ).status_code,
            400,
        )
        self.campaign.mode = "DIRECT"
        self.campaign.save()
        second = Channel.objects.create(
            user=self.creator_user,
            youtube_id="synthetic-deal-second",
            metadata={"title": "두 번째 채널"},
            next_sync_at=timezone.now() + timedelta(days=100),
        )
        profile = CollaborationProfile.objects.create(
            channel=second,
            available=True,
            consented_at=timezone.now(),
        )
        CollaborationPrice.objects.create(
            profile=profile, ppl_type="PLANNED", amount=500000
        )
        self.assertEqual(
            self.post(
                self.creator,
                f"/api/matching/campaigns/{self.campaign.pk}/apply/",
                {"channel_id": str(second.pk), **DIRECT_PITCH},
            ).status_code,
            201,
        )
        applied = MatchOffer.objects.get(channel=second)
        self.assertEqual(
            self.offer_action(
                self.creator, applied.pk, {"action": "propose_terms", "final_terms": "시기상조"}
            ).status_code,
            400,
        )

    def test_negotiation_actions_require_participation(self):
        offer = self.prepare_selected()
        self.assertEqual(
            self.offer_action(
                self.brand, offer.pk, {"action": "propose_terms", "final_terms": "협의 조건"}
            ).status_code,
            200,
        )
        CollaborationPrice.objects.filter(profile__channel=self.channel).delete()
        self.assertEqual(
            self.offer_action(
                self.brand, offer.pk, {"action": "propose_terms", "final_terms": "광고주 재제안"}
            ).status_code,
            400,
        )
        self.assertEqual(
            self.offer_action(
                self.creator, offer.pk, {"action": "propose_terms", "final_terms": "인플루언서 재제안"}
            ).status_code,
            400,
        )
        approve = {"action": "approve_terms", "terms_version": 1}
        self.assertEqual(self.offer_action(self.brand, offer.pk, approve).status_code, 400)
        self.assertEqual(self.offer_action(self.creator, offer.pk, approve).status_code, 400)
        self.assertEqual(
            self.offer_action(
                self.brand, offer.pk, {"action": "contact", "consent": True}
            ).status_code,
            400,
        )
        self.assertEqual(
            self.offer_action(
                self.creator, offer.pk, {"action": "contact", "consent": True}
            ).status_code,
            400,
        )
        # 연락처 철회는 언제나 가능하다.
        self.assertEqual(
            self.offer_action(
                self.brand, offer.pk, {"action": "contact", "consent": False}
            ).status_code,
            200,
        )

    def test_propose_schedule_flow(self):
        offer = self.prepare_selected()
        first = (timezone.now() + timedelta(days=3)).isoformat()
        second = (timezone.now() + timedelta(days=10)).isoformat()
        response = self.propose_schedule(
            self.brand, offer.pk, {"brief_due_at": first, "plan_due_at": second}
        )
        self.assertEqual(response.status_code, 201)
        pending = response.json()["schedule"][1]
        self.assertEqual(pending["version"], 1)
        self.assertFalse(pending["confirmed"])
        self.assertEqual(
            self.post(
                self.creator,
                f"/api/matching/offers/{offer.pk}/schedule/ack/",
                {"version": 1},
            ).status_code,
            200,
        )
        response = self.post(
            self.brand, f"/api/business/offers/{offer.pk}/schedule/ack/", {"version": 1}
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["schedule"][0]["confirmed"])
        self.assertEqual(
            self.propose_schedule(
                self.creator, offer.pk, {"brief_due_at": first, "plan_due_at": second}
            ).status_code,
            400,
        )
        response = self.propose_schedule(
            self.creator,
            offer.pk,
            {"brief_due_at": first, "plan_due_at": second, "note": "일정 조정"},
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["schedule"][1]["version"], 2)
        self.assertEqual(
            self.propose_schedule(
                self.brand,
                offer.pk,
                {"brief_due_at": second, "plan_due_at": first, "note": "역전"},
            ).status_code,
            400,
        )
        self.assertEqual(
            self.propose_schedule(self.brand, offer.pk, {"note": "기한 없음"}).status_code, 400
        )
        self.assertEqual(
            self.propose_schedule(
                self.brand, offer.pk, {"brief_due_at": "not-a-date", "note": "형식 오류"}
            ).status_code,
            400,
        )

    def test_direct_share_withdrawal_releases_selected_candidate(self):
        offer = self.prepare_selected()
        response = self.offer_action(self.creator, offer.pk, {"action": "revoke_share"})
        self.assertEqual(response.status_code, 200)
        offer.refresh_from_db()
        self.campaign.refresh_from_db()
        self.assertEqual(offer.status, "WITHDRAWN")
        self.assertEqual(self.campaign.status, "PROPOSED")
        self.assertIsNone(offer.share_consented_at)
        self.assertEqual(self.brand.get("/api/business/offers/").json()["offers"], [])

    def test_reapplication_does_not_reuse_old_terms_or_schedule_approvals(self):
        offer = self.prepare_selected()
        self.offer_action(self.brand, offer.pk, {"action": "propose_terms", "final_terms": "이전 협의 조건"})
        self.propose_schedule(self.creator, offer.pk, {
            "brief_due_at": (timezone.now() + timedelta(days=1)).isoformat(),
        })
        self.offer_action(self.creator, offer.pk, {"action": "revoke_share"})
        response = self.post(self.creator, f"/api/matching/campaigns/{self.campaign.pk}/apply/", {
            "channel_id": str(self.channel.pk), **DIRECT_PITCH,
        })
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["offer"]["final_terms"], "")
        self.assertIsNone(response.json()["offer"]["schedule_pending"])
        self.assertIsNone(response.json()["offer"]["schedule_effective"])
        self.offer_action(self.brand, offer.pk, {"action": "shortlist"})
        self.offer_action(self.brand, offer.pk, {"action": "select"})
        self.assertEqual(self.post(self.brand, f"/api/business/offers/{offer.pk}/schedule/ack/", {"version": 1}).status_code, 400)
        response = self.propose_schedule(self.creator, offer.pk, {
            "brief_due_at": (timezone.now() + timedelta(days=2)).isoformat(),
        })
        self.assertEqual(response.status_code, 201)
        self.assertEqual(offer.schedule_plans.count(), 2)

    def test_closed_campaign_schedule_is_read_only(self):
        offer = self.prepare_selected()
        response = self.propose_schedule(self.creator, offer.pk, {
            "brief_due_at": (timezone.now() + timedelta(days=1)).isoformat(),
        })
        self.assertEqual(response.status_code, 201)
        for status in ["CLOSED", "COMPLETED"]:
            self.campaign.status = status
            self.campaign.save()
            for client, prefix in [(self.creator, "matching"), (self.brand, "business")]:
                with self.subTest(status=status, side=prefix):
                    self.assertEqual(self.propose_schedule(client, offer.pk, {
                        "brief_due_at": (timezone.now() + timedelta(days=2)).isoformat(),
                        "note": "종료 후 변경 시도",
                    }).status_code, 400)
                    response = self.post(client, f"/api/{prefix}/offers/{offer.pk}/schedule/ack/", {"version": 1})
                    self.assertEqual(response.status_code, 400)
        self.assertEqual(offer.schedule_plans.count(), 1)

    def test_propose_schedule_guards(self):
        offer = self.prepare_selected()
        self.campaign.mode = "OPERATOR"
        self.campaign.save()
        first = (timezone.now() + timedelta(days=3)).isoformat()
        self.assertEqual(
            self.propose_schedule(self.brand, offer.pk, {"brief_due_at": first}).status_code, 400
        )
        self.campaign.mode = "DIRECT"
        self.campaign.save()
        offer.status = "INTERESTED"
        offer.save()
        self.assertEqual(
            self.propose_schedule(self.brand, offer.pk, {"brief_due_at": first}).status_code, 400
        )

    def test_schedule_admin_form_shared_validation(self):
        from .admin import SchedulePlanAdminForm
        from .models import SchedulePlan

        offer = self.prepare_selected()
        # 운영 화면의 일정안 제안은 운영 중재 모드에서만 가능하다.
        self.campaign.mode = "OPERATOR"
        self.campaign.save()
        form_class = modelform_factory(
            SchedulePlan,
            form=SchedulePlanAdminForm,
            fields=[
                "offer", "brief_due_at", "plan_due_at", "plan_review_due_at",
                "draft_due_at", "draft_review_due_at", "publication_due_at",
                "settlement_due_at", "note",
            ],
        )
        base = {
            "offer": str(offer.pk),
            "brief_due_at": "2026-12-01 10:00:00",
            "plan_due_at": "",
            "plan_review_due_at": "",
            "draft_due_at": "",
            "draft_review_due_at": "",
            "publication_due_at": "",
            "settlement_due_at": "",
            "note": "",
        }
        self.assertTrue(form_class(base).is_valid(), form_class(base).errors)
        reversed_dates = {**base, "plan_due_at": "2026-11-01 10:00:00"}
        self.assertFalse(form_class(reversed_dates).is_valid())
        SchedulePlan.objects.create(
            offer=offer, version=1, brief_due_at=timezone.now() + timedelta(days=1)
        )
        self.assertFalse(form_class(base).is_valid())
        self.assertTrue(form_class({**base, "note": "일정 조정"}).is_valid())

    def test_selected_next_action_direct(self):
        self.prepare_selected()
        offer = self.brand.get("/api/business/offers/").json()["offers"][0]
        self.assertEqual(offer["next_action"]["label"], "최종 조건 제안")
        self.assertEqual(offer["next_action"]["key"], "propose_terms")


@override_settings(MATCHING_EMAIL_ENABLED=False)
class DirectSeparationTests(TestCase):
    def setUp(self):
        self.brand_user = get_user_model().objects.create_user(username="split-business-test")
        self.creator_user = get_user_model().objects.create_user(username="split-creator-test")
        self.business = BusinessAccount.objects.create(
            user=self.brand_user,
            name="분리광고주",
            website="https://split.example.com",
            representative="분리 담당자",
            login_email="manager@split.example.com",
            status="REVIEW_APPROVED",
            consented_at=timezone.now(),
        )
        CreatorProfile.objects.create(user=self.creator_user, consented_at=timezone.now())
        self.channel = Channel.objects.create(
            user=self.creator_user,
            youtube_id="synthetic-split-channel",
            metadata={"title": "분리 채널"},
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
            title="분리 캠페인",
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

    def offer_action(self, client, offer_id, payload):
        prefix = "business" if client == self.brand else "matching"
        return self.post(client, f"/api/{prefix}/offers/{offer_id}/action/", payload)

    def test_direct_consultation_write_blocked_read_open(self):
        path = f"/api/business/campaigns/{self.campaign.pk}/consultation/"
        self.assertEqual(self.brand.get(path).status_code, 200)
        response = self.post(self.brand, path + "messages/", {"text": "직접 모드 상담"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("직접 거래", response.json()["detail"])
        operator = Campaign.objects.create(
            business=self.business, status="RECEIVED", mode="OPERATOR", **DIRECT_CAMPAIGN
        )
        response = self.post(
            self.brand,
            f"/api/business/campaigns/{operator.pk}/consultation/messages/",
            {"text": "운영 모드 상담"},
        )
        self.assertEqual(response.status_code, 201)

    def test_consultation_before_pagination(self):
        campaign = Campaign.objects.create(
            business=self.business, status="RECEIVED", mode="OPERATOR", **DIRECT_CAMPAIGN
        )
        CampaignMessage.objects.bulk_create(
            CampaignMessage(campaign=campaign, author=self.brand_user, side="business", text=f"c{i}")
            for i in range(60)
        )
        path = f"/api/business/campaigns/{campaign.pk}/consultation/"
        first = self.brand.get(path).json()
        self.assertEqual(len(first["messages"]), 50)
        self.assertTrue(first["has_more"])
        second = self.brand.get(path + f"?before={first['messages'][0]['id']}").json()
        self.assertEqual(len(second["messages"]), 10)
        self.assertFalse(second["has_more"])
        self.assertEqual(self.brand.get(path + "?before=nope").status_code, 400)
        self.assertEqual(self.brand.get(path + "?after=nope").status_code, 400)

    def test_consultation_after_catchup(self):
        campaign = Campaign.objects.create(
            business=self.business, status="RECEIVED", mode="OPERATOR", **DIRECT_CAMPAIGN
        )
        CampaignMessage.objects.bulk_create(
            CampaignMessage(campaign=campaign, author=self.brand_user, side="business", text=f"c{i}")
            for i in range(5)
        )
        path = f"/api/business/campaigns/{campaign.pk}/consultation/"
        first = self.brand.get(path).json()
        self.assertEqual(len(first["messages"]), 5)
        self.assertFalse(first["has_more"])
        middle_id = first["messages"][2]["id"]
        catchup = self.brand.get(path + f"?after={middle_id}").json()
        self.assertEqual([item["id"] for item in catchup["messages"]], [middle_id + 1, middle_id + 2])
        self.assertFalse(catchup["has_more"])
        empty = self.brand.get(path + f"?after={first['messages'][-1]['id']}").json()
        self.assertEqual(empty["messages"], [])
        self.assertFalse(empty["has_more"])

    def test_admin_blocks_direct_operator_actions(self):
        offer_form = modelform_factory(
            MatchOffer,
            form=OfferAdminForm,
            fields=["campaign", "channel", "proposed_fee_min", "proposed_fee_max", "expires_at", "operator_note", "final_terms"],
        )
        payload = {
            "campaign": self.campaign.pk,
            "channel": self.channel.pk,
            "proposed_fee_min": 1000000, "proposed_fee_max": 1000000,
            "expires_at": (timezone.now() + timedelta(days=1)).isoformat(),
        }
        direct_new = offer_form(payload)
        self.assertFalse(direct_new.is_valid())
        self.assertIn("직접 거래", " ".join(direct_new.non_field_errors()))
        self.campaign.mode = "OPERATOR"
        self.campaign.save()
        self.assertTrue(offer_form(payload).is_valid(), offer_form(payload).errors)
        self.campaign.mode = "DIRECT"
        self.campaign.save()
        selected = MatchOffer.objects.create(
            campaign=self.campaign,
            channel=self.channel,
            status="SELECTED",
            source="CREATOR_APPLIED",
            proposed_fee_min=0, proposed_fee_max=0,
            creator_fee=1000000, ppl_type="PLANNED",
            share_consented_at=timezone.now(),
            expires_at=timezone.now() + timedelta(days=3),
        )
        terms_form = modelform_factory(MatchOffer, form=OfferAdminForm, fields=["final_terms"])
        changed = terms_form({"final_terms": "운영 수정 조건"}, instance=selected)
        self.assertFalse(changed.is_valid())
        self.assertIn("직접 거래", " ".join(changed.non_field_errors()))
        plan_form = modelform_factory(
            SchedulePlan,
            form=SchedulePlanAdminForm,
            fields=["offer", "brief_due_at", "note"],
        )
        plan = plan_form(
            {"offer": str(selected.pk), "brief_due_at": "2026-12-01 10:00:00", "note": ""}
        )
        self.assertFalse(plan.is_valid())
        self.assertIn("직접 거래", " ".join(plan.non_field_errors()))
        campaign_form = modelform_factory(Campaign, form=CampaignAdminForm, fields="__all__")
        base = {
            "business": self.business.pk,
            "title": "분리 캠페인",
            "brand": "분리 브랜드",
            "objective": "브랜드·제품 인지도",
            "audience": "상관 없음",
            "budget_min": 1000000,
            "budget_max": 2000000,
            "schedule": "협의",
            "deliverables": "영상 1건",
            "rights": "2차 활용: 없음 · 경쟁사 제한: 없음",
            "revisions": 1,
            "status": "RECEIVED",
            "mode": "DIRECT",
            "public_note": "",
            "reply_text": "직접 모드 답장",
        }
        reply = campaign_form(base, instance=self.campaign)
        self.assertFalse(reply.is_valid())
        self.assertIn("상담 답장", " ".join(reply.non_field_errors()))

    def test_direct_flow_has_no_operator_copy(self):
        from .models import Notification

        apply = self.post(
            self.creator,
            f"/api/matching/campaigns/{self.campaign.pk}/apply/",
            {"channel_id": str(self.channel.pk), **DIRECT_PITCH},
        )
        self.assertEqual(apply.status_code, 201)
        offer = MatchOffer.objects.get()
        self.assertEqual(
            self.offer_action(self.brand, offer.pk, {"action": "shortlist"}).status_code, 200
        )
        self.assertEqual(
            self.offer_action(self.brand, offer.pk, {"action": "select"}).status_code, 200
        )
        select_note = Notification.objects.filter(user=self.creator_user).order_by("-created_at").first()
        self.assertIn("직접 협의", select_note.text)
        self.assertEqual(
            self.offer_action(
                self.brand, offer.pk, {"action": "propose_terms", "final_terms": "직접 조건"}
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
        self.campaign.refresh_from_db()
        self.assertNotIn("포투런", self.campaign.public_note)
        self.assertIsNone(self.campaign.next_update_at)
        second = Channel.objects.create(
            user=self.creator_user,
            youtube_id="synthetic-split-second",
            metadata={"title": "두 번째 채널"},
            next_sync_at=timezone.now() + timedelta(days=100),
        )
        expired = MatchOffer.objects.create(
            campaign=self.campaign,
            channel=second,
            status="APPLIED",
            source="CREATOR_APPLIED",
            creator_fee=1000000, ppl_type="PLANNED",
            share_consented_at=timezone.now(),
            expires_at=timezone.now() - timedelta(minutes=1),
        )
        self.campaign.status = "RECEIVED"
        self.campaign.save()
        response = self.offer_action(self.brand, expired.pk, {"action": "shortlist"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"], "지원 검토 기한이 지났습니다.")


@override_settings(MATCHING_EMAIL_ENABLED=False)
class DirectTrustTests(TestCase):
    def setUp(self):
        self.brand_user = get_user_model().objects.create_user(username="trust-business-test")
        self.creator_user = get_user_model().objects.create_user(username="trust-creator-test")
        self.business = BusinessAccount.objects.create(
            user=self.brand_user,
            name="신뢰광고주",
            website="https://trust.example.com",
            representative="신뢰 담당자",
            login_email="manager@trust.example.com",
            status="REVIEW_APPROVED",
            consented_at=timezone.now(),
        )
        CreatorProfile.objects.create(user=self.creator_user, consented_at=timezone.now())
        self.channel = Channel.objects.create(
            user=self.creator_user,
            youtube_id="synthetic-trust-channel",
            metadata={"title": "신뢰 채널"},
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
            title="신뢰 캠페인",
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

    def test_reputation_counts(self):
        Campaign.objects.create(
            business=self.business, status="COMPLETED", mode="DIRECT", **DIRECT_CAMPAIGN
        )
        feed = self.creator.get("/api/matching/discover/").json()["items"]
        item = next(entry["campaign"] for entry in feed if entry["kind"] == "campaign")
        self.assertEqual(
            item["company_reputation"], {"completed_campaigns": 1, "active_campaigns": 1}
        )
        apply = self.post(
            self.creator,
            f"/api/matching/campaigns/{self.campaign.pk}/apply/",
            {"channel_id": str(self.channel.pk), **DIRECT_PITCH},
        )
        self.assertEqual(apply.status_code, 201)
        ongoing_campaign = Campaign.objects.create(
            business=self.business, status="AGREED", mode="DIRECT", **DIRECT_CAMPAIGN
        )
        MatchOffer.objects.create(
            campaign=ongoing_campaign,
            channel=self.channel,
            status="CONFIRMED",
            progress="NONE",
            proposed_fee_min=1000000, proposed_fee_max=1000000,
            share_consented_at=timezone.now(),
            expires_at=timezone.now() + timedelta(days=3),
        )
        done_campaign = Campaign.objects.create(
            business=self.business, status="COMPLETED", mode="DIRECT", **DIRECT_CAMPAIGN
        )
        MatchOffer.objects.create(
            campaign=done_campaign,
            channel=self.channel,
            status="CONFIRMED",
            progress="SETTLED",
            proposed_fee_min=1000000, proposed_fee_max=1000000,
            share_consented_at=timezone.now(),
            expires_at=timezone.now() + timedelta(days=3),
        )
        inbox = self.brand.get("/api/business/offers/").json()["offers"]
        applied = next(offer for offer in inbox if offer["status"] == "APPLIED")
        self.assertEqual(applied["channel_title"], "신뢰 채널")
        self.assertEqual(
            applied["creator_reputation"], {"completed_collabs": 1, "active_collabs": 1}
        )
        creator_view = self.creator.get("/api/matching/offers/").json()["offers"]
        self.assertIsNone(next(o for o in creator_view if o["status"] == "APPLIED")["creator_reputation"])

    def test_concurrent_create_conflicts_return_400(self):
        other_channel = Channel.objects.create(
            user=self.creator_user,
            youtube_id="synthetic-trust-race",
            metadata={"title": "경합 채널"},
            next_sync_at=timezone.now() + timedelta(days=100),
        )
        offer = MatchOffer.objects.create(
            campaign=self.campaign,
            channel=other_channel,
            status="SELECTED",
            share_consented_at=timezone.now(),
            expires_at=timezone.now() + timedelta(days=3),
        )
        with patch("django.db.models.query.QuerySet.create", side_effect=IntegrityError("dup")):
            response = self.post(
                self.creator,
                f"/api/matching/campaigns/{self.campaign.pk}/apply/",
                {"channel_id": str(self.channel.pk), **DIRECT_PITCH},
            )
            self.assertEqual(response.status_code, 400)
            self.assertIn("이미 지원", response.json()["detail"])
            response = self.post(
                self.brand,
                f"/api/business/offers/{offer.pk}/schedule/propose/",
                {"brief_due_at": (timezone.now() + timedelta(days=1)).isoformat()},
            )
            self.assertEqual(response.status_code, 400)
            self.assertIn("다시 제안", response.json()["detail"])

    def test_off_platform_contact_is_blocked_in_messages(self):
        from .rooms import contains_off_platform_contact

        self.assertTrue(contains_off_platform_contact("010-1234-5678로 연락주세요"))
        self.assertTrue(contains_off_platform_contact("01012345678 문자주세요"))
        for contact in ["010 1234 5678", "010.1234.5678", "+82 10 1234 5678", "０１０１２３４５６７８", "카톡ID test", "카톡아이디 test", "https://open.kakao.com/o/test", "https://t.me/test", "https://line.me/R/test"]:
            with self.subTest(contact=contact):
                self.assertTrue(contains_off_platform_contact(contact))
        self.assertFalse(contains_off_platform_contact("주문번호 1010123456789"))
        self.assertTrue(contains_off_platform_contact("카톡 아이디 abc123으로 보내주세요"))
        self.assertTrue(contains_off_platform_contact("Reach me on Telegram"))
        self.assertFalse(contains_off_platform_contact("010으로 시작하는 번호가 있나요"))
        self.assertFalse(contains_off_platform_contact("다음 주 수요일에 공개할게요"))
        apply = self.post(
            self.creator,
            f"/api/matching/campaigns/{self.campaign.pk}/apply/",
            {"channel_id": str(self.channel.pk), **DIRECT_PITCH},
        )
        self.assertEqual(apply.status_code, 201)
        offer = MatchOffer.objects.get()
        shortlist = self.post(
            self.brand, f"/api/business/offers/{offer.pk}/action/", {"action": "shortlist"}
        )
        self.assertEqual(shortlist.status_code, 200)
        blocked = self.post(
            self.creator,
            f"/api/matching/offers/{offer.pk}/room/messages/",
            {"text": "010-1234-5678로 연락주세요", "client_key": "spam-1"},
        )
        self.assertEqual(blocked.status_code, 400)
        self.assertIn("연락처 공유 승인", blocked.json()["detail"])
        allowed = self.post(
            self.creator,
            f"/api/matching/offers/{offer.pk}/room/messages/",
            {"text": "기획안을 이번 주에 보내드릴게요", "client_key": "spam-2"},
        )
        self.assertEqual(allowed.status_code, 201)


class DirectModeMigrationTests(TransactionTestCase):
    def test_existing_campaigns_backfill_to_operator_mode(self):
        from django.db.migrations.executor import MigrationExecutor

        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes()
        try:
            executor.migrate([("matching", "0008_campaignmessage_campaignreadcursor_scheduleplan")])
            old = executor.loader.project_state(
                [("matching", "0008_campaignmessage_campaignreadcursor_scheduleplan")]
            ).apps
            user = old.get_model("auth", "User").objects.create(username="mode_upgrade")
            business = old.get_model("matching", "BusinessAccount").objects.create(user=user)
            campaign = old.get_model("matching", "Campaign").objects.create(
                business=business,
                status="SOURCING",
                brand="기존 브랜드",
                category="생활·리빙",
                objective="브랜드·제품 인지도",
                audience="상관 없음",
                budget_min=1000000,
                budget_max=2000000,
                format="롱폼 영상 PPL",
                schedule="협의",
                deliverables="영상 1건",
                rights="2차 활용: 없음 · 경쟁사 제한: 없음",
            )
            executor = MigrationExecutor(connection)
            executor.migrate(latest)
            new = executor.loader.project_state(latest).apps
            saved = new.get_model("matching", "Campaign").objects.get(pk=campaign.pk)
            self.assertEqual(saved.mode, "OPERATOR")
            self.assertIsNone(saved.published_at)
        finally:
            MigrationExecutor(connection).migrate(latest)
