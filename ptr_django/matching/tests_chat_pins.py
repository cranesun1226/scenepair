"""고정 대화와 종료 기록은 계정·공유 동의 경계를 지킨다."""

import json
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from creators.models import Channel, CreatorProfile

from .models import BusinessAccount, Campaign, ChatPin, MatchOffer, Message
from .views import _room_updates


@override_settings(MATCHING_EMAIL_ENABLED=False)
class ChatPinTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.business_user = user_model.objects.create_user(username="pin-business")
        self.creator_user = user_model.objects.create_user(username="pin-creator")
        self.other_user = user_model.objects.create_user(username="pin-other")
        self.business = BusinessAccount.objects.create(
            user=self.business_user, name="고정 광고주", status="REVIEW_APPROVED"
        )
        BusinessAccount.objects.create(
            user=self.other_user, name="다른 광고주", status="REVIEW_APPROVED"
        )
        CreatorProfile.objects.create(user=self.creator_user)
        self.channel = Channel.objects.create(
            user=self.creator_user, youtube_id="pin-channel", status="CONNECTED",
            metadata={"title": "고정 채널"},
            next_sync_at=timezone.now() + timedelta(days=30),
        )
        self.campaign = Campaign.objects.create(
            business=self.business, status="RECEIVED", mode="OPERATOR",
            title="고정 캠페인", brand="고정 브랜드", objective="인지도",
            audience="전체", budget_min=100000, budget_max=200000,
            schedule="협의", deliverables="영상", rights="없음",
        )
        self.offer = MatchOffer.objects.create(
            campaign=self.campaign, channel=self.channel, status="APPLIED",
            source="CREATOR_APPLIED", share_consented_at=timezone.now(),
            expires_at=timezone.now() + timedelta(days=3),
        )
        self.brand = Client(HTTP_HOST="localhost:3200")
        self.brand.force_login(self.business_user)
        self.brand.cookies["porturun_business_session"] = self.brand.cookies[
            "porturun_influencer_session"
        ].value
        self.creator = Client(HTTP_HOST="localhost:3100")
        self.creator.force_login(self.creator_user)
        self.other = Client(HTTP_HOST="localhost:3200")
        self.other.force_login(self.other_user)
        self.other.cookies["porturun_business_session"] = self.other.cookies[
            "porturun_influencer_session"
        ].value

    def post(self, client, thread, pinned):
        prefix = "business" if client is not self.creator else "matching"
        return client.post(
            f"/api/{prefix}/chat-pins/", json.dumps({"thread": thread, "pinned": pinned}),
            content_type="application/json",
        )

    def test_pin_is_idempotent_and_separate_per_user(self):
        thread = f"offer:{self.offer.pk}"
        self.assertEqual(self.post(self.brand, thread, True).status_code, 200)
        self.assertEqual(self.post(self.brand, thread, True).status_code, 200)
        self.assertEqual(ChatPin.objects.filter(user=self.business_user).count(), 1)
        self.assertEqual(self.brand.get("/api/business/chat-pins/").json()["pins"], [thread])
        self.assertEqual(self.creator.get("/api/matching/chat-pins/").json()["pins"], [])
        self.assertEqual(self.post(self.creator, thread, True).status_code, 200)
        self.assertEqual(self.post(self.brand, thread, False).status_code, 200)
        self.assertEqual(self.post(self.brand, thread, False).status_code, 200)
        self.assertEqual(self.brand.get("/api/business/chat-pins/").json()["pins"], [])
        self.assertEqual(self.creator.get("/api/matching/chat-pins/").json()["pins"], [thread])

    def test_consultation_and_authorization(self):
        thread = f"consultation:{self.campaign.pk}"
        self.assertEqual(self.post(self.brand, thread, True).status_code, 200)
        self.assertEqual(self.brand.get("/api/business/chat-pins/").json()["pins"], [thread])
        self.assertEqual(self.post(self.other, thread, True).status_code, 404)
        self.assertEqual(self.post(self.creator, thread, True).status_code, 400)
        self.assertEqual(self.post(self.other, f"offer:{self.offer.pk}", True).status_code, 404)
        self.assertEqual(self.post(self.brand, "offer:bad", True).status_code, 400)
        self.assertEqual(self.post(self.brand, thread, "true").status_code, 400)

    def test_terminal_offer_visible_only_while_share_consent_remains(self):
        thread = f"offer:{self.offer.pk}"
        self.post(self.brand, thread, True)
        self.offer.status = "DECLINED"
        self.offer.save(update_fields=["status"])
        self.assertEqual([row["id"] for row in self.brand.get("/api/business/offers/").json()["offers"]], [str(self.offer.pk)])
        self.assertEqual(self.brand.get("/api/business/chat-pins/").json()["pins"], [thread])
        self.assertEqual(self.brand.get(f"/api/business/offers/{self.offer.pk}/room/").status_code, 200)
        self.offer.share_consented_at = None
        self.offer.save(update_fields=["share_consented_at"])
        self.assertEqual(self.brand.get("/api/business/offers/").json()["offers"], [])
        self.assertEqual(self.brand.get("/api/business/chat-pins/").json()["pins"], [])
        self.assertEqual(self.brand.get(f"/api/business/offers/{self.offer.pk}/room/").status_code, 404)
        self.assertEqual(self.post(self.brand, thread, True).status_code, 404)

    def test_business_prechat_sse_uses_same_access_rule(self):
        self.offer.source = "BUSINESS_SOURCED"
        self.offer.status = "SENT"
        self.offer.share_consented_at = None
        self.offer.save(update_fields=["source", "status", "share_consented_at"])
        message = Message.objects.create(offer=self.offer, side="creator", text="응답")
        rows = _room_updates(
            self.offer.pk, 0, self.business_user.pk, "business",
            self.brand.session.session_key,
        )
        self.assertEqual([row["id"] for row in rows], [message.pk])

    def test_post_requires_csrf_token(self):
        strict = Client(HTTP_HOST="localhost:3200", enforce_csrf_checks=True)
        strict.force_login(self.business_user)
        strict.cookies["porturun_business_session"] = strict.cookies[
            "porturun_influencer_session"
        ].value
        response = strict.post(
            "/api/business/chat-pins/",
            json.dumps({"thread": f"offer:{self.offer.pk}", "pinned": True}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN="stale",
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["error"], "CSRF_EXPIRED")
