import json
import uuid
from datetime import timedelta
from unittest.mock import patch

from django.core.cache import cache
from django.db import connection
from django.http import QueryDict
from django.test import Client, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from creators.discovery_metrics import collect_discovery
from creators.models import Channel, DiscoveryMetric, MetricSnapshot, OAuthGrant, SyncJob, Video
from matching.directory_services import ensure_business_advertiser
from matching.models import CollaborationPrice, CollaborationProfile, InquiryThread, MatchOffer
from matching.paid_discovery import candidate_page
from matching.views import offer_data

from .models import ChannelAccess, CreditEntry, PaymentOrder, WebhookNotice
from .services import apply_payment, process_refund, reserve_refund
from .tests import SETTINGS, fund, make_channel, payment, quote, setup_account
from .unlocks import confirm_quote


@override_settings(**SETTINGS)
class BoundaryTests(TestCase):
    def setUp(self):
        setup_account(self)

    def post(self, path, data):
        return self.client.post(path, json.dumps(data), content_type="application/json")

    def test_new_contacts_locked_existing_and_received_free(self):
        path = "/api/business/inquiries/start/"
        data = {"channel_id": str(self.channel.pk), "ppl_type": "PLANNED", "text": "첫 문의", "client_key": str(uuid.uuid4())}
        denied = self.post(path, data)
        self.assertEqual(denied.status_code, 403, denied.content)
        self.assertEqual(denied.json()["error"], "CHANNEL_LOCKED")
        fund(self, 1)
        confirm_quote(self.business, self.user, quote(self).pk)
        sent = self.post(path, data)
        self.assertEqual(sent.status_code, 201, sent.content)
        InquiryThread.objects.filter(channel=self.channel).update(replied_at=timezone.now())
        ChannelAccess.objects.filter(channel=self.channel).update(expires_at=timezone.now())
        self.assertEqual(self.post(path, data).status_code, 200)
        continued = self.post(path, {**data, "text": "기존 대화", "client_key": str(uuid.uuid4())})
        self.assertEqual(continued.status_code, 201, continued.content)
        other = make_channel(self.creator, "받은 문의")
        advertiser = ensure_business_advertiser(self.business)
        InquiryThread.objects.create(advertiser=advertiser, channel=other, started_by=self.creator,
            replied_at=timezone.now(), expires_at=timezone.now() + timedelta(days=1))
        response = self.post(path, {**data, "channel_id": str(other.pk), "client_key": str(uuid.uuid4())})
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(CreditEntry.objects.filter(kind="UNLOCK").count(), 1)

    def test_proposal_reports_are_masked_for_legacy_sharing_and_expiry(self):
        advertiser = ensure_business_advertiser(self.business)
        offer = MatchOffer.objects.create(advertiser=advertiser, channel=self.channel, status="SENT",
            source="BUSINESS_SOURCED", share_consented_at=timezone.now(), shared_fields=["summary", "audience"])
        MetricSnapshot.objects.create(channel=self.channel, report="summary", period=28,
            collected_at=timezone.now(), payload={"status": "AVAILABLE", "rows": [{"views": 123456789}]})
        self.assertEqual(offer_data(offer, "business", self.user)["reports"], {})
        fund(self, 1)
        confirm_quote(self.business, self.user, quote(self).pk)
        self.assertTrue(offer_data(offer, "business", self.user)["reports"])
        ChannelAccess.objects.filter(channel=self.channel).update(expires_at=timezone.now())
        self.assertEqual(offer_data(offer, "business", self.user)["reports"], {})

    def test_csrf_cross_account_quotes_and_untrusted_webhook(self):
        fund(self, 1)
        q = quote(self)
        strict = Client(enforce_csrf_checks=True, HTTP_HOST="localhost:3200")
        strict.force_login(self.user)
        strict.cookies["porturun_business_session"] = strict.cookies["porturun_influencer_session"].value
        self.assertEqual(strict.post(f"/api/business/credits/unlock-quotes/{q.pk}/confirm/", "{}", content_type="application/json").status_code, 302)
        self.wallet.refresh_from_db()
        self.assertEqual(self.wallet.balance, 1)
        other = Client(HTTP_HOST="localhost:3200")
        other.force_login(self.creator)
        other.cookies["porturun_business_session"] = other.cookies["porturun_influencer_session"].value
        from matching.models import BusinessAccount
        BusinessAccount.objects.create(user=self.creator, status="REVIEW_APPROVED")
        self.assertEqual(other.post(f"/api/business/credits/unlock-quotes/{q.pk}/confirm/", "{}", content_type="application/json").status_code, 404)
        order = fund(self, 1)
        payload = {"eventType": "PAYMENT_STATUS_CHANGED", "data": payment(order)}
        for _ in range(2):
            self.assertEqual(self.post("/api/payments/toss/webhook/", payload).status_code, 200)
        self.assertEqual(WebhookNotice.objects.count(), 1)
        self.assertEqual(CreditEntry.objects.filter(kind="TOPUP").count(), 2)

    def test_refund_timeout_recovery_preserves_reservation(self):
        from . import toss
        order = fund(self, 10)
        refund = reserve_refund(self.business, order.pk, {"quantity": 3, "client_key": str(uuid.uuid4())})
        with patch("billing.toss.lookup", side_effect=toss.ProviderFailure("PROVIDER_TIMEOUT", True)):
            process_refund(refund.pk)
        self.wallet.refresh_from_db()
        self.assertEqual((self.wallet.balance, self.wallet.reserved), (7, 3))
        with patch("billing.toss.lookup", return_value=payment(order, 3000)), patch("billing.toss.cancel") as cancel:
            result = process_refund(refund.pk)
        self.assertEqual(result.status, "DONE")
        cancel.assert_not_called()

    def test_official_type_and_same_video_demographics_without_duration_guess(self):
        now = timezone.now()
        grant = OAuthGrant.objects.create(user=self.creator, active=True, expires_at=now + timedelta(hours=1))
        self.channel.grant = grant
        self.channel.save(update_fields=["grant"])
        job = SyncJob.objects.create(channel=self.channel, status="RUNNING", run_at=now, lease_token=uuid.uuid4(), lease_until=now + timedelta(minutes=10))
        for ident, views, duration in [("short", 1000, "PT10M"), ("vod", 2000, "PT10S"), ("unknown", 9999999, "PT20S")]:
            Video.objects.create(channel=self.channel, youtube_id=ident, fetched_at=now,
                metadata={"view_count": str(views), "duration": duration, "published_at": now.isoformat()})
        def response(*args, **kwargs):
            if kwargs["dimensions"] == "video,creatorContentType":
                return {"columnHeaders": [{"name": "video"}, {"name": "creatorContentType"}], "rows": [["short", "SHORTS"], ["vod", "VIDEO_ON_DEMAND"]]}
            self.assertIn(kwargs["filters"], ["video==short", "video==vod"])
            return {"columnHeaders": [{"name": "ageGroup"}, {"name": "gender"}, {"name": "viewerPercentage"}], "rows": [["age18-24", "female", 100]]}
        with patch("creators.discovery_metrics.google.analytics", side_effect=response) as api:
            collect_discovery(job, 0, "synthetic-token", now.date())
        self.assertEqual(api.call_count, 3)
        self.assertEqual(self.channel.discovery_metrics.get(content_type="SHORTS").view_sum, 1000)
        self.assertEqual(self.channel.discovery_metrics.get(content_type="VIDEO_ON_DEMAND").view_sum, 2000)
        self.assertEqual(self.channel.videos.get(youtube_id="unknown").metadata["content_type"], "UNSPECIFIED")

    def test_unconfirmed_cancel_keeps_hold_until_provider_done(self):
        order = fund(self, 10)
        refund = reserve_refund(self.business, order.pk, {"quantity": 3, "client_key": str(uuid.uuid4())})
        unconfirmed = payment(order, 3000)
        unconfirmed["cancels"][0]["cancelStatus"] = "IN_PROGRESS"
        with patch("billing.toss.lookup", return_value=payment(order)), patch("billing.toss.cancel", return_value=unconfirmed):
            self.assertEqual(process_refund(refund.pk).status, "PENDING")
        apply_payment(order.pk, unconfirmed)
        self.wallet.refresh_from_db()
        self.assertEqual((self.wallet.balance, self.wallet.reserved), (7, 3))
        self.assertFalse(self.wallet.review_required)
        self.assertFalse(CreditEntry.objects.filter(kind="REFUND_DONE").exists())
        with patch("billing.toss.lookup", return_value=payment(order, 3000)), patch("billing.toss.cancel") as cancel:
            self.assertEqual(process_refund(refund.pk).status, "DONE")
        cancel.assert_not_called()
        self.wallet.refresh_from_db()
        self.assertEqual((self.wallet.balance, self.wallet.reserved), (7, 0))

    def test_zero_view_unpriced_stale_revoked_data_and_page_boundaries(self):
        self.channel.discovery_metrics.update(view_sum=0)
        rows, total, _ = candidate_page(self.user, QueryDict())
        self.assertEqual((rows[0]._cpv, rows[0]._view_sum), (None, 0))
        self.channel.collaboration.prices.all().delete()
        rows, total, _ = candidate_page(self.user, QueryDict())
        self.assertEqual(total, 1)
        self.assertIsNone(rows[0].amount)
        self.assertEqual(candidate_page(self.user, QueryDict("fee_min=1"))[1], 0)
        other = make_channel(self.creator, "정상")
        rows, total, _ = candidate_page(self.user, QueryDict(), limit=1, offset=1)
        self.assertEqual(rows[0].profile.channel_id, self.channel.pk)
        other.collaboration.analytics_consent_version = ""
        other.collaboration.save(update_fields=["analytics_consent_version"])
        self.assertIsNone(candidate_page(self.user, QueryDict(), channel_ids=[other.pk])[0][0]._view_sum)

    def test_precision_probe_account_and_ip_rate_limits(self):
        with override_settings(DISCOVERY_REPEAT_RATE=2):
            for value in [10, 20]:
                self.assertEqual(self.client.get(f"/api/business/creator-channels/?cpv_max={value}").status_code, 200)
            self.assertEqual(self.client.get("/api/business/creator-channels/?cpv_max=30").status_code, 429)

    def test_bulk_quote_precision_probes_use_same_rate_limit(self):
        with override_settings(DISCOVERY_REPEAT_RATE=2):
            for value in [10, 20]:
                response = self.post("/api/business/credits/unlock-quotes/", {"mode": "all",
                    "filters": {"cpv_max": str(value)}, "client_key": str(uuid.uuid4())})
                self.assertEqual(response.status_code, 201, response.content)
            response = self.post("/api/business/credits/unlock-quotes/", {"mode": "all",
                "filters": {"cpv_max": "30"}, "client_key": str(uuid.uuid4())})
            self.assertEqual(response.status_code, 429)

    def test_single_quote_does_not_bypass_price_filters(self):
        response = self.post("/api/business/credits/unlock-quotes/", {"mode": "single",
            "channel_ids": [str(self.channel.pk)], "filters": {"fee_max": "1"},
            "client_key": str(uuid.uuid4())})
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(response.json()["error"], "VALIDATION_ERROR")

    def test_missing_target_cells_and_wallet_audit(self):
        from .audit import audit_wallet
        metric = self.channel.discovery_metrics.get(content_type="VIDEO_ON_DEMAND")
        metric.audience.filter(age_group="age25-34", gender="male").delete()
        rows, _, _ = candidate_page(self.user, QueryDict("age=age25-34"))
        self.assertIsNone(rows[0]._target_share)
        rows, _, _ = candidate_page(self.user, QueryDict("age=age25-34&gender=female"))
        self.assertIsNotNone(rows[0]._target_share)
        order = fund(self, 2)
        self.assertEqual(audit_wallet(self.wallet.pk), [])
        PaymentOrder.objects.filter(pk=order.pk).update(remaining=1)
        self.assertIn("LOT_BALANCE", audit_wallet(self.wallet.pk))
        self.wallet.refresh_from_db()
        self.assertTrue(self.wallet.review_required)


@override_settings(**SETTINGS)
class ScaleTests(TestCase):
    def test_ten_thousand_channels_no_candidate_cutoff_or_n_plus_one(self):
        setup_account(self)
        now = timezone.now()
        channels = Channel.objects.bulk_create([Channel(user=self.creator, youtube_id=uuid.uuid4().hex,
            status="CONNECTED", data_generation=0, next_sync_at=now,
            metadata={"title": f"규모 검증 {i}", "subscriber_count": "10000"}) for i in range(9999)])
        profiles = CollaborationProfile.objects.bulk_create([CollaborationProfile(channel=c,
            consented_at=now, onboarded_at=now, analytics_consent_version="discovery-v2", analytics_consented_at=now) for c in channels])
        CollaborationPrice.objects.bulk_create([CollaborationPrice(profile=p, ppl_type="PLANNED", amount=100000) for p in profiles])
        DiscoveryMetric.objects.bulk_create([DiscoveryMetric(channel=c, content_type="VIDEO_ON_DEMAND",
            view_sum=20000, sample_count=2, collected_at=now, generation=0) for c in channels])
        CollaborationProfile.objects.all().update(updated_at=now)
        ensure_business_advertiser(self.business)
        cache.clear()
        self.client.get("/api/business/creator-channels/?limit=1")
        with CaptureQueriesContext(connection) as one:
            self.client.get("/api/business/creator-channels/?limit=1")
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get("/api/business/creator-channels/?limit=20")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["total"], 10000)
        self.assertLessEqual(len(queries), len(one) + 2)
        end = self.client.get("/api/business/creator-channels/?limit=20&offset=9980").json()
        self.assertEqual(len(end["creators"]), 20)
        first_ids = {row["channel_id"] for row in response.json()["creators"]}
        self.assertFalse(first_ids.intersection(row["channel_id"] for row in end["creators"]))
        all_quote = quote(self, mode="all")
        self.assertEqual(len(all_quote.selection), 10000)
        self.assertEqual(all_quote.required_credits, 10000)
        top = quote(self, mode="top100")
        self.assertEqual(len(top.selection), 100)
        for _ in range(10):
            fund(self, 1000)
        with CaptureQueriesContext(connection) as unlock_queries:
            unlocked = confirm_quote(self.business, self.user, all_quote.pk)
        self.assertLess(len(unlock_queries), 100)
        self.assertEqual(unlocked["charged_credits"], 10000)
        self.assertEqual(unlocked["balance"], 0)
        self.assertEqual(ChannelAccess.objects.count(), 10000)
