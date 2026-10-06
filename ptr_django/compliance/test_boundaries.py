import json
import time
import uuid
from csv import DictReader
from datetime import timedelta
from importlib import import_module
from io import StringIO
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.management import call_command
from django.db import DatabaseError, transaction
from django.test import Client, RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from billing import toss
from billing.services import apply_payment, create_order
from billing.tests import SETTINGS, payment, setup_account
from config import analytics
from config.admin_test_utils import force_admin_login
from creators.models import MetricSnapshot, OAuthAttempt
from matching.audience import report_payloads
from matching.models import MatchOffer, Message, Report, RoomFile
from matching.test_factories import advertiser_for

from .content import DOCUMENTS, POLICY_HASH
from .models import (
    AdvertisingRecord,
    BusinessVerification,
    LegalAcceptance,
    ReleaseApproval,
    SettlementRecord,
    SharingGrant,
    SupportCase,
)
from .retention import archive_advertising, purge_expired, withdraw_privacy
from .services import PROCESSOR_FIELDS, analytics_allowed, legal_state, save_acceptances
from .test_factories import legal_payload, purchase_payload, share, youtube_payload


@override_settings(**SETTINGS)
class ComplianceBoundaryTests(TestCase):
    def setUp(self):
        setup_account(self)

    def creator_client(self, csrf=False):
        browser = Client(HTTP_HOST="localhost:3100", enforce_csrf_checks=csrf)
        browser.force_login(self.creator)
        return browser

    def test_acceptance_post_requires_csrf_in_both_roles(self):
        for user, host, cookie in (
            (self.creator, "localhost:3100", "porturun_influencer_session"),
            (self.user, "localhost:3200", "porturun_business_session"),
        ):
            browser = Client(HTTP_HOST=host, enforce_csrf_checks=True)
            browser.force_login(user)
            browser.cookies[cookie] = browser.cookies["porturun_influencer_session"].value
            response = browser.post(
                "/api/account/legal-acceptances/",
                json.dumps({"documents": legal_payload()}),
                content_type="application/json",
                HTTP_X_CSRFTOKEN="invalid",
            )
            self.assertEqual(response.status_code, 403)

    def test_sharing_read_and_write_are_owner_only_and_bad_recipient_is_rejected(self):
        browser = self.creator_client()
        endpoint = f"/api/account/data-sharing/{self.channel.pk}/"
        self.assertEqual(self.client.get(endpoint).status_code, 404)
        self.assertEqual(
            self.client.post(
                endpoint, json.dumps({"revoke": True}), content_type="application/json"
            ).status_code,
            404,
        )
        doc = DOCUMENTS["privacy"]
        response = browser.post(
            endpoint,
            json.dumps(
                {
                    "accepted": True,
                    "version": doc["version"],
                    "hash": doc["hash"],
                    "scopes": ["summary"],
                    "recipients": ["not-a-uuid"],
                    "days": 1,
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertTrue(browser.get(endpoint).json()["grants"])
        browser.post(endpoint, json.dumps({"revoke": True}), content_type="application/json")
        self.assertEqual(browser.get(endpoint).json()["grants"], [])

    def test_summary_only_grant_does_not_open_audience_or_countries(self):
        SharingGrant.objects.all().delete()
        share(self.channel, self.business, ["summary"])
        for report in ("summary", "demographics", "countries"):
            MetricSnapshot.objects.create(
                channel=self.channel,
                report=report,
                period=90,
                payload={"status": "AVAILABLE", "rows": [1]},
                collected_at=timezone.now(),
            )
        self.assertEqual(set(report_payloads(self.channel, user=self.user)), {"summary_90"})

    def test_youtube_start_requires_current_legal_and_specific_read_acknowledgement(self):
        browser = self.creator_client()
        with override_settings(
            GOOGLE_CLIENT_ID="isolated",
            GOOGLE_CLIENT_SECRET="isolated",
            YOUTUBE_TOKEN_ENCRYPTION_KEY=SETTINGS["PAYMENT_TOKEN_ENCRYPTION_KEY"],
        ):
            self.assertEqual(
                browser.post("/api/auth/youtube/start/", {"consent": "yes"}).status_code, 400
            )
            data = youtube_payload()
            data["privacy_hash"] = "0" * 64
            self.assertEqual(browser.post("/api/auth/youtube/start/", data).status_code, 400)
            self.assertEqual(OAuthAttempt.objects.count(), 0)
            response = browser.post("/api/auth/youtube/start/", youtube_payload())
            self.assertEqual(response.status_code, 302)
            self.assertTrue(
                LegalAcceptance.objects.filter(
                    user=self.creator, document="youtube", accepted=True
                ).exists()
            )
            save_acceptances(self.creator, {"age": {**legal_payload()["age"], "accepted": False}})
            blocked = browser.post(
                "/api/auth/youtube/start/", youtube_payload(), HTTP_ACCEPT="application/json"
            )
            self.assertEqual(blocked.status_code, 403)
            self.assertEqual(blocked.json()["error"], "SIGNUP_REQUIRED")
            self.assertIn(
                "/signup/complete", browser.post("/api/auth/youtube/start/", youtube_payload()).url
            )

    def test_positive_analytics_needs_inventory_approval_and_live_consent_and_withdraws_immediately(
        self,
    ):
        doc = DOCUMENTS["analytics"]
        value = {"analytics": {"version": doc["version"], "hash": doc["hash"], "accepted": True}}
        processor = {key: "isolated synthetic" for key in PROCESSOR_FIELDS}
        processor["name"] = "PostHog"
        save_acceptances(self.user, value)
        ReleaseApproval.objects.create(
            kind="PRIVACY",
            decision="SATISFIED",
            policy_hash=POLICY_HASH,
            evidence_reference="isolated-proof",
            scope="synthetic inventory",
            approved_at=timezone.now(),
            reviewed_by=self.user,
        )
        with (
            override_settings(PRODUCT_ANALYTICS_ENABLED=True),
            patch.dict("compliance.services.CONTENT", {"processors": [processor]}),
            patch.object(analytics, "_client") as fake,
        ):
            request = RequestFactory().get("/api/x/", HTTP_HOST="localhost:3200")
            request.user = self.user
            self.assertTrue(analytics_allowed(self.user))
            self.assertTrue(legal_state(self.user)["analytics_allowed"])
            self.assertTrue(
                analytics.capture_event(
                    request, "offer_action", {"offer_id": uuid.uuid4(), "action": "interest"}
                )
            )
            self.assertFalse(
                analytics.capture_event(request, "offer_action", distinct_id="another-subject")
            )
            fake.capture.reset_mock()
            save_acceptances(self.user, {"analytics": {**value["analytics"], "accepted": False}})
            self.assertFalse(analytics.capture_event(request, "offer_action"))
            fake.capture.assert_not_called()

    def test_event_scrubber_drops_pii_free_input_sequential_id_and_nonfinite_numbers(self):
        output = analytics.safe_properties(
            {
                "email": "private@example.test",
                "text": "private message",
                "offer_id": 123,
                "token": "private-key",
                "action": "interest",
                "amount": 1000,
                "ratio": float("inf"),
            }
        )
        self.assertEqual(output, {"action": "interest", "amount": 1000})

    def test_document_evidence_cannot_be_overwritten_and_retains_public_revision(self):
        archive_advertising()
        row = LegalAcceptance.objects.filter(user=self.user, document="terms").first()
        with self.assertRaises(DatabaseError), transaction.atomic():
            LegalAcceptance.objects.filter(pk=row.pk).update(accepted=False)
        payload = (
            Client(HTTP_HOST="localhost:3000")
            .get(f"/api/legal/documents/terms/{row.version}/")
            .json()
        )
        self.assertEqual(payload["hash"], row.content_hash)
        self.assertEqual(payload["sections"], DOCUMENTS["terms"]["sections"])

    def test_retention_separates_general_chat_contracts_and_open_dispute(self):
        offer = MatchOffer.objects.create(
            advertiser=advertiser_for(self.business),
            channel=self.channel,
            status="DECLINED",
            confirmed_at=timezone.now() - timedelta(days=401),
            final_terms="contract evidence",
            business_note="private business note",
        )
        MatchOffer.objects.filter(pk=offer.pk).update(
            closed_at=timezone.now() - timedelta(days=400)
        )
        message = Message.objects.create(
            offer=offer, author=self.creator, side="creator", text="private chat"
        )
        RoomFile.objects.create(
            offer=offer,
            uploader=self.creator,
            filename="private.txt",
            content=b"private",
            size=7,
            content_type="text/plain",
        )
        case = SupportCase.objects.create(
            user=self.creator, kind="DISPUTE", reason="open legal dispute", due_at=timezone.now()
        )
        purge_expired()
        self.assertTrue(Message.objects.filter(pk=message.pk).exists())
        case.status, case.resolved_at, case.retain_until = (
            "RESOLVED",
            timezone.now(),
            timezone.now() + timedelta(days=365 * 3 + 1),
        )
        case.save()
        purge_expired()
        self.assertFalse(Message.objects.filter(pk=message.pk).exists())
        self.assertFalse(RoomFile.objects.filter(offer=offer).exists())
        offer.refresh_from_db()
        self.assertEqual(offer.final_terms, "contract evidence")
        purge_expired(timezone.now() + timedelta(days=365 * 6))
        offer.refresh_from_db()
        self.assertEqual((offer.final_terms, offer.business_note), ("", ""))

    def test_pending_report_holds_chat_and_completed_report_expires_after_three_years(self):
        offer = MatchOffer.objects.create(
            advertiser=advertiser_for(self.business),
            channel=self.channel,
            status="DECLINED",
            closed_at=timezone.now() - timedelta(days=400),
            idea="unconfirmed private idea",
        )
        report = Report.objects.create(
            offer=offer,
            reporter=self.creator,
            reported_user=self.user,
            reason="ABUSE",
            detail="complaint evidence",
        )
        message = Message.objects.create(
            offer=offer, author=self.creator, side="creator", text="disputed chat"
        )
        purge_expired()
        self.assertTrue(Message.objects.filter(pk=message.pk).exists())
        report.status = Report.Status.ACTIONED
        report.save(update_fields=["status"])
        report.refresh_from_db()
        self.assertIsNotNone(report.legal_retention.resolved_at)
        purge_expired()
        self.assertFalse(Message.objects.filter(pk=message.pk).exists())
        offer.refresh_from_db()
        self.assertEqual(offer.idea, "")
        self.assertTrue(Report.objects.filter(pk=report.pk).exists())
        purge_expired(timezone.now() + timedelta(days=365 * 3 + 2))
        self.assertFalse(Report.objects.filter(pk=report.pk).exists())

    def test_replaced_advertising_is_retained_for_six_months_from_replacement(self):
        previous = AdvertisingRecord.objects.create(
            policy_hash="previous",
            public_content={},
            published_at=timezone.now() - timedelta(days=800),
            retain_until=timezone.now() - timedelta(days=600),
        )
        archive_advertising()
        purge_expired(timezone.now() + timedelta(days=60))
        self.assertTrue(AdvertisingRecord.objects.filter(pk=previous.pk).exists())
        purge_expired(timezone.now() + timedelta(days=185))
        self.assertFalse(AdvertisingRecord.objects.filter(pk=previous.pk).exists())

    def test_audit_command_checks_and_blocks_an_inconsistent_wallet(self):
        from django.core.management.base import CommandError

        from billing.models import Wallet

        call_command("billing_audit", stdout=StringIO())
        Wallet.objects.filter(pk=self.business.credit_wallet.pk).update(balance=1)
        with self.assertRaises(CommandError):
            call_command("billing_audit", stdout=StringIO())
        self.business.credit_wallet.refresh_from_db()
        self.assertTrue(self.business.credit_wallet.review_required)

    def test_withdrawal_keeps_withdrawal_proof_and_removes_ordinary_own_messages(self):
        doc = DOCUMENTS["analytics"]
        save_acceptances(
            self.creator,
            {"analytics": {"version": doc["version"], "hash": doc["hash"], "accepted": True}},
        )
        offer = MatchOffer.objects.create(
            advertiser=advertiser_for(self.business), channel=self.channel
        )
        message = Message.objects.create(
            offer=offer, author=self.creator, side="creator", text="ordinary chat"
        )
        withdraw_privacy(self.creator)
        self.assertFalse(Message.objects.filter(pk=message.pk).exists())
        self.assertEqual(
            LegalAcceptance.objects.filter(user=self.creator, document="analytics").count(), 2
        )
        self.assertFalse(legal_state(self.creator)["analytics_consent"])

    def test_verification_requires_mfa_authorization_and_two_stage_confirmation(self):
        proof = BusinessVerification.objects.get(business=self.business)
        BusinessVerification.objects.filter(pk=proof.pk).update(verified_at=None, identity_hash="")
        operator = get_user_model().objects.create_superuser(
            username="compliance-operator", email="", password="isolated-only-password"
        )
        endpoint = reverse("admin:compliance_businessverification_changelist")
        data = {
            "action": "verify_business",
            "_selected_action": str(proof.pk),
            "confirm_action": "verify_business",
            "operation_reason": "support",
        }
        browser = Client(HTTP_HOST="localhost:3000")
        browser.force_login(operator)
        self.assertEqual(browser.post(endpoint, data).status_code, 302)
        proof.refresh_from_db()
        self.assertIsNone(proof.verified_at)
        viewer = get_user_model().objects.create_user(username="compliance-viewer", is_staff=True)
        viewer.user_permissions.add(
            Permission.objects.get(
                codename="view_businessverification", content_type__app_label="compliance"
            )
        )
        force_admin_login(browser, viewer)
        browser.post(endpoint, data)
        proof.refresh_from_db()
        self.assertIsNone(proof.verified_at)
        force_admin_login(browser, operator)
        session = import_module(settings.SESSION_ENGINE).SessionStore(
            browser.cookies[settings.ADMIN_SESSION_COOKIE_NAME].value
        )
        session["admin_auth"]["started"] = time.time() - 301
        session["admin_auth"]["reauth"] = 0
        session.save()
        preview = {key: value for key, value in data.items() if key != "confirm_action"}
        self.assertEqual(browser.post(endpoint, preview).status_code, 200)
        proof.refresh_from_db()
        self.assertIsNone(proof.verified_at)
        self.assertEqual(browser.post(endpoint, data).status_code, 302)
        proof.refresh_from_db()
        self.assertEqual(proof.verified_by, operator)

    def test_cash_receipt_and_receipt_reject_external_or_credential_url(self):
        self.assertEqual(
            toss.safe_receipt_url(
                {"cashReceipt": {"receiptUrl": "https://receipt.tosspayments.com/cash"}}
            ),
            "https://receipt.tosspayments.com/cash",
        )
        for url in (
            "https://receipt.tosspayments.com.evil.test/",
            "http://receipt.tosspayments.com/",
            "https://private@receipt.tosspayments.com/",
        ):
            self.assertEqual(toss.safe_receipt_url({"receipt": {"url": url}}), "")

    def test_reconciliation_does_not_claim_missing_settlement_is_zero(self):
        order = create_order(
            self.business,
            {"quantity": 2, "client_key": str(uuid.uuid4()), "purchase": purchase_payload()},
        )
        apply_payment(order.pk, payment(order))
        output = StringIO()
        call_command("billing_reconciliation", stdout=output)
        self.assertNotIn("private", output.getvalue())
        row = list(DictReader(StringIO(output.getvalue())))[0]
        self.assertEqual((row["topup_krw"], row["unused_credits"]), ("2000", "2"))
        self.assertEqual(
            (row["fee_krw"], row["pg_settlement_krw"], row["bank_deposit_krw"]), ("", "", "")
        )
        SettlementRecord.objects.create(
            order=order,
            provider_reference="synthetic-settlement",
            fee=33,
            net_amount=1967,
            bank_amount=1967,
            settled_at=timezone.now(),
        )
        output = StringIO()
        call_command("billing_reconciliation", stdout=output)
        row = list(DictReader(StringIO(output.getvalue())))[0]
        self.assertEqual(
            (row["fee_krw"], row["pg_settlement_krw"], row["settlement_difference_krw"]),
            ("33", "1967", "0"),
        )
