"""직접 거래 모드·신고·차단·횟수 제한의 경계를 검증한다."""

import json
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.db import connection
from django.forms import modelform_factory
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from creators.models import Channel, CreatorProfile

from .admin import CampaignAdminForm, ReportAdmin
from .models import (
    Block,
    BusinessAccount,
    Campaign,
    CollaborationProfile,
    MatchOffer,
    OperationLog,
    Report,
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
            name="검증기업",
            website="https://brand.example.com",
            representative="검증 담당자",
            login_email="manager@brand.example.com",
            status="EMAIL_CONFIRMED",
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
        CollaborationProfile.objects.create(
            channel=self.channel,
            available=True,
            formats="롱폼 영상 PPL",
            availability="제안별 협의",
            consented_at=timezone.now(),
        )
        self.campaign = Campaign.objects.create(
            business=self.business,
            status="SOURCING",
            title="검증용 캠페인",
            brand="검증용 브랜드",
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
        self.offer = MatchOffer.objects.create(
            campaign=self.campaign,
            channel=self.channel,
            proposed_fee=1000000,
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
                "creator_fee": 1000000,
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
                "category": "생활·리빙",
                "objective": "브랜드·제품 인지도",
                "audience": "상관 없음",
                "budget_min": 1000000,
                "budget_max": 2000000,
                "format": "롱폼 영상 PPL",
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
            "status": "SOURCING",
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
            category="생활·리빙",
            objective="브랜드·제품 인지도",
            audience="상관 없음",
            budget_min=1000000,
            budget_max=2000000,
            format="Shorts",
            schedule="협의",
            deliverables="영상 1건",
            rights="2차 활용: 없음 · 경쟁사 제한: 없음",
        )
        other_offer = MatchOffer.objects.create(
            campaign=other_campaign,
            channel=self.channel,
            proposed_fee=500000,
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
        self.assertEqual(response.json()["block"]["display"], "검증기업")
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
