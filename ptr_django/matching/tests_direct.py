"""직접 거래 모드·신고·차단·횟수 제한의 경계를 검증한다."""

import json
import uuid
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.forms import modelform_factory
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from compliance.test_factories import member
from creators.models import Channel, CreatorProfile

from .admin import ReportAdmin, SchedulePlanAdminForm
from .models import (
    Block,
    BusinessAccount,
    CollaborationPrice,
    CollaborationProfile,
    MatchOffer,
    OperationLog,
    Report,
    SchedulePlan,
)
from .services import publish_offer
from .test_factories import advertiser_for


@override_settings(MATCHING_EMAIL_ENABLED=False)
class DirectSafetyTests(TestCase):
    def setUp(self):
        self.brand_user = get_user_model().objects.create_user(username="direct-business-test")
        self.creator_user = get_user_model().objects.create_user(username="direct-creator-test")
        self.other = get_user_model().objects.create_user(username="direct-other-test")
        member(self.other)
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
        CollaborationPrice.objects.create(profile=profile, ppl_type="PLANNED", amount=500000)
        self.advertiser = advertiser_for(self.business)
        self.offer = MatchOffer.objects.create(
            advertiser=self.advertiser,
            channel=self.channel,
            proposed_fee_min=1000000,
            proposed_fee_max=1000000,
            expires_at=timezone.now() + timedelta(days=3),
        )
        self.brand = Client(HTTP_HOST="localhost:3200")
        self.creator = Client(HTTP_HOST="localhost:3100")
        self.stranger = Client(HTTP_HOST="localhost:3100")
        self.brand.force_login(self.brand_user)
        self.brand.cookies["porturun_business_session"] = self.brand.cookies[
            "porturun_influencer_session"
        ].value
        member(self.creator_user)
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
                "ppl_type": "PLANNED",
                "idea": "검증 아이디어",
                "available_schedule": "검증 일정",
                "shared_fields": ["summary"],
            },
        )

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
        self.assertEqual(report.advertiser, self.advertiser)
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
        for client, prefix in [(self.creator, "matching"), (self.brand, "business")]:
            self.assertEqual(
                self.post(
                    client, f"/api/{prefix}/blocks/", {"offer_id": str(self.offer.pk)}
                ).status_code,
                410,
            )
            self.assertEqual(client.get(f"/api/{prefix}/blocks/").status_code, 410)
        self.assertFalse(Block.objects.exists())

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
            self.post(
                self.creator, path, {"text": "스물한 번째", "client_key": "key-last"}
            ).status_code,
            400,
        )

    def test_report_admin_action_marks_status(self):
        report = Report.objects.create(
            reporter=self.creator_user,
            reported_user=self.brand_user,
            offer=self.offer,
            advertiser=self.advertiser,
            reason="SPAM",
        )
        tool = ReportAdmin(Report, admin.site)
        tool.mark_actioned(SimpleNamespace(user=self.brand_user), Report.objects.all())
        report.refresh_from_db()
        self.assertEqual(report.status, "ACTIONED")
        self.assertTrue(
            OperationLog.objects.filter(action="직접 거래 신고 처리: ACTIONED").exists()
        )


DIRECT_PITCH = {
    "delivery_consent": True,
    "creator_fee": 1200000,
    "ppl_type": "PLANNED",
    "idea": "지원 아이디어",
    "available_schedule": "지원 일정",
    "shared_fields": ["summary"],
}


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
        CollaborationPrice.objects.create(profile=profile, ppl_type="PLANNED", amount=500000)
        self.advertiser = advertiser_for(self.business)
        self.brand = Client(HTTP_HOST="localhost:3200")
        self.creator = Client(HTTP_HOST="localhost:3100")
        self.brand.force_login(self.brand_user)
        self.brand.cookies["porturun_business_session"] = self.brand.cookies[
            "porturun_influencer_session"
        ].value
        member(self.creator_user)
        self.creator.force_login(self.creator_user)

    def post(self, client, path, data):
        return client.post(path, json.dumps(data), content_type="application/json")

    def offer_action(self, client, offer_id, payload):
        prefix = "business" if client == self.brand else "matching"
        return self.post(client, f"/api/{prefix}/offers/{offer_id}/action/", payload)

    def prepare_selected(self):
        apply = self.post(
            self.creator,
            f"/api/matching/advertisers/{self.advertiser.pk}/pitch/",
            {
                "channel_id": str(self.channel.pk),
                **DIRECT_PITCH,
                "client_key": str(uuid.uuid4()),
                "delivery_consent": True,
            },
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
        self.advertiser.refresh_from_db()
        self.assertEqual(offer.status, "CONFIRMED")
        self.assertEqual(self.advertiser.status, "PUBLISHED")

    def test_propose_terms_guards(self):
        offer = self.prepare_selected()
        self.assertEqual(
            self.offer_action(
                self.brand, offer.pk, {"action": "propose_terms", "final_terms": ""}
            ).status_code,
            400,
        )
        self.assertEqual(
            self.offer_action(
                self.brand, offer.pk, {"action": "propose_terms", "final_terms": "가" * 5001}
            ).status_code,
            400,
        )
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
        CollaborationPrice.objects.create(profile=profile, ppl_type="PLANNED", amount=500000)
        self.assertEqual(
            self.post(
                self.creator,
                f"/api/matching/advertisers/{self.advertiser.pk}/pitch/",
                {
                    "channel_id": str(second.pk),
                    **DIRECT_PITCH,
                    "client_key": str(uuid.uuid4()),
                    "ppl_type": "PLANNED",
                },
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
                self.creator,
                offer.pk,
                {"action": "propose_terms", "final_terms": "인플루언서 재제안"},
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

    def test_schedule_draft_base_version_and_repeated_request(self):
        offer = self.prepare_selected()
        first = (timezone.now() + timedelta(days=3)).isoformat()
        payload = {"brief_due_at": first, "base_version": 0}
        self.assertEqual(self.propose_schedule(self.brand, offer.pk, payload).status_code, 201)
        # A replay or a second writer holding the same observed version creates nothing.
        self.assertEqual(
            self.propose_schedule(
                self.creator, offer.pk, {**payload, "note": "재전송"}
            ).status_code,
            400,
        )
        self.assertEqual(offer.schedule_plans.count(), 1)
        self.assertEqual(
            self.propose_schedule(
                self.brand, offer.pk, {**payload, "base_version": "bad", "note": "오류"}
            ).status_code,
            400,
        )
        self.assertEqual(
            self.propose_schedule(
                self.creator, offer.pk, {**payload, "base_version": 1, "note": "조정"}
            ).status_code,
            201,
        )
        # An acknowledgement for the superseded version cannot confirm the old plan.
        path = f"/api/business/offers/{offer.pk}/schedule/ack/"
        self.assertEqual(self.post(self.brand, path, {"version": 1}).status_code, 400)
        self.assertFalse(offer.schedule_plans.get(version=1).confirmed)
        # Legacy clients that omit the additive guard remain supported.
        self.assertEqual(
            self.propose_schedule(
                self.brand, offer.pk, {"brief_due_at": first, "note": "기존 클라이언트"}
            ).status_code,
            201,
        )
        self.assertEqual(offer.schedule_plans.count(), 3)

    def test_removed_share_withdrawal_keeps_selected_candidate(self):
        offer = self.prepare_selected()
        shared_at = offer.share_consented_at
        response = self.offer_action(self.creator, offer.pk, {"action": "revoke_share"})
        self.assertEqual(response.status_code, 410)
        self.assertEqual(response.json()["error"], "FEATURE_REMOVED")
        offer.refresh_from_db()
        self.advertiser.refresh_from_db()
        self.assertEqual(offer.status, "SELECTED")
        self.assertEqual(self.advertiser.status, "PUBLISHED")
        self.assertEqual(offer.share_consented_at, shared_at)
        self.assertEqual(len(self.brand.get("/api/business/offers/").json()["offers"]), 1)

    def test_propose_schedule_guards(self):
        offer = self.prepare_selected()
        first = (timezone.now() + timedelta(days=3)).isoformat()
        offer.status = "INTERESTED"
        offer.save()
        self.assertEqual(
            self.propose_schedule(self.brand, offer.pk, {"brief_due_at": first}).status_code, 400
        )

    def test_schedule_admin_form_shared_validation(self):

        offer = self.prepare_selected()
        # 운영 화면의 일정안 제안은 운영 중재 모드에서만 가능하다.
        self.advertiser.mode = "OPERATOR"
        self.advertiser.save()
        form_class = modelform_factory(
            SchedulePlan,
            form=SchedulePlanAdminForm,
            fields=[
                "offer",
                "brief_due_at",
                "plan_due_at",
                "plan_review_due_at",
                "draft_due_at",
                "draft_review_due_at",
                "publication_due_at",
                "settlement_due_at",
                "note",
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
        CollaborationPrice.objects.create(profile=profile, ppl_type="PLANNED", amount=500000)
        self.advertiser = advertiser_for(self.business)
        self.brand = Client(HTTP_HOST="localhost:3200")
        self.creator = Client(HTTP_HOST="localhost:3100")
        self.brand.force_login(self.brand_user)
        self.brand.cookies["porturun_business_session"] = self.brand.cookies[
            "porturun_influencer_session"
        ].value
        member(self.creator_user)
        self.creator.force_login(self.creator_user)

    def post(self, client, path, data):
        return client.post(path, json.dumps(data), content_type="application/json")

    def test_off_platform_contact_is_blocked_in_messages(self):
        from .rooms import contains_off_platform_contact

        self.assertTrue(contains_off_platform_contact("010-1234-5678로 연락주세요"))
        self.assertTrue(contains_off_platform_contact("01012345678 문자주세요"))
        for contact in [
            "010 1234 5678",
            "010.1234.5678",
            "+82 10 1234 5678",
            "０１０１２３４５６７８",
            "카톡ID test",
            "카톡아이디 test",
            "https://open.kakao.com/o/test",
            "https://t.me/test",
            "https://line.me/R/test",
        ]:
            with self.subTest(contact=contact):
                self.assertTrue(contains_off_platform_contact(contact))
        self.assertFalse(contains_off_platform_contact("주문번호 1010123456789"))
        self.assertTrue(contains_off_platform_contact("카톡 아이디 abc123으로 보내주세요"))
        self.assertTrue(contains_off_platform_contact("Reach me on Telegram"))
        self.assertFalse(contains_off_platform_contact("010으로 시작하는 번호가 있나요"))
        self.assertFalse(contains_off_platform_contact("다음 주 수요일에 공개할게요"))
        apply = self.post(
            self.creator,
            f"/api/matching/advertisers/{self.advertiser.pk}/pitch/",
            {
                "channel_id": str(self.channel.pk),
                **DIRECT_PITCH,
                "client_key": str(uuid.uuid4()),
                "delivery_consent": True,
            },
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
