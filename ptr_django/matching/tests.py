"""합성 데이터와 모의 외부 응답으로 인증·공유·조건 확정의 경계를 검증한다."""

import base64
import json
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.forms import modelform_factory
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from config import analytics
from creators.models import Channel, CreatorProfile, MetricSnapshot

from .admin import OfferAdminForm
from .models import (
    BusinessAccount,
    Campaign,
    CollaborationPrice,
    CollaborationProfile,
    ContactPreference,
    MatchOffer,
    Notification,
    OperationLog,
)
from .services import (
    dispatch_emails,
    dispatch_notifications,
    housekeeping,
    notification_url,
    publish_offer,
)

KEY = base64.urlsafe_b64encode(b"test" * 8).decode()
CAMPAIGN = {
    "title": "검증용 캠페인",
    "desired_ppl_type": "PLANNED",
    "brand": "검증용 브랜드",
    "objective": "브랜드·제품 인지도",
    "audience": "상관 없음",
    "budget_min": 1000000,
    "budget_max": 2000000,
    "schedule": "협의",
    "deliverables": "영상 1건",
    "rights": "2차 활용: 없음 · 경쟁사 제한: 없음",
    "revisions": 1,
}
WAITLIST_PROFILE = {
    "name": "대기 광고주",
    "website": "https://waitlist.example.com",
    "representative": "대기 담당자",
    "contact_phone": "010-1234-5678",
    "contact_email": "Manager@Waitlist.Example.com",
}


class FakeClient:
    def __init__(self):
        self.captures = []

    def capture(self, event, **kwargs):
        self.captures.append((event, kwargs))


@override_settings(
    GOOGLE_CLIENT_ID="synthetic-client",
    GOOGLE_CLIENT_SECRET="synthetic-secret",
    YOUTUBE_TOKEN_ENCRYPTION_KEY=KEY,
    MATCHING_EMAIL_ENABLED=False,
)
class MatchingTests(TestCase):
    def setUp(self):
        self.brand_user = get_user_model().objects.create_user(username="matching-business-test")
        self.creator_user = get_user_model().objects.create_user(username="matching-creator-test")
        self.other = get_user_model().objects.create_user(username="matching-other-test")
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
        self.channel = Channel.objects.create(
            user=self.creator_user,
            youtube_id="synthetic-matching-channel",
            metadata={"title": "검증 채널"},
            next_sync_at=timezone.now() + timedelta(days=100),
        )
        profile = CollaborationProfile.objects.create(
            channel=self.channel,
            available=True,
            minimum_fee=500000,
            maximum_fee=1500000,
            consented_at=timezone.now(),
        )
        CollaborationPrice.objects.create(
            profile=profile, ppl_type="PLANNED", amount=500000
        )
        ContactPreference.objects.create(
            user=self.brand_user,
            email="manager@brand.example.com",
            email_enabled=True,
            email_verified=True,
        )
        ContactPreference.objects.create(
            user=self.creator_user,
            email="creator@example.com",
            email_enabled=True,
            email_verified=True,
        )
        # 운영 섭외 흐름을 검증하므로 운영 중재 모드로 고정한다.
        self.campaign = Campaign.objects.create(
            business=self.business, status="SOURCING", mode="OPERATOR", **CAMPAIGN
        )
        self.offer = MatchOffer.objects.create(
            campaign=self.campaign,
            channel=self.channel,
            proposed_fee_min=1000000, proposed_fee_max=1000000,
            expires_at=timezone.now() + timedelta(days=3),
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

    def respond(self, action="interested", **extra):
        return self.post(
            self.creator,
            f"/api/matching/offers/{self.offer.pk}/action/",
            {
                "action": action,
                "creator_fee": 1000000, "ppl_type": "PLANNED",
                "idea": "검증 아이디어",
                "available_schedule": "검증 일정",
                "share_consent": True,
                "shared_fields": ["summary"],
                **extra,
            },
        )

    def prepare_selected(self):
        publish_offer(self.offer.pk, self.brand_user)
        self.assertEqual(self.respond().status_code, 200)
        self.assertEqual(
            self.post(
                self.brand, f"/api/business/offers/{self.offer.pk}/action/", {"action": "select"}
            ).status_code,
            200,
        )
        self.offer.refresh_from_db()
        self.offer.final_terms = "합성 최종 조건"
        self.offer.terms_version = 1
        self.offer.save()

    def test_google_company_login_is_removed(self):
        self.assertEqual(
            self.brand.post("/api/business/auth/google/start/", {"consent": "yes"}).status_code, 404
        )

    def test_unverified_creator_console_endpoints_require_verification(self):
        self.channel.status = "PAUSED"
        self.channel.save()
        gated = [
            self.creator.get("/api/matching/discover/"),
            self.creator.get(f"/api/matching/campaigns/{self.campaign.pk}/"),
            self.creator.get("/api/matching/offers/"),
            self.creator.get(f"/api/matching/channels/{self.channel.pk}/profile/"),
            self.post(
                self.creator,
                f"/api/matching/channels/{self.channel.pk}/profile/save/",
                {},
            ),
            self.post(
                self.creator,
                f"/api/matching/channels/{self.channel.pk}/profile/clear/",
                {},
            ),
            self.creator.get("/api/matching/notifications/"),
            self.creator.get(f"/api/matching/offers/{self.offer.pk}/room/"),
            self.creator.get(f"/api/matching/offers/{self.offer.pk}/room/events/"),
        ]
        for response in gated:
            self.assertEqual(response.status_code, 403)
            self.assertEqual(response.json()["error"], "VERIFICATION_REQUIRED")
        # 채널 목록·세션은 인증 유지를 위해 미인증에도 연다.
        self.assertEqual(self.creator.get("/api/channels/").status_code, 200)
        me = self.creator.get("/api/auth/me/").json()
        self.assertFalse(me["verified"])
        self.assertEqual(me["verified_channel_count"], 0)
        self.channel.status = "CONNECTED"
        self.channel.save()
        self.assertEqual(self.creator.get("/api/matching/discover/").status_code, 200)
        me = self.creator.get("/api/auth/me/").json()
        self.assertTrue(me["verified"])
        self.assertEqual(me["verified_channel_count"], 1)

    def test_contact_consent_requires_verified_email(self):
        self.prepare_selected()
        ContactPreference.objects.filter(user=self.creator_user).update(email_verified=False)
        self.assertEqual(
            self.post(
                self.creator,
                f"/api/matching/offers/{self.offer.pk}/action/",
                {"action": "contact", "consent": True},
            ).status_code,
            400,
        )
        ContactPreference.objects.filter(user=self.creator_user).update(email_verified=True)
        self.assertEqual(
            self.post(
                self.creator,
                f"/api/matching/offers/{self.offer.pk}/action/",
                {"action": "contact", "consent": True},
            ).status_code,
            200,
        )

    def test_company_cookie_does_not_log_in_creator(self):
        browser = Client(HTTP_HOST="localhost:3200")
        browser.get("/api/business/auth/me/")
        browser.force_login(self.brand_user)
        session_key = browser.cookies["porturun_influencer_session"].value
        browser.cookies["porturun_business_session"] = session_key
        del browser.cookies["porturun_influencer_session"]
        self.assertIsNotNone(browser.get("/api/business/auth/me/").json()["business"])
        self.assertIsNone(browser.get("/api/auth/me/", HTTP_HOST="localhost:3100").json()["user"])

    def test_loopback_alias_can_open_business_session(self):
        response = Client(HTTP_HOST="127.0.0.1:3200").get("/api/business/auth/me/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("porturun_business_csrf", response.cookies)

    def test_wrong_surface_and_other_owners_are_rejected(self):
        self.assertEqual(self.creator.get("/api/business/campaigns/").status_code, 404)
        other_client = Client(HTTP_HOST="localhost:3100")
        CreatorProfile.objects.create(user=self.other, consented_at=timezone.now())
        other_client.force_login(self.other)
        self.assertEqual(
            self.post(
                other_client, f"/api/matching/channels/{self.channel.pk}/profile/save/", {}
            ).status_code,
            403,
        )

    def test_csrf_is_required_and_company_origin_works(self):
        client = Client(enforce_csrf_checks=True, HTTP_HOST="localhost:3200")
        expired = client.post("/api/business/auth/kakao/start/", {"consent": "yes"})
        self.assertEqual(expired.status_code, 302)
        self.assertIn("http://localhost:3200/", expired.url)
        self.assertIn("INVALID_OAUTH_STATE", expired.url)
        me = client.get("/api/business/auth/me/")
        self.assertIn("porturun_business_csrf", me.cookies)
        response = client.post(
            "/api/business/auth/kakao/start/",
            {"consent": "yes", "csrfmiddlewaretoken": me.json()["csrf_token"]},
            HTTP_ORIGIN="http://localhost:3200",
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("EMAIL_LOGIN_REQUIRED", response.url)

    def test_waitlist_registers_and_normalizes_contact(self):
        self.business.status = "UNVERIFIED"
        self.business.save()
        response = self.post(self.brand, "/api/business/waitlist/", WAITLIST_PROFILE)
        self.assertEqual(response.status_code, 201)
        payload = response.json()["business"]
        self.assertEqual(payload["status"], "WAITLIST")
        self.assertEqual(payload["contact_phone"], "01012345678")
        self.assertEqual(payload["contact_email"], "manager@waitlist.example.com")
        self.assertIsNotNone(payload["waitlist_requested_at"])
        self.assertFalse(payload["verified"])
        self.business.refresh_from_db()
        self.assertEqual(self.business.status, "WAITLIST")
        self.assertIsNotNone(self.business.waitlist_requested_at)

    def test_waitlist_validates_contact(self):
        self.business.status = "UNVERIFIED"
        self.business.save()
        for profile in [
            {**WAITLIST_PROFILE, "contact_phone": "1234"},
            {**WAITLIST_PROFILE, "contact_phone": ""},
            {**WAITLIST_PROFILE, "contact_email": "not-an-email"},
            {**WAITLIST_PROFILE, "name": ""},
            {**WAITLIST_PROFILE, "website": "not-a-url"},
        ]:
            self.assertEqual(
                self.post(self.brand, "/api/business/waitlist/", profile).status_code, 400
            )
        self.business.refresh_from_db()
        self.assertEqual(self.business.status, "UNVERIFIED")

    def test_waitlist_resubmits_and_verified_cannot_rejoin(self):
        self.business.status = "NEEDS_INFO"
        self.business.review_note = "연락처를 확인해 주세요."
        self.business.save()
        response = self.post(self.brand, "/api/business/waitlist/", WAITLIST_PROFILE)
        self.assertEqual(response.status_code, 200)
        self.business.refresh_from_db()
        self.assertEqual(self.business.status, "WAITLIST")
        self.assertEqual(self.business.review_note, "")
        self.business.status = "REVIEW_APPROVED"
        self.business.save()
        self.assertEqual(
            self.post(self.brand, "/api/business/waitlist/", WAITLIST_PROFILE).status_code,
            400,
        )

    def test_unverified_business_console_endpoints_require_verification(self):
        self.business.status = "WAITLIST"
        self.business.save()
        gated = [
            self.brand.get("/api/business/campaigns/"),
            self.post(self.brand, "/api/business/campaigns/save/", CAMPAIGN),
            self.brand.get("/api/business/creators/"),
            self.brand.get("/api/business/offers/"),
            self.brand.get("/api/business/notifications/"),
            self.brand.get(f"/api/business/offers/{self.offer.pk}/room/"),
            self.post(self.brand, "/api/business/profile/", WAITLIST_PROFILE),
        ]
        for response in gated:
            self.assertEqual(response.status_code, 403)
            self.assertEqual(response.json()["error"], "VERIFICATION_REQUIRED")
        # 세션·대기자 등록은 승인 전에도 연다.
        me = self.brand.get("/api/business/auth/me/").json()
        self.assertFalse(me["business"]["verified"])
        self.assertEqual(me["business"]["status"], "WAITLIST")
        resubmit = self.post(self.brand, "/api/business/waitlist/", WAITLIST_PROFILE)
        self.assertEqual(resubmit.status_code, 200)
        self.business.status = "REVIEW_APPROVED"
        self.business.save()
        self.assertEqual(self.brand.get("/api/business/campaigns/").status_code, 200)

    def test_verified_business_profile_save_keeps_approval(self):
        response = self.post(
            self.brand,
            "/api/business/profile/",
            {**WAITLIST_PROFILE, "name": "변경된 광고주"},
        )
        self.assertEqual(response.status_code, 200)
        self.business.refresh_from_db()
        self.assertEqual(self.business.name, "변경된 광고주")
        self.assertEqual(self.business.status, "REVIEW_APPROVED")
        self.assertEqual(self.business.contact_phone, "01012345678")
        self.assertEqual(self.business.website, "https://brand.example.com")
        self.assertEqual(self.business.pending_website, "https://waitlist.example.com")
        self.assertEqual(response.json()["business"]["pending_website"], "https://waitlist.example.com")

    def test_approved_business_can_cancel_pending_site_without_losing_access(self):
        self.business.pending_website = "https://pending.example.com"
        self.business.save(update_fields=["pending_website"])
        response = self.post(
            self.brand, "/api/business/profile/",
            {**WAITLIST_PROFILE, "website": "https://brand.example.com"},
        )
        self.assertEqual(response.status_code, 200)
        self.business.refresh_from_db()
        self.assertEqual(self.business.pending_website, "")
        self.assertEqual(self.business.status, "REVIEW_APPROVED")
        self.assertEqual(response.json()["business"]["website"], "https://brand.example.com")

    def test_campaign_validation_preserves_field_errors_and_legacy_detail(self):
        response = self.post(
            self.brand, "/api/business/campaigns/save/",
            {**CAMPAIGN, "budget_min": -1, "deliverables": "가" * 5001, "submit": True},
        )
        self.assertEqual(response.status_code, 400)
        payload = response.json()
        self.assertEqual(payload["error"], "VALIDATION_ERROR")
        self.assertTrue(payload["detail"])
        self.assertIn("budget_min", payload["field_errors"])
        self.assertIn("deliverables", payload["field_errors"])
        self.assertEqual(Campaign.objects.count(), 1)

    def test_offer_thumbnail_follows_existing_identity_visibility(self):
        from .views import offer_data

        self.channel.metadata["thumbnail"] = "https://example.test/channel.webp"
        self.offer.source = "OPERATOR"
        self.offer.share_consented_at = None
        self.assertIsNone(offer_data(self.offer, "business")["channel_thumbnail"])
        self.assertEqual(
            offer_data(self.offer, "creator")["channel_thumbnail"],
            "https://example.test/channel.webp",
        )
        self.offer.source = "BUSINESS_SOURCED"
        self.assertEqual(
            offer_data(self.offer, "business")["channel_thumbnail"],
            "https://example.test/channel.webp",
        )

    def test_campaign_text_limits_apply_to_drafts_and_submissions(self):
        path = "/api/business/campaigns/save/"
        for submit in (False, True):
            for field, limit in (("deliverables", 5000), ("rights", 1000)):
                response = self.post(
                    self.brand,
                    path,
                    {**CAMPAIGN, field: "가" * (limit + 1), "submit": submit},
                )
                self.assertEqual(response.status_code, 400)
        self.assertEqual(Campaign.objects.count(), 1)
        response = self.post(
            self.brand, path, {**CAMPAIGN, "deliverables": "가" * 5000}
        )
        self.assertEqual(response.status_code, 201)

    def test_campaign_draft_quota_allows_edits_and_direct_submissions(self):
        path = "/api/business/campaigns/save/"
        draft_ids = []
        for index in range(10):
            response = self.post(self.brand, path, {**CAMPAIGN, "title": f"초안 {index}"})
            self.assertEqual(response.status_code, 201)
            draft_ids.append(response.json()["campaign"]["id"])
        self.assertEqual(self.post(self.brand, path, CAMPAIGN).status_code, 400)
        updated = self.post(
            self.brand,
            f"/api/business/campaigns/{draft_ids[0]}/save/",
            {**CAMPAIGN, "title": "수정한 초안"},
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json()["campaign"]["title"], "수정한 초안")
        self.assertEqual(
            self.post(self.brand, path, {**CAMPAIGN, "submit": True}).status_code, 201
        )

    def test_campaign_desired_type_required_on_submit_only(self):
        path = "/api/business/campaigns/save/"
        bare = {k: v for k, v in CAMPAIGN.items() if k != "desired_ppl_type"}
        draft = self.post(self.brand, path, {**bare, "title": "유형 없는 초안"})
        self.assertEqual(draft.status_code, 201)
        self.assertIsNone(draft.json()["campaign"]["desired_ppl_type"])
        self.assertIsNone(draft.json()["campaign"]["desired_ppl_type_label"])
        self.assertEqual(
            self.post(self.brand, path, {**bare, "submit": True}).status_code, 400
        )
        self.assertEqual(
            self.post(
                self.brand, path, {**bare, "desired_ppl_type": "BOGUS", "submit": True}
            ).status_code,
            400,
        )
        submitted = self.post(self.brand, path, {**CAMPAIGN, "submit": True})
        self.assertEqual(submitted.status_code, 201)
        campaign = submitted.json()["campaign"]
        self.assertEqual(
            (campaign["desired_ppl_type"], campaign["desired_ppl_type_label"]),
            ("PLANNED", "기획 PPL"),
        )

    def test_campaign_total_quota_blocks_new_rows_but_allows_draft_edits(self):
        closed = [Campaign(business=self.business, status="CLOSED", **CAMPAIGN) for _ in range(198)]
        draft = Campaign(business=self.business, status="DRAFT", **CAMPAIGN)
        Campaign.objects.bulk_create([*closed, draft])
        self.assertEqual(Campaign.objects.filter(business=self.business).count(), 200)
        self.assertEqual(
            self.post(self.brand, "/api/business/campaigns/save/", CAMPAIGN).status_code, 400
        )
        self.assertEqual(
            self.post(
                self.brand,
                f"/api/business/campaigns/{draft.pk}/save/",
                {**CAMPAIGN, "title": "한도 내 수정"},
            ).status_code,
            200,
        )
        self.assertEqual(Campaign.objects.filter(business=self.business).count(), 200)

    def test_active_campaign_cannot_be_rewritten(self):
        response = self.post(
            self.brand,
            f"/api/business/campaigns/{self.campaign.pk}/save/",
            {**CAMPAIGN, "title": "changed"},
        )
        self.assertEqual(response.status_code, 400)
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.title, CAMPAIGN["title"])

    def test_collaboration_requires_ppl_prices(self):
        path = f"/api/matching/channels/{self.channel.pk}/profile/save/"
        get_path = f"/api/matching/channels/{self.channel.pk}/profile/"
        # 가격은 필수다. 구 available 키가 있든 없든 검증은 동일하다.
        self.assertEqual(self.post(self.creator, path, {"available": True}).status_code, 400)
        self.assertEqual(self.post(self.creator, path, {}).status_code, 400)
        # 구 범위 키만으로는 저장되지 않는다.
        legacy = {"minimum_fee": 1000000, "maximum_fee": 3000000}
        self.assertEqual(self.post(self.creator, path, legacy).status_code, 400)
        for bad in [
            {},
            {"PLANNED": 0},
            {"PLANNED": -100},
            {"PLANNED": True},
            {"PLANNED": 100.5},
            {"BOGUS": 1000000},
        ]:
            self.assertEqual(
                self.post(self.creator, path, {"prices": bad}).status_code,
                400,
            )
        payload = {"prices": {"PLANNED": 1000000, "SHORTS": 500000}}
        self.assertEqual(self.post(self.creator, path, payload).status_code, 200)
        profile = CollaborationProfile.objects.get(channel=self.channel)
        self.assertEqual(
            {item.ppl_type: item.amount for item in profile.prices.all()},
            {"PLANNED": 1000000, "SHORTS": 500000},
        )
        self.assertIsNotNone(profile.consented_at)
        data = self.creator.get(get_path).json()["profile"]
        self.assertEqual(
            data,
            {
                "available": True,
                "eligible": True,
                "registered": True,
                "discovery_paused_at": None,
                "prices": {"PLANNED": 1000000, "SHORTS": 500000},
                "analytics_consented": False,
                "analytics_enabled": False,
            },
        )
        Channel.objects.create(
            user=self.creator_user,
            youtube_id="secondary-matching-channel",
            metadata={"title": "보조 검증 채널"},
            next_sync_at=timezone.now() + timedelta(days=100),
        )
        self.channel.status = "PAUSED"
        self.channel.save(update_fields=["status"])
        self.assertFalse(self.creator.get(get_path).json()["profile"]["eligible"])
        self.channel.status = "CONNECTED"
        self.channel.save(update_fields=["status"])
        profile.consented_at = None
        profile.save(update_fields=["consented_at"])
        self.assertFalse(self.creator.get(get_path).json()["profile"]["eligible"])
        profile.consented_at = timezone.now()
        profile.save(update_fields=["consented_at"])
        CollaborationPrice.objects.filter(profile=profile).delete()
        self.assertFalse(self.creator.get(get_path).json()["profile"]["eligible"])
        self.assertFalse(self.creator.get(get_path).json()["profile"]["available"])

    def test_visibility_endpoint_preserves_creator_choice(self):
        base = f"/api/matching/channels/{self.channel.pk}/profile/"
        preview = self.creator.get(base + "preview/")
        self.assertEqual(preview.status_code, 200)
        self.assertTrue(preview.json()["visible"])
        self.assertEqual(preview.json()["creator"]["prices"][0]["price"], 500000)
        self.assertEqual(self.brand.get("/api/business/creators/").json()["total"], 1)
        visibility = base + "visibility/"
        self.assertEqual(self.post(self.creator, visibility, {"visible": False}).status_code, 200)
        profile = CollaborationProfile.objects.get(channel=self.channel)
        self.assertIsNotNone(profile.discovery_paused_at)
        self.assertEqual(profile.prices.get(ppl_type="PLANNED").amount, 500000)
        self.assertEqual(self.brand.get("/api/business/creators/").json()["total"], 0)
        self.assertEqual(self.brand.get("/api/business/creator-channels/").json()["total"], 0)
        self.assertIsNotNone(self.creator.get(base).json()["profile"]["discovery_paused_at"])
        self.assertEqual(self.post(self.creator, visibility, {"visible": True}).status_code, 200)
        self.assertEqual(self.brand.get("/api/business/creators/").json()["total"], 1)

    def test_preview_without_profile_does_not_create_one(self):
        channel = Channel.objects.create(
            user=self.creator_user,
            youtube_id="unregistered-preview-channel",
            metadata={"title": "미등록 채널"},
            next_sync_at=timezone.now() + timedelta(days=100),
        )
        response = self.creator.get(f"/api/matching/channels/{channel.pk}/profile/preview/")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["visible"])
        self.assertEqual(response.json()["creator"]["prices"], [])
        self.assertFalse(CollaborationProfile.objects.filter(channel=channel).exists())

    def test_paused_channel_is_hidden_but_existing_offer_can_continue(self):
        publish_offer(self.offer.pk, self.brand_user)
        self.assertEqual(self.respond().status_code, 200)
        CollaborationProfile.objects.filter(channel=self.channel).update(discovery_paused_at=timezone.now())
        self.assertEqual(self.brand.get("/api/business/creators/").json()["total"], 0)
        self.offer.refresh_from_db()
        self.assertEqual(self.offer.status, "INTERESTED")
        self.assertEqual(self.brand.get(f"/api/business/offers/{self.offer.pk}/room/").status_code, 200)

    def test_disconnect_preserves_channel_with_offer_record(self):
        channels = self.creator.get("/api/channels/").json()["channels"]
        self.assertTrue(next(row for row in channels if row["id"] == str(self.channel.pk))["has_offers"])
        response = self.post(self.creator, f"/api/channels/{self.channel.pk}/disconnect/", {})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"], "CHANNEL_HAS_OFFERS")
        self.assertTrue(MatchOffer.objects.filter(pk=self.offer.pk).exists())
        self.assertTrue(Channel.objects.filter(pk=self.channel.pk).exists())
        removed_data = self.post(self.creator, f"/api/channels/{self.channel.pk}/data/delete/", {})
        self.assertEqual(removed_data.status_code, 200)
        self.assertTrue(MatchOffer.objects.filter(pk=self.offer.pk).exists())
        self.channel.refresh_from_db()
        self.assertEqual(self.channel.status, "PAUSED")

    def test_clear_impact_token_requires_fresh_confirmation(self):
        base = f"/api/matching/channels/{self.channel.pk}/profile/"
        impact = self.creator.get(base + "clear-impact/").json()
        self.assertFalse(impact["blocked"])
        self.assertEqual(self.post(self.creator, base + "clear/", {"confirmation_token": impact["confirmation_token"] + "x"}).status_code, 400)
        CollaborationPrice.objects.filter(profile__channel=self.channel).update(amount=700000)
        self.assertEqual(self.post(self.creator, base + "clear/", {"confirmation_token": impact["confirmation_token"]}).status_code, 400)
        self.assertTrue(CollaborationPrice.objects.filter(profile__channel=self.channel).exists())
        refreshed = self.creator.get(base + "clear-impact/").json()
        self.assertEqual(self.post(self.creator, base + "clear/", {"confirmation_token": refreshed["confirmation_token"]}).status_code, 200)
        self.assertFalse(CollaborationPrice.objects.filter(profile__channel=self.channel).exists())

    def test_visibility_and_preview_require_channel_owner_and_csrf(self):
        base = f"/api/matching/channels/{self.channel.pk}/profile/"
        CreatorProfile.objects.create(user=self.other, consented_at=timezone.now())
        Channel.objects.create(user=self.other, youtube_id="other-owner-channel", metadata={"title": "다른 채널"}, next_sync_at=timezone.now() + timedelta(days=100))
        other_client = Client(HTTP_HOST="localhost:3100")
        other_client.force_login(self.other)
        self.assertEqual(other_client.get(base + "preview/").status_code, 404)
        self.assertEqual(self.post(other_client, base + "visibility/", {"visible": False}).status_code, 404)
        csrf_client = Client(HTTP_HOST="localhost:3100", enforce_csrf_checks=True)
        csrf_client.cookies = self.creator.cookies
        csrf_response = self.post(csrf_client, base + "visibility/", {"visible": False})
        self.assertEqual(csrf_response.status_code, 302)
        self.assertIn("INVALID_OAUTH_STATE", csrf_response.headers["Location"])
        self.assertIsNone(CollaborationProfile.objects.get(channel=self.channel).discovery_paused_at)

    def test_collaboration_clear_stops_exposure_and_revokes_sharing(self):
        save_path = f"/api/matching/channels/{self.channel.pk}/profile/save/"
        clear_path = f"/api/matching/channels/{self.channel.pk}/profile/clear/"
        get_path = f"/api/matching/channels/{self.channel.pk}/profile/"
        self.assertTrue(self.creator.get("/api/auth/me/").json()["matching_onboarded"])
        self.assertFalse(self.creator.get("/api/auth/me/").json()["matching_setup"])
        self.assertEqual(
            self.post(self.creator, save_path, {"prices": {"PLANNED": 500000}}).status_code,
            200,
        )
        self.assertTrue(self.creator.get("/api/auth/me/").json()["matching_setup"])
        publish_offer(self.offer.pk, self.brand_user)
        self.assertEqual(self.respond().status_code, 200)
        self.offer.refresh_from_db()
        self.assertIsNotNone(self.offer.share_consented_at)
        MatchOffer.objects.filter(pk=self.offer.pk).update(
            business_contact_consent=True, creator_contact_consent=True
        )
        room_path = f"/api/business/offers/{self.offer.pk}/room/"
        self.assertEqual(len(self.brand.get("/api/business/offers/").json()["offers"]), 1)
        self.assertEqual(self.brand.get(room_path).status_code, 200)
        self.assertEqual(self.post(self.creator, clear_path, {}).status_code, 200)
        profile = CollaborationProfile.objects.get(channel=self.channel)
        self.assertIsNone(profile.consented_at)
        self.assertFalse(profile.available)
        self.assertEqual(profile.prices.count(), 0)
        self.assertEqual(
            self.creator.get(get_path).json()["profile"],
            {"available": False, "eligible": False, "registered": False, "discovery_paused_at": None, "prices": {}, "analytics_consented": False, "analytics_enabled": False},
        )
        self.offer.refresh_from_db()
        self.assertEqual(self.offer.shared_fields, [])
        self.assertIsNone(self.offer.share_consented_at)
        self.assertFalse(self.offer.creator_contact_consent)
        self.assertFalse(self.offer.business_contact_consent)
        me = self.creator.get("/api/auth/me/").json()
        self.assertFalse(me["matching_onboarded"])
        self.assertTrue(me["matching_setup"])
        # 광고주 측 목록·협업방에서 사라지고, 인플루언서 측에서는 그대로 보인다.
        self.assertEqual(self.brand.get("/api/business/offers/").json()["offers"], [])
        self.assertEqual(self.brand.get(room_path).status_code, 404)
        self.assertEqual(len(self.creator.get("/api/matching/offers/").json()["offers"]), 1)
        # 이미 중단된 상태에서도 멱등하게 성공한다.
        self.assertEqual(self.post(self.creator, clear_path, {}).status_code, 200)
        # 다시 저장하면 노출이 복원된다.
        self.assertEqual(
            self.post(self.creator, save_path, {"prices": {"PLANNED": 700000}}).status_code,
            200,
        )
        self.assertTrue(self.creator.get(get_path).json()["profile"]["eligible"])
        self.assertTrue(self.creator.get("/api/auth/me/").json()["matching_onboarded"])
        # 공유는 자동 복원되지 않고, 응답 수정으로 다시 공유한다.
        self.assertEqual(self.brand.get("/api/business/offers/").json()["offers"], [])
        self.assertEqual(self.respond().status_code, 200)
        self.assertEqual(len(self.brand.get("/api/business/offers/").json()["offers"]), 1)

    def test_collaboration_clear_notifies_and_logs_hidden_offers(self):
        self.campaign.status = "NEGOTIATING"
        self.campaign.save(update_fields=["status", "updated_at"])
        self.offer.status = "SELECTED"
        self.offer.share_consented_at = timezone.now()
        self.offer.shared_fields = ["summary"]
        self.offer.save()

        direct_campaigns = []
        direct_offers = []
        for status, title in (("APPLIED", "직접 거래 지원"), ("INTERESTED", "직접 거래 관심")):
            campaign = Campaign.objects.create(
                business=self.business,
                mode="DIRECT",
                status="PROPOSED",
                **{**CAMPAIGN, "title": title},
            )
            offer = MatchOffer.objects.create(
                campaign=campaign,
                channel=self.channel,
                status=status,
                source="CREATOR_APPLIED",
                creator_contact_consent=True,
                business_contact_consent=True,
                shared_fields=["summary"],
                share_consented_at=timezone.now(),
                expires_at=timezone.now() + timedelta(days=3),
            )
            direct_campaigns.append(campaign)
            direct_offers.append(offer)

        pitch_campaign = Campaign.objects.create(
            business=self.business,
            mode="DIRECT",
            origin="PITCH",
            status="RECEIVED",
            **{**CAMPAIGN, "title": "철회되는 역제안"},
        )
        pitch_offer = MatchOffer.objects.create(
            campaign=pitch_campaign,
            channel=self.channel,
            status="APPLIED",
            source="CREATOR_PITCHED",
            shared_fields=["summary"],
            share_consented_at=timezone.now(),
            expires_at=timezone.now() + timedelta(days=3),
        )

        confirmed_campaign = Campaign.objects.create(
            business=self.business,
            mode="DIRECT",
            status="AGREED",
            **{**CAMPAIGN, "title": "확정된 직접 거래"},
        )
        confirmed = MatchOffer.objects.create(
            campaign=confirmed_campaign,
            channel=self.channel,
            status="CONFIRMED",
            source="CREATOR_APPLIED",
            creator_contact_consent=True,
            business_contact_consent=True,
            shared_fields=["summary"],
            share_consented_at=timezone.now(),
            expires_at=timezone.now() + timedelta(days=3),
        )

        clear_path = f"/api/matching/channels/{self.channel.pk}/profile/clear/"
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.post(self.creator, clear_path, {}).status_code, 200)

        self.offer.refresh_from_db()
        self.assertEqual(self.offer.status, "SELECTED")
        self.assertIsNone(self.offer.share_consented_at)
        operator_notice = Notification.objects.get(
            user=self.brand_user, target=f"campaign:{self.campaign.pk}"
        )
        self.assertIn("포투런이 진행 여부를 확인합니다", operator_notice.text)
        self.assertIn(
            f"?tab=requests&request={self.campaign.pk}", notification_url(operator_notice)
        )

        for offer, campaign in zip(direct_offers, direct_campaigns, strict=True):
            offer.refresh_from_db()
            self.assertEqual(offer.status, "WITHDRAWN")
            self.assertIsNone(offer.share_consented_at)
            self.assertFalse(offer.creator_contact_consent)
            self.assertFalse(offer.business_contact_consent)
            self.assertTrue(
                Notification.objects.filter(
                    user=self.brand_user, target=f"campaign:{campaign.pk}"
                ).exists()
            )
            self.assertTrue(
                OperationLog.objects.filter(
                    actor=self.creator_user, campaign=campaign
                ).exists()
            )

        pitch_offer.refresh_from_db()
        pitch_campaign.refresh_from_db()
        self.assertEqual(pitch_offer.status, "WITHDRAWN")
        self.assertEqual(pitch_campaign.status, "CLOSED")
        self.assertEqual(
            pitch_campaign.public_note, "역제안이 종료되어 요청을 정리했습니다."
        )
        self.assertTrue(
            OperationLog.objects.filter(
                actor=self.creator_user, campaign=pitch_campaign
            ).exists()
        )

        confirmed.refresh_from_db()
        self.assertEqual(confirmed.status, "CONFIRMED")
        self.assertIsNotNone(confirmed.share_consented_at)
        self.assertTrue(confirmed.business_contact_consent)
        self.assertFalse(
            Notification.objects.filter(
                user=self.brand_user, target=f"campaign:{confirmed_campaign.pk}"
            ).exists()
        )

    def test_collaboration_clear_preserves_confirmed_deals(self):
        self.prepare_selected()
        approve = {"action": "approve_terms", "terms_version": 1}
        self.assertEqual(
            self.post(
                self.creator, f"/api/matching/offers/{self.offer.pk}/action/", approve
            ).status_code,
            200,
        )
        self.assertEqual(
            self.post(
                self.brand, f"/api/business/offers/{self.offer.pk}/action/", approve
            ).status_code,
            200,
        )
        self.offer.refresh_from_db()
        self.assertEqual(self.offer.status, "CONFIRMED")
        clear_path = f"/api/matching/channels/{self.channel.pk}/profile/clear/"
        self.assertEqual(self.post(self.creator, clear_path, {}).status_code, 200)
        self.offer.refresh_from_db()
        self.assertIsNotNone(self.offer.share_consented_at)
        inbox = self.brand.get("/api/business/offers/").json()["offers"]
        self.assertEqual([offer["id"] for offer in inbox], [str(self.offer.pk)])
        self.assertIsNone(inbox[0]["contacts"])
        self.assertEqual(
            self.brand.get(f"/api/business/offers/{self.offer.pk}/room/").status_code, 200
        )

    def test_collaboration_clear_blocked_by_direct_negotiation(self):
        campaign = Campaign.objects.create(
            business=self.business, status="NEGOTIATING", mode="DIRECT", **CAMPAIGN
        )
        offer = MatchOffer.objects.create(
            campaign=campaign,
            channel=self.channel,
            status="SELECTED",
            source="CREATOR_APPLIED",
            proposed_fee_min=0,
            proposed_fee_max=0,
            creator_fee=1000000,
            ppl_type="PLANNED",
            share_consented_at=timezone.now(),
            expires_at=timezone.now() + timedelta(days=3),
        )
        clear_path = f"/api/matching/channels/{self.channel.pk}/profile/clear/"
        response = self.post(self.creator, clear_path, {})
        self.assertEqual(response.status_code, 400)
        self.assertIn("직접 거래", response.json()["detail"])
        # 차단되면 아무 것도 바뀌지 않는다.
        profile = CollaborationProfile.objects.get(channel=self.channel)
        self.assertIsNotNone(profile.consented_at)
        self.assertEqual(profile.prices.count(), 1)
        offer.refresh_from_db()
        self.assertIsNotNone(offer.share_consented_at)
        self.assertFalse(Notification.objects.filter(user=self.brand_user).exists())
        self.assertFalse(OperationLog.objects.exists())

    def test_matching_onboarding_events_fire_on_exposure_transitions(self):
        save_path = f"/api/matching/channels/{self.channel.pk}/profile/save/"
        clear_path = f"/api/matching/channels/{self.channel.pk}/profile/clear/"
        fake = FakeClient()
        with patch.object(analytics, "_client", fake):
            # 픽스처는 이미 노출 중이라 단순 재저장에서는 찍지 않는다.
            self.assertEqual(
                self.post(self.creator, save_path, {"prices": {"PLANNED": 1000000}}).status_code,
                200,
            )
            self.assertEqual(self.post(self.creator, clear_path, {}).status_code, 200)
            self.assertEqual(self.post(self.creator, clear_path, {}).status_code, 200)
            self.assertEqual(
                self.post(self.creator, save_path, {"prices": {"SHORTS": 300000}}).status_code,
                200,
            )
        names = [event for event, _ in fake.captures]
        self.assertEqual(names, ["creator_matching_paused", "creator_matching_onboarded"])
        paused = fake.captures[0][1]["properties"]
        self.assertEqual(paused["surface"], "influencer")
        self.assertEqual(paused["role"], "creator")
        onboarded = fake.captures[1][1]["properties"]
        self.assertEqual(onboarded["surface"], "influencer")
        self.assertEqual(onboarded["role"], "creator")
        self.assertEqual(onboarded["ppl_types"], ["SHORTS"])

    def test_offer_hidden_before_real_interest_and_share_consent(self):
        publish_offer(self.offer.pk, self.brand_user)
        self.assertEqual(self.brand.get("/api/business/offers/").json()["offers"], [])
        self.assertEqual(self.respond(share_consent=None).status_code, 200)
        self.offer.refresh_from_db()
        self.assertIsNotNone(self.offer.share_consented_at)
        self.assertEqual(
            self.brand.get("/api/business/offers/").json()["offers"][0]["channel_title"],
            "검증 채널",
        )

    def test_counter_does_not_publish_candidate(self):
        publish_offer(self.offer.pk, self.brand_user)
        self.assertEqual(self.respond("counter").status_code, 200)
        self.assertEqual(self.brand.get("/api/business/offers/").json()["offers"], [])

    def test_only_chosen_fresh_statistics_are_shared(self):
        publish_offer(self.offer.pk, self.brand_user)
        self.respond()
        MetricSnapshot.objects.create(
            channel=self.channel,
            report="summary",
            period=28,
            payload={"rows": [{"views": 100}]},
            collected_at=timezone.now(),
        )
        MetricSnapshot.objects.create(
            channel=self.channel,
            report="countries",
            period=28,
            payload={"rows": [{"country": "KR"}]},
            collected_at=timezone.now(),
        )
        data = self.brand.get("/api/business/offers/").json()["offers"][0]
        self.assertEqual(set(data["reports"]), {"summary"})
        self.channel.status = "PAUSED"
        self.channel.save()
        data = self.brand.get("/api/business/offers/").json()["offers"][0]
        self.assertEqual(data["reports"], {})
        self.assertIsNone(data["channel_youtube_id"])

    def test_revocation_removes_company_access(self):
        publish_offer(self.offer.pk, self.brand_user)
        self.respond()
        self.assertEqual(self.respond("revoke_share").status_code, 200)
        self.assertEqual(self.brand.get("/api/business/offers/").json()["offers"], [])

    def test_final_terms_need_both_users_and_same_version(self):
        self.prepare_selected()
        path = f"/api/business/offers/{self.offer.pk}/action/"
        self.assertEqual(
            self.post(
                self.brand, path, {"action": "approve_terms", "terms_version": 0}
            ).status_code,
            400,
        )
        self.assertEqual(
            self.post(
                self.brand, path, {"action": "approve_terms", "terms_version": 1}
            ).status_code,
            200,
        )
        self.offer.refresh_from_db()
        self.assertEqual(self.offer.status, "SELECTED")
        self.assertEqual(self.respond("approve_terms", terms_version=1).status_code, 200)
        self.offer.refresh_from_db()
        self.campaign.refresh_from_db()
        self.assertEqual(self.offer.status, "CONFIRMED")
        self.assertEqual(self.campaign.status, "AGREED")

    def test_contacts_require_both_consents(self):
        self.prepare_selected()
        self.post(
            self.brand,
            f"/api/business/offers/{self.offer.pk}/action/",
            {"action": "contact", "consent": True},
        )
        self.assertIsNone(self.brand.get("/api/business/offers/").json()["offers"][0]["contacts"])
        self.respond("contact", consent=True)
        self.assertIsNotNone(
            self.brand.get("/api/business/offers/").json()["offers"][0]["contacts"]
        )

    def test_counter_notifies_business(self):
        publish_offer(self.offer.pk, self.brand_user)
        self.assertEqual(self.respond("counter").status_code, 200)
        self.assertTrue(
            Notification.objects.filter(
                user=self.brand_user,
                target=f"offer:{self.offer.pk}",
                text__contains="조율",
            ).exists()
        )

    def test_first_approval_notifies_peer_before_confirm(self):
        self.prepare_selected()
        path = f"/api/business/offers/{self.offer.pk}/action/"
        self.assertEqual(
            self.post(self.brand, path, {"action": "approve_terms", "terms_version": 1}).status_code,
            200,
        )
        self.offer.refresh_from_db()
        self.assertEqual(self.offer.status, "SELECTED")
        self.assertTrue(
            Notification.objects.filter(
                user=self.creator_user,
                target=f"offer:{self.offer.pk}",
                text__contains="승인",
            ).exists()
        )
        self.assertEqual(self.respond("approve_terms", terms_version=1).status_code, 200)
        self.offer.refresh_from_db()
        self.assertEqual(self.offer.status, "CONFIRMED")
        self.assertTrue(
            Notification.objects.filter(
                user=self.brand_user,
                target=f"offer:{self.offer.pk}",
                text__contains="확정",
            ).exists()
        )

    def test_mutual_contact_consent_notifies_peer(self):
        self.prepare_selected()
        path = f"/api/business/offers/{self.offer.pk}/action/"
        self.post(self.brand, path, {"action": "contact", "consent": True})
        self.assertFalse(
            Notification.objects.filter(
                user=self.creator_user, text__contains="공유됩니다"
            ).exists()
        )
        self.respond("contact", consent=True)
        self.assertTrue(
            Notification.objects.filter(
                user=self.brand_user,
                target=f"offer:{self.offer.pk}",
                text__contains="공유됩니다",
            ).exists()
        )

    def test_notification_url_points_to_console_deep_link(self):
        offer_target = Notification(user=self.creator_user, surface="creator", target=f"offer:{self.offer.pk}")
        self.assertIn(f"?tab=workspace&thread=offer:{self.offer.pk}", notification_url(offer_target))
        campaign_target = Notification(user=self.brand_user, surface="business", target=f"campaign:{self.campaign.pk}")
        self.assertIn(f"?tab=requests&request={self.campaign.pk}", notification_url(campaign_target))
        business_profile = Notification(user=self.brand_user, surface="business", target="profile")
        self.assertTrue(notification_url(business_profile).endswith("?tab=company"))
        creator_profile = Notification(user=self.creator_user, surface="creator", target="profile")
        self.assertTrue(notification_url(creator_profile).endswith("?tab=channel&channelTab=profile"))
        settings_target = Notification(user=self.brand_user, surface="business", target="settings")
        self.assertTrue(notification_url(settings_target).endswith("?tab=settings"))
        bare = Notification(user=self.brand_user, surface="business", target="")
        self.assertTrue(notification_url(bare).endswith("/"))

    @override_settings(MATCHING_EMAIL_ENABLED=True, EMAIL_HOST="smtp.example.com")
    def test_notification_email_contains_deep_link(self):
        Notification.objects.create(
            user=self.creator_user,
            surface="creator",
            text="검증 안내",
            target=f"offer:{self.offer.pk}",
        )
        dispatch_emails()
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn(f"?tab=workspace&thread=offer:{self.offer.pk}", mail.outbox[0].body)
        self.assertNotIn("검증 안내", mail.outbox[0].body)

    def test_notifications_page_with_cursor_and_unread_count(self):
        for index in range(35):
            Notification.objects.create(
                user=self.creator_user, surface="creator", text=f"검증 안내 {index}"
            )
        first = self.creator.get("/api/matching/notifications/").json()
        self.assertEqual(len(first["notifications"]), 30)
        self.assertTrue(first["has_more"])
        self.assertEqual(first["unread_count"], 35)
        first_ids = [item["id"] for item in first["notifications"]]
        self.assertEqual(first_ids, sorted(first_ids, reverse=True))
        second = self.creator.get(
            f"/api/matching/notifications/?before={first_ids[-1]}"
        ).json()
        self.assertEqual(len(second["notifications"]), 5)
        self.assertFalse(second["has_more"])
        self.assertEqual(second["unread_count"], 35)
        second_ids = [item["id"] for item in second["notifications"]]
        self.assertTrue(all(item < first_ids[-1] for item in second_ids))
        self.assertEqual(len(set(first_ids) & set(second_ids)), 0)
        Notification.objects.filter(user=self.creator_user).update(read_at=timezone.now())
        third = self.creator.get("/api/matching/notifications/").json()
        self.assertEqual(third["unread_count"], 0)

    def test_notifications_invalid_cursor_is_rejected(self):
        response = self.creator.get("/api/matching/notifications/?before=abc")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "VALIDATION_ERROR")
        response = self.creator.get("/api/matching/notifications/?after=abc")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "VALIDATION_ERROR")

    def test_notifications_after_catchup(self):
        for index in range(3):
            Notification.objects.create(
                user=self.creator_user, surface="creator", text=f"알림 {index}"
            )
        first = self.creator.get("/api/matching/notifications/").json()
        ids = [item["id"] for item in first["notifications"]]
        catchup = self.creator.get(f"/api/matching/notifications/?after={ids[-1]}").json()
        self.assertEqual(
            [item["id"] for item in catchup["notifications"]], sorted(ids[0:2])
        )
        self.assertFalse(catchup["has_more"])
        self.assertEqual(catchup["unread_count"], 3)
        empty = self.creator.get(f"/api/matching/notifications/?after={ids[0]}").json()
        self.assertEqual(empty["notifications"], [])
        self.assertFalse(empty["has_more"])

    def test_expired_offer_cannot_be_accepted(self):
        publish_offer(self.offer.pk, self.brand_user)
        self.offer.refresh_from_db()
        self.offer.expires_at = timezone.now() - timedelta(minutes=1)
        self.offer.save()
        self.assertEqual(self.respond().status_code, 400)
        housekeeping()
        self.offer.refresh_from_db()
        self.assertEqual(self.offer.status, "EXPIRED")

    def test_admin_validates_new_offer_before_publication(self):
        self.offer.delete()
        form_class = modelform_factory(
            MatchOffer,
            form=OfferAdminForm,
            fields=[
                "campaign",
                "channel",
                "proposed_fee_min",
                "proposed_fee_max",
                "expires_at",
                "operator_note",
                "final_terms",
            ],
        )
        form = form_class(
            {
                "campaign": self.campaign.pk,
                "channel": self.channel.pk,
                "proposed_fee_min": 1000000, "proposed_fee_max": 1000000,
                "expires_at": (timezone.now() + timedelta(days=1)).isoformat(),
            }
        )
        self.assertTrue(form.is_valid(), form.errors)

    @override_settings(MATCHING_EMAIL_ENABLED=True, EMAIL_HOST="synthetic-smtp")
    @patch("django.core.mail.send_mail", return_value=1)
    def test_email_opt_out_and_generic_message(self, send):
        Notification.objects.create(
            user=self.brand_user, surface="business", text="민감한 합성 브랜드 정보"
        )
        dispatch_notifications()
        self.assertEqual(send.call_count, 1)
        self.assertNotIn("민감한 합성 브랜드 정보", send.call_args.args[1])
        ContactPreference.objects.filter(user=self.brand_user).update(email_enabled=False)
        notification = Notification.objects.create(
            user=self.brand_user, surface="business", text="검증 알림"
        )
        dispatch_notifications()
        notification.refresh_from_db()
        self.assertEqual(notification.email_status, "SKIPPED")

    @override_settings(MATCHING_EMAIL_ENABLED=True, EMAIL_HOST="synthetic-smtp")
    @patch("django.core.mail.send_mail", side_effect=ValueError("synthetic-secret-error"))
    def test_email_failure_is_retried_without_exception_text(self, send):
        notification = Notification.objects.create(
            user=self.brand_user, surface="business", text="검증 알림"
        )
        dispatch_notifications()
        notification.refresh_from_db()
        self.assertEqual(notification.email_status, "PENDING")
        self.assertEqual(notification.email_attempts, 1)
        self.assertGreater(notification.next_email_at, timezone.now())
