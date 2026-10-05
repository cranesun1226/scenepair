import json
import uuid
from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from billing.audit import audit_wallet
from billing.models import ChannelAccess, CreditEntry
from billing.services import (
    apply_payment,
    create_order,
    finish_refund,
    process_refund,
    reserve_refund,
)
from billing.tests import SETTINGS, payment, quote, setup_account
from billing.unlocks import confirm_quote
from config import analytics
from matching.models import BusinessAccount
from matching.test_factories import advertiser_for

from .content import DOCUMENTS, POLICY_HASH
from .models import (
    BusinessVerification,
    FinancialIdentity,
    LegalAcceptance,
    ReleaseApproval,
    SharingGrant,
    SupplyPurchase,
    SupplyReturn,
    SupportCase,
)
from .retention import purge_expired, retain_identity
from .returns import complete_manual, prepare_manual, return_supply
from .services import business_verified, legal_state, save_acceptances, validate_acceptances
from .sharing import sharing_allowed
from .test_factories import legal_payload, purchase_payload, share


@override_settings(**SETTINGS)
class ComplianceTests(TestCase):
    def setUp(self):
        setup_account(self)

    def fund(self, qty=2):
        order = create_order(
            self.business,
            {"quantity": qty, "client_key": str(uuid.uuid4()), "purchase": purchase_payload()},
        )
        return apply_payment(order.pk, payment(order))

    def unlock(self):
        return confirm_quote(
            self.business, self.user, quote(self).pk, {"purchase": purchase_payload()}
        )

    def test_public_info_has_no_release_evidence(self):
        ReleaseApproval.objects.create(
            kind="PG",
            policy_hash=POLICY_HASH,
            evidence_reference="secret-contract",
            scope="synthetic",
            approved_at=timezone.now(),
            reviewed_by=self.user,
        )
        data = Client(HTTP_HOST="localhost:3000").get("/api/legal/").json()
        self.assertEqual(data["operator"]["registration_number"], "622-33-01831")
        self.assertEqual(data["product"]["credit_price"], 1000)
        self.assertNotIn("secret-contract", json.dumps(data))

    def test_age_and_exact_document_version_required(self):
        for payload in (
            {},
            {**legal_payload(), "age": {**legal_payload()["age"], "accepted": False}},
            {**legal_payload(), "terms": {**legal_payload()["terms"], "version": "old"}},
        ):
            with self.assertRaises(ValidationError):
                validate_acceptances(payload, ("terms", "age"))
        values = legal_payload()
        values["terms"]["hash"] = "0" * 64
        with self.assertRaises(ValidationError):
            save_acceptances(self.user, values)
        before = LegalAcceptance.objects.filter(user=self.user).count()
        save_acceptances(self.user, legal_payload())
        self.assertEqual(LegalAcceptance.objects.filter(user=self.user).count(), before)

    def test_legacy_approval_is_not_business_verification(self):
        order = self.fund()
        BusinessVerification.objects.filter(business=self.business).delete()
        self.assertFalse(business_verified(self.business))
        with self.assertRaises(ValidationError):
            self.fund()
        with self.assertRaises(ValidationError):
            self.unlock()
        refund = reserve_refund(
            self.business, order.pk, {"quantity": 1, "client_key": str(uuid.uuid4())}
        )
        self.assertEqual(finish_refund(refund.pk, payment(order, 1000)).status, "DONE")

    def test_changed_registration_or_company_invalidates_proof(self):
        self.business.name = "변경된 상호"
        self.business.save(update_fields=["name"])
        self.assertFalse(business_verified(self.business))

    def test_new_purchase_requires_confirmation_but_recovery_does_not(self):
        with self.assertRaises(ValidationError):
            create_order(self.business, {"quantity": 2, "client_key": str(uuid.uuid4())})
        order = self.fund()
        save_acceptances(self.user, {"terms": {**legal_payload()["terms"], "accepted": False}})
        self.assertEqual(apply_payment(order.pk, payment(order)).status, "PAID")

    def test_two_topup_one_supply_one_unused_refund(self):
        order = self.fund()
        result = self.unlock()
        supply = SupplyPurchase.objects.get()
        self.assertEqual(supply.order_id, order.pk)
        self.assertEqual(supply.expires_at - supply.starts_at, timedelta(hours=168))
        self.assertEqual(supply.content_hash, DOCUMENTS["purchase"]["hash"])
        self.assertEqual(result["charged_credits"], 1)
        expiry = ChannelAccess.objects.get().expires_at
        self.assertEqual(self.unlock()["charged_credits"], 0)
        self.assertEqual(ChannelAccess.objects.get().expires_at, expiry)
        refund = reserve_refund(
            self.business, order.pk, {"quantity": 1, "client_key": str(uuid.uuid4())}
        )
        finish_refund(refund.pk, payment(order, 1000))
        self.assertEqual(audit_wallet(self.wallet.pk), [])
        self.assertTrue(ChannelAccess.objects.filter(expires_at=expiry).exists())
        with self.assertRaises(Exception):
            reserve_refund(
                self.business, order.pk, {"quantity": 1, "client_key": str(uuid.uuid4())}
            )

    def test_statutory_return_is_unique_and_keeps_ledger(self):
        order = self.fund(1)
        self.unlock()
        supply = SupplyPurchase.objects.get()
        original = CreditEntry.objects.get(kind="UNLOCK")
        case = SupportCase.objects.create(
            user=self.user,
            kind="BILLING",
            reason="미공급",
            supply=supply,
            resolution="실제 공급 실패 확인",
            external_reference="case-1",
            due_at=timezone.now() + timedelta(days=3),
        )
        first = return_supply(case, self.user)
        self.assertEqual(return_supply(case, self.user).pk, first.pk)
        self.assertEqual(SupplyReturn.objects.count(), 1)
        original.refresh_from_db()
        self.assertEqual(original.delta, -1)
        finish_refund(first.pk, payment(order, 1000))
        self.assertEqual(audit_wallet(self.wallet.pk), [])
        self.assertFalse(ChannelAccess.objects.filter(expires_at__gt=timezone.now()).exists())

    def test_definitive_pg_rejection_manual_handoff_and_no_double_payout(self):
        order = self.fund(1)
        failed = reserve_refund(
            self.business, order.pk, {"quantity": 1, "client_key": str(uuid.uuid4())}
        )
        finish_refund(failed.pk, payment(order), failure_code="EXCEED_MAX_REFUND_DUE")
        case = SupportCase.objects.create(
            user=self.user,
            kind="BILLING",
            reason="기한 초과",
            refund=failed,
            resolution="PG 취소 불가 재조회, 본인 확인 후 지급",
            external_reference="bank-transfer-1",
            due_at=timezone.now() + timedelta(days=3),
        )
        with patch("billing.toss.lookup", return_value=payment(order)):
            manual = prepare_manual(case)
            duplicate = SupportCase.objects.create(
                user=self.user,
                kind="BILLING",
                reason="같은 원환불 문의",
                refund=failed,
                resolution="동일 원환불 확인",
                external_reference="duplicate-ticket",
                due_at=timezone.now(),
            )
            self.assertEqual(prepare_manual(duplicate).pk, manual.pk)
            with patch("billing.toss.cancel") as cancel:
                self.assertEqual(process_refund(manual.pk).status, "PENDING")
                cancel.assert_not_called()
            complete_manual(case)
            complete_manual(case)
            apply_payment(order.pk, payment(order))
        order.refresh_from_db()
        self.assertEqual(order.manual_refunded_amount, 1000)
        self.assertEqual(order.refunded_amount, 1000)
        self.assertEqual(audit_wallet(self.wallet.pk), [])

    def test_unknown_pg_result_cannot_be_manually_paid(self):
        order = self.fund()
        refund = reserve_refund(
            self.business, order.pk, {"quantity": 1, "client_key": str(uuid.uuid4())}
        )
        case = SupportCase.objects.create(
            user=self.user,
            kind="BILLING",
            reason="불확실",
            refund=refund,
            resolution="검토 중",
            external_reference="unknown",
            due_at=timezone.now(),
        )
        with self.assertRaises(ValidationError):
            prepare_manual(case)

    def test_receipt_only_verified_owner_and_trusted_https(self):
        order = create_order(
            self.business,
            {"quantity": 1, "client_key": str(uuid.uuid4()), "purchase": purchase_payload()},
        )
        value = payment(order)
        value["receipt"] = {"url": "https://receipt.tosspayments.com/receipt?transaction=test"}
        apply_payment(order.pk, value)
        data = self.client.get(f"/api/business/credits/orders/{order.pk}/").json()
        self.assertIn("receipt.tosspayments.com", data["order"]["receipt_url"])
        other = get_user_model().objects.create_user(username="other")
        self.client.force_login(other)
        self.client.cookies["porturun_business_session"] = self.client.cookies[
            "porturun_influencer_session"
        ].value
        self.assertNotEqual(
            self.client.get(f"/api/business/credits/orders/{order.pk}/").status_code, 200
        )

    def test_sharing_recipient_scopes_revocation_and_provider_scope(self):
        SharingGrant.objects.all().delete()
        grant = share(self.channel, self.business, ["summary"])
        self.assertTrue(sharing_allowed(self.channel, self.user, "summary"))
        self.assertFalse(sharing_allowed(self.channel, self.user, "audience"))
        stranger = get_user_model().objects.create_user(username="stranger")
        stranger_business = BusinessAccount.objects.create(
            user=stranger, name="다른 사업자", status="REVIEW_APPROVED"
        )
        advertiser_for(stranger_business)
        self.assertFalse(sharing_allowed(self.channel, stranger, "summary"))
        grant.revoked_at = timezone.now()
        grant.save()
        self.assertFalse(sharing_allowed(self.channel, self.user, "summary"))

    def test_live_readiness_default_blocks_and_command_never_approves(self):
        with self.assertRaises(CommandError):
            call_command("business_readiness_check", gate=True, stdout=StringIO())
        self.assertEqual(ReleaseApproval.objects.filter(kind="PG").count(), 0)
        with override_settings(TOSS_MODE="live"):
            from billing.errors import BillingError

            with self.assertRaises(BillingError):
                self.fund()

    def test_analytics_requires_current_optin_and_external_inventory(self):
        with patch.object(analytics, "_client") as fake:
            request = self.client.get("/api/business/auth/me/").wsgi_request
            self.assertFalse(analytics.capture_event(request, "test"))
            fake.capture.assert_not_called()
        doc = DOCUMENTS["analytics"]
        save_acceptances(
            self.user,
            {"analytics": {"version": doc["version"], "hash": doc["hash"], "accepted": True}},
        )
        self.assertTrue(legal_state(self.user)["analytics_consent"])
        self.assertFalse(legal_state(self.user)["analytics_allowed"])
        save_acceptances(
            self.user,
            {"analytics": {"version": doc["version"], "hash": doc["hash"], "accepted": False}},
        )
        self.assertFalse(legal_state(self.user)["analytics_consent"])

    def test_retention_scrubs_expired_cases_and_financial_identity(self):
        order = self.fund(1)
        refund = reserve_refund(
            self.business, order.pk, {"quantity": 1, "client_key": str(uuid.uuid4())}
        )
        finish_refund(refund.pk, payment(order, 1000))
        refund.manual_reference = "private-transfer-reference"
        refund.save(update_fields=["manual_reference"])
        retain_identity(self.user)
        self.assertEqual(FinancialIdentity.objects.count(), 1)
        FinancialIdentity.objects.update(retain_until=timezone.now() - timedelta(days=1))
        case = SupportCase.objects.create(
            user=self.user,
            kind="PRIVACY",
            reason="삭제 요청",
            resolution="완료",
            status="RESOLVED",
            resolved_at=timezone.now() - timedelta(days=1200),
            retain_until=timezone.now() - timedelta(days=1),
            due_at=timezone.now(),
        )
        purge_expired(now=timezone.now() + timedelta(days=365 * 6))
        self.assertEqual(FinancialIdentity.objects.count(), 0)
        order.refresh_from_db()
        self.assertEqual(order.payment_key_encrypted, "")
        refund.refresh_from_db()
        self.assertEqual(refund.manual_reference, "")
        case.refresh_from_db()
        self.assertEqual(case.reason, "")
        self.assertEqual(CreditEntry.objects.filter(order=order).count(), 3)
