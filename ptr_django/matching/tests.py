"""합성 데이터와 모의 외부 응답으로 인증·공유·조건 확정의 경계를 검증한다."""

import base64
import json
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.forms import modelform_factory
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from creators.models import Channel, CreatorProfile, MetricSnapshot

from .admin import OfferAdminForm
from .models import (
    BusinessAccount,
    Campaign,
    CollaborationProfile,
    ContactPreference,
    CorporateEmailChallenge,
    MatchOffer,
    Notification,
    VerificationDocument,
)
from .services import (
    corporate_domain,
    dispatch_emails,
    dispatch_notifications,
    housekeeping,
    notification_url,
    publish_offer,
)

KEY = base64.urlsafe_b64encode(b"test" * 8).decode()
CAMPAIGN = {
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
}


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
            name="검증기업",
            website="https://brand.example.com",
            representative="검증 담당자",
            login_email="manager@brand.example.com",
            status="EMAIL_CONFIRMED",
            consented_at=timezone.now(),
        )
        CreatorProfile.objects.create(user=self.creator_user, consented_at=timezone.now())
        self.channel = Channel.objects.create(
            user=self.creator_user,
            youtube_id="synthetic-matching-channel",
            metadata={"title": "검증 채널"},
            next_sync_at=timezone.now() + timedelta(days=100),
        )
        CollaborationProfile.objects.create(
            channel=self.channel,
            available=True,
            categories="생활",
            formats="롱폼",
            availability="검증 일정",
            consented_at=timezone.now(),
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
            proposed_fee=1000000,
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
                "creator_fee": 1000000,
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
            self.creator.get("/api/matching/campaigns/"),
            self.creator.get(f"/api/matching/campaigns/{self.campaign.pk}/"),
            self.creator.get("/api/matching/offers/"),
            self.creator.get(f"/api/matching/channels/{self.channel.pk}/profile/"),
            self.post(
                self.creator,
                f"/api/matching/channels/{self.channel.pk}/profile/save/",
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
        self.assertEqual(self.creator.get("/api/matching/campaigns/").status_code, 200)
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
        self.assertEqual(
            client.post("/api/business/auth/kakao/start/", {"consent": "yes"}).status_code, 403
        )
        me = client.get("/api/business/auth/me/")
        self.assertIn("porturun_business_csrf", me.cookies)
        response = client.post(
            "/api/business/auth/kakao/start/",
            {"consent": "yes", "csrfmiddlewaretoken": me.json()["csrf_token"]},
            HTTP_ORIGIN="http://localhost:3200",
        )
        self.assertEqual(response.status_code, 302)

    @override_settings(MATCHING_EMAIL_ENABLED=True, EMAIL_HOST="synthetic-smtp")
    @patch("matching.views.send_mail", return_value=1)
    def test_same_login_email_still_requires_company_mail_proof(self, send):
        response = self.post(
            self.brand, "/api/business/verification/email/", {"email": "manager@brand.example.com"}
        )
        self.assertFalse(response.json()["verified"])
        self.assertTrue(CorporateEmailChallenge.objects.exists())
        send.assert_called_once()
        for email, site in [
            ("manager@gmail.com", "https://gmail.com"),
            ("a@other.example.com", "https://brand.example.com"),
            ("a@brand.example.com", "https://brand.example.com.attacker.invalid"),
        ]:
            with self.assertRaises(ValidationError):
                corporate_domain(email, site)

    @override_settings(MATCHING_EMAIL_ENABLED=True, EMAIL_HOST="synthetic-smtp")
    @patch("matching.views.send_mail", return_value=1)
    def test_email_challenge_owner_expiry_replay_and_no_token_in_url(self, send):
        with patch("matching.views.secrets.token_urlsafe", return_value="synthetic-email-proof"):
            response = self.post(
                self.brand,
                "/api/business/verification/email/",
                {"email": "other@brand.example.com"},
            )
        self.assertEqual(response.status_code, 200)
        self.assertIn("#synthetic-email-proof", send.call_args.args[1])
        challenge = CorporateEmailChallenge.objects.get()
        self.assertNotIn("synthetic-email-proof", challenge.token_hash)
        self.assertEqual(
            self.post(
                self.brand, "/api/business/verification/email/confirm/", {"token": "wrong"}
            ).status_code,
            400,
        )
        self.assertEqual(
            self.post(
                self.brand,
                "/api/business/verification/email/confirm/",
                {"token": "synthetic-email-proof"},
            ).status_code,
            200,
        )
        self.assertEqual(
            self.post(
                self.brand,
                "/api/business/verification/email/confirm/",
                {"token": "synthetic-email-proof"},
            ).status_code,
            400,
        )

    def test_unconfigured_email_is_not_reported_sent(self):
        response = self.post(
            self.brand, "/api/business/verification/email/", {"email": "other@brand.example.com"}
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(CorporateEmailChallenge.objects.exists())

    def test_document_is_private_and_requires_valid_type(self):
        response = self.brand.post(
            "/api/business/verification/documents/",
            {
                "document": SimpleUploadedFile(
                    "private-original-name.pdf",
                    b"%PDF-1.4\nsynthetic",
                    content_type="application/pdf",
                ),
            },
        )
        self.assertEqual(response.status_code, 201)
        document = VerificationDocument.objects.get()
        self.assertEqual(document.filename, "기업인증자료.pdf")
        self.business.refresh_from_db()
        self.assertEqual(self.business.status, "IN_REVIEW")
        self.assertEqual(
            self.brand.get(reverse("admin:matching_document", args=[document.pk])).status_code, 302
        )
        response = self.brand.post(
            "/api/business/verification/documents/",
            {"document": SimpleUploadedFile("fake.pdf", b"<script>bad</script>")},
        )
        self.assertEqual(response.status_code, 400)
        response = self.brand.post(
            "/api/business/verification/documents/",
            {"document": SimpleUploadedFile("test.pdf", b"%PDF-test")},
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(VerificationDocument.objects.count(), 2)

    def test_document_cleanup_preserves_pending_reviews(self):
        doc = VerificationDocument.objects.create(
            business=self.business,
            filename="자료.pdf",
            content_type="application/pdf",
            content=b"%PDF-test",
        )
        self.business.status = "IN_REVIEW"
        self.business.reviewed_at = timezone.now() - timedelta(days=31)
        self.business.save()
        housekeeping()
        self.assertTrue(VerificationDocument.objects.filter(pk=doc.pk).exists())
        self.business.status = "REVIEW_APPROVED"
        self.business.save()
        housekeeping()
        self.assertFalse(VerificationDocument.objects.filter(pk=doc.pk).exists())

    def test_unverified_can_save_draft_but_cannot_submit(self):
        self.business.status = "UNVERIFIED"
        self.business.save()
        self.assertEqual(
            self.post(self.brand, "/api/business/campaigns/save/", CAMPAIGN).status_code, 201
        )
        self.assertEqual(
            self.post(
                self.brand, "/api/business/campaigns/save/", {**CAMPAIGN, "submit": True}
            ).status_code,
            400,
        )
        self.assertEqual(Campaign.objects.filter(status="DRAFT").count(), 1)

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

    def test_collaboration_requires_selected_conditions_and_fee_range(self):
        path = f"/api/matching/channels/{self.channel.pk}/profile/save/"
        self.assertEqual(self.post(self.creator, path, {"available": True}).status_code, 400)
        payload = {
            "available": True,
            "categories": "테크·가전·IT",
            "excluded_categories": "금융·재테크",
            "formats": "롱폼 영상 PPL, Shorts",
            "minimum_fee": 1000000,
            "maximum_fee": 500000,
            "availability": "제안별 협의",
        }
        self.assertEqual(self.post(self.creator, path, payload).status_code, 400)
        payload["maximum_fee"] = 3000000
        self.assertEqual(self.post(self.creator, path, payload).status_code, 200)
        profile = CollaborationProfile.objects.get(channel=self.channel)
        self.assertEqual(profile.formats, "롱폼 영상 PPL, Shorts")
        self.assertEqual(profile.categories, "테크·가전·IT")
        self.assertIsNotNone(profile.consented_at)
        self.assertEqual(
            self.post(
                self.creator, path, {**payload, "categories": "목록에 없는 업종"}
            ).status_code,
            400,
        )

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
                "proposed_fee",
                "expires_at",
                "operator_note",
                "final_terms",
            ],
        )
        form = form_class(
            {
                "campaign": self.campaign.pk,
                "channel": self.channel.pk,
                "proposed_fee": 1000000,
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
