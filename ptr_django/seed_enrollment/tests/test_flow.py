import io
import tempfile
import uuid
from datetime import timedelta
from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import (
    AccountProfile,
    AdvertiserAccount,
    ConsentAcceptance,
    ConsentDocument,
)
from billing.models import (
    BillingOperation,
    BillingWebhookInbox,
    LedgerAccount,
    LedgerEntry,
    LedgerTransaction,
    ProviderCancel,
)
from billing.services.intents import confirm_intent
from billing.services.operations import claim_operation, process_operation
from billing.services.providers import CancelResult, PaymentResult
from seed_enrollment.models import Enrollment, Order
from seed_enrollment.services import (
    EnrollmentError,
    create_order,
    create_quote,
    request_cancellation,
)
from seed_enrollment.services.orders import enqueue, request_system_cancellations
from seed_preparation.models import SeedPreparation
from seed_preparation.services import SeedServiceError, archive_preparation, trash_preparation


class SeedEnrollmentFixtures:
    def setUp(self):
        self.asset_root = tempfile.TemporaryDirectory()
        self.addCleanup(self.asset_root.cleanup)
        storage_override = override_settings(CREATIVE_STORAGE_ROOT=self.asset_root.name)
        storage_override.enable()
        self.addCleanup(storage_override.disable)
        call_command("seed_preparation_demo", stdout=io.StringIO())
        self.advertiser = AdvertiserAccount.objects.get(owner_user__username="seed-preparation-demo")
        self.advertiser.seed_billing_enabled = True
        self.advertiser.save(update_fields=["seed_billing_enabled"])
        self.preparation = self.advertiser.seed_preparations.get(status=SeedPreparation.Status.PREPARED)

    def make_order(self):
        quote, _ = create_quote(self.advertiser, self.preparation.id, self.preparation.current_batch_id)
        order, _ = create_order(
            self.advertiser,
            self.advertiser.owner_user,
            {
                "quote_id": quote.id,
                "quote_hash": quote.hash,
                "preparation_version": quote.preparation_version,
                "notice_version": "seed-enrollment-test-2026-09.v1",
                "confirmations": {
                    "facts": True,
                    "rights": True,
                    "amount_and_cancel": True,
                    "future_visibility": True,
                    "test_only": True,
                },
            },
        )
        return quote, order

    def confirm(self, order, payment_key="fake_done_test"):
        operation, _ = confirm_intent(
            order,
            {
                "payment_key": payment_key,
                "provider_order_id": order.payment_attempt.provider_order_id,
                "amount": order.total_amount,
            },
        )
        process_operation(operation)
        order.refresh_from_db()
        return order


@override_settings(DEBUG=True, BILLING_MODE="test", BILLING_PROVIDER="fake")
class SeedEnrollmentTestCase(SeedEnrollmentFixtures, TestCase):
    pass


class SeedEnrollmentFlowTests(SeedEnrollmentTestCase):
    def test_quote_and_order_preserve_verified_contract_assets(self):
        quote, order = self.make_order()

        self.assertEqual(quote.snapshot["item_count"], 2)
        self.assertEqual(order.total_amount, 20_000)
        self.assertFalse(order.contract.execution_authorized)
        self.assertEqual(order.contract.assets.count(), 2)
        self.assertTrue(all(asset.private_storage_key.startswith("contracts/") for asset in order.contract.assets.all()))

    def test_fake_payment_reserves_each_enrollment_once(self):
        _, order = self.make_order()

        order = self.confirm(order)

        self.assertEqual(order.status, Order.Status.QUEUED)
        self.assertEqual(Enrollment.objects.filter(order=order, status="queued").count(), 2)
        self.assertEqual(LedgerTransaction.objects.filter(order=order).count(), 2)
        self.assertEqual(sum(LedgerEntry.objects.filter(transaction__order=order).values_list("delta", flat=True)), 0)
        self.assertEqual(sum(LedgerAccount.objects.filter(advertiser=self.advertiser, kind="reserved").values_list("balance", flat=True)), 20_000)

    def test_whole_order_cancel_releases_and_refunds_original_payment(self):
        _, order = self.make_order()
        order = self.confirm(order)

        order, changed = request_cancellation(order, actor=self.advertiser.owner_user, reason="user_cancelled")
        self.assertTrue(changed)
        self.assertEqual(order.status, Order.Status.REFUND_PENDING)
        operation = claim_operation()
        self.assertIsNotNone(operation)
        process_operation(operation)
        order.refresh_from_db()

        self.assertEqual(order.status, Order.Status.REFUNDED)
        self.assertFalse(order.intake_lock_active)
        self.assertEqual(order.payment_attempt.refunded_amount, 20_000)
        self.assertEqual(sum(LedgerAccount.objects.filter(advertiser=self.advertiser).values_list("balance", flat=True)), 0)
        self.assertEqual(LedgerTransaction.objects.filter(order=order).count(), 5)
        process_operation(operation)
        self.assertEqual(LedgerTransaction.objects.filter(order=order).count(), 5)

    def test_amount_tampering_and_phase_one_mutation_are_blocked(self):
        _, order = self.make_order()
        with self.assertRaisesMessage(EnrollmentError, "AMOUNT_MISMATCH"):
            confirm_intent(
                order,
                {
                    "payment_key": "fake_done_tampered",
                    "provider_order_id": order.payment_attempt.provider_order_id,
                    "amount": 10_000,
                },
            )
        with self.assertRaisesMessage(SeedServiceError, "ACTIVE_ENROLLMENT"):
            archive_preparation(self.preparation, self.advertiser.owner_user)
        with self.assertRaisesMessage(SeedServiceError, "ACTIVE_ENROLLMENT"):
            trash_preparation(self.preparation, self.advertiser.owner_user)
        from seed_preparation.views import allowed_actions

        self.assertEqual(allowed_actions(self.preparation), [])

    def test_payment_intent_is_idempotent_for_same_key(self):
        _, order = self.make_order()
        data = {
            "payment_key": f"fake_done_{uuid.uuid4()}",
            "provider_order_id": order.payment_attempt.provider_order_id,
            "amount": order.total_amount,
        }
        first, created = confirm_intent(order, data)
        second, replay_created = confirm_intent(order, data)
        self.assertTrue(created)
        self.assertFalse(replay_created)
        self.assertEqual(first.id, second.id)

    def test_new_payment_intent_is_blocked_after_billing_is_disabled(self):
        _, order = self.make_order()
        data = {
            "payment_key": f"fake_done_{uuid.uuid4()}",
            "provider_order_id": order.payment_attempt.provider_order_id,
            "amount": order.total_amount,
        }

        with override_settings(BILLING_MODE="disabled"):
            with self.assertRaisesMessage(EnrollmentError, "BILLING_DISABLED"):
                confirm_intent(order, data)

        self.advertiser.seed_billing_enabled = False
        self.advertiser.save(update_fields=["seed_billing_enabled"])
        with self.assertRaisesMessage(EnrollmentError, "BILLING_DISABLED"):
            confirm_intent(order, data)

    def test_expired_running_operation_is_reclaimed_and_stale_worker_is_ignored(self):
        _, order = self.make_order()
        operation, _ = confirm_intent(
            order,
            {
                "payment_key": f"fake_done_{uuid.uuid4()}",
                "provider_order_id": order.payment_attempt.provider_order_id,
                "amount": order.total_amount,
            },
        )
        first_claim = claim_operation()
        first_token = first_claim.lease_token
        BillingOperation.objects.filter(pk=operation.pk).update(
            lease_expires_at=timezone.now() - timedelta(seconds=1)
        )

        second_claim = claim_operation()

        self.assertEqual(second_claim.pk, operation.pk)
        self.assertNotEqual(second_claim.lease_token, first_token)
        process_operation(first_claim)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.CONFIRMING)
        self.assertEqual(LedgerTransaction.objects.filter(order=order).count(), 0)

        process_operation(second_claim)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.QUEUED)

    def test_worker_expires_unpaid_orders_without_a_separate_scheduler(self):
        _, order = self.make_order()
        Order.objects.filter(pk=order.pk).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )

        call_command("process_billing_jobs", stdout=io.StringIO())

        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.EXPIRED)
        self.assertFalse(order.intake_lock_active)

    def test_nonfinal_lookup_is_confirmed_once(self):
        _quote, order = self.make_order()
        operation, _created = confirm_intent(
            order,
            {
                "payment_key": "fake_pending_then_done",
                "provider_order_id": order.payment_attempt.provider_order_id,
                "amount": order.total_amount,
            },
        )

        class PendingProvider:
            lookup_calls = 0
            confirm_calls = 0

            def lookup_by_payment(self, payment_key, **kwargs):
                self.lookup_calls += 1
                return PaymentResult(
                    "IN_PROGRESS",
                    payment_key,
                    kwargs["provider_order_id"],
                    kwargs["amount"],
                    "KRW",
                    "CARD",
                    "test_fake",
                )

            def confirm(self, payment_key, provider_order_id, amount, idempotency_key):
                self.confirm_calls += 1
                return PaymentResult(
                    "DONE",
                    payment_key,
                    provider_order_id,
                    amount,
                    "KRW",
                    "CARD",
                    "test_fake",
                    timezone.now(),
                )

        provider = PendingProvider()
        with patch("billing.services.operations.get_provider", return_value=provider):
            process_operation(operation)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.QUEUED)
        self.assertEqual(provider.lookup_calls, 1)
        self.assertEqual(provider.confirm_calls, 1)

    def test_consumed_quote_rejects_changed_contract_confirmation(self):
        quote, order = self.make_order()
        with self.assertRaisesMessage(EnrollmentError, "IDEMPOTENCY_CONFLICT"):
            create_order(
                self.advertiser,
                self.advertiser.owner_user,
                {
                    "quote_id": quote.id,
                    "quote_hash": quote.hash,
                    "preparation_version": quote.preparation_version,
                    "notice_version": "seed-enrollment-test-2026-09.v1",
                    "confirmations": {
                        "facts": True,
                        "rights": True,
                        "amount_and_cancel": True,
                        "future_visibility": True,
                        "test_only": False,
                    },
                },
            )
        self.assertEqual(Order.objects.get(pk=order.pk).contract_id, order.contract_id)

    def test_confirmation_after_cohort_change_captures_then_refunds(self):
        _quote, order = self.make_order()
        cohort = order.preparation.current_product_review.cohort
        cohort.version += 1
        cohort.save(update_fields=["version", "updated_at"])

        order = self.confirm(order)

        self.assertEqual(order.status, Order.Status.REFUND_PENDING)
        self.assertEqual(order.enrollments.count(), 0)
        self.assertEqual(order.payment_attempt.confirmed_amount, order.total_amount)
        self.assertEqual(order.refund.requested_amount, order.total_amount)

    def test_system_cancellation_keeps_refund_worker_path(self):
        _quote, order = self.make_order()
        order = self.confirm(order)

        changed = request_system_cancellations(self.advertiser)
        order.refresh_from_db()

        self.assertEqual(changed, 1)
        self.assertEqual(order.status, Order.Status.REFUND_PENDING)
        self.assertTrue(order.payment_attempt.operations.filter(kind="cancel").exists())

    def test_external_full_cancel_releases_reservation_and_settles_refund(self):
        _, order = self.make_order()
        order = self.confirm(order)
        attempt = order.payment_attempt
        operation = enqueue(attempt, BillingOperation.Kind.RECONCILE)
        result = PaymentResult(
            "CANCELED",
            "fake_done_test",
            attempt.provider_order_id,
            order.total_amount,
            "KRW",
            "CARD",
            "test_fake",
            timezone.now(),
            (CancelResult("external-full-cancel", order.total_amount, timezone.now()),),
        )

        with patch("billing.services.operations.get_provider") as provider:
            provider.return_value.lookup_by_payment.return_value = result
            process_operation(operation)

        order.refresh_from_db()
        attempt.refresh_from_db()
        self.assertEqual(order.status, Order.Status.REFUNDED)
        self.assertFalse(order.intake_lock_active)
        self.assertEqual(attempt.refunded_amount, order.total_amount)
        self.assertEqual(
            Enrollment.objects.filter(order=order, status=Enrollment.Status.CANCELLED).count(),
            2,
        )
        self.assertEqual(ProviderCancel.objects.filter(payment_attempt=attempt).count(), 1)
        self.assertEqual(LedgerTransaction.objects.filter(order=order).count(), 5)

    def test_external_partial_cancel_is_recorded_and_requires_manual_review(self):
        _, order = self.make_order()
        order = self.confirm(order)
        attempt = order.payment_attempt
        operation = enqueue(attempt, BillingOperation.Kind.RECONCILE)
        result = PaymentResult(
            "PARTIAL_CANCELED",
            "fake_done_test",
            attempt.provider_order_id,
            order.total_amount,
            "KRW",
            "CARD",
            "test_fake",
            timezone.now(),
            (CancelResult("external-partial-cancel", 10_000, timezone.now()),),
        )

        with patch("billing.services.operations.get_provider") as provider:
            provider.return_value.lookup_by_payment.return_value = result
            process_operation(operation)

        order.refresh_from_db()
        attempt.refresh_from_db()
        self.assertEqual(order.status, Order.Status.MANUAL_REVIEW)
        self.assertEqual(order.refund.status, order.refund.Status.MANUAL_REVIEW)
        self.assertEqual(order.refund.settled_amount, 10_000)
        self.assertEqual(attempt.refunded_amount, 10_000)
        self.assertEqual(
            Enrollment.objects.filter(order=order, status=Enrollment.Status.CANCELLED).count(),
            2,
        )
        self.assertEqual(ProviderCancel.objects.filter(payment_attempt=attempt).count(), 1)


@override_settings(
    DEBUG=True,
    BILLING_MODE="test",
    BILLING_PROVIDER="fake",
)
class SeedEnrollmentApiTests(TestCase):
    def setUp(self):
        self.asset_root = tempfile.TemporaryDirectory()
        self.addCleanup(self.asset_root.cleanup)
        storage_override = override_settings(CREATIVE_STORAGE_ROOT=self.asset_root.name)
        storage_override.enable()
        self.addCleanup(storage_override.disable)
        call_command("seed_preparation_demo", stdout=io.StringIO())
        self.advertiser = AdvertiserAccount.objects.get(
            owner_user__username="seed-preparation-demo"
        )
        self.advertiser.seed_billing_enabled = True
        self.advertiser.save(update_fields=["seed_billing_enabled"])
        self.preparation = self.advertiser.seed_preparations.get(
            status=SeedPreparation.Status.PREPARED
        )
        self.client = APIClient(enforce_csrf_checks=True)
        self.client.force_login(self.advertiser.owner_user)
        session = self.client.session
        session["auth_version"] = self.advertiser.owner_user.account_profile.auth_version
        session["authenticated_at"] = timezone.now().isoformat()
        session["last_seen_at"] = timezone.now().isoformat()
        session.save()
        self.csrf = self.client.get("/api/auth/csrf/").data["csrf_token"]

    def mutate(self, path, data, *, version=None):
        headers = {
            "HTTP_IDEMPOTENCY_KEY": str(uuid.uuid4()),
            "HTTP_X_CSRFTOKEN": self.csrf,
            "HTTP_ORIGIN": "http://localhost:3100",
        }
        if version is not None:
            headers["HTTP_IF_MATCH"] = f'"{version}"'
        return self.client.post(path, data, format="json", **headers)

    def test_unknown_preparation_and_quote_return_not_found(self):
        quote = self.mutate(
            "/api/seed-enrollment-quotes/",
            {
                "preparation_id": str(uuid.uuid4()),
                "batch_id": str(uuid.uuid4()),
            },
        )
        self.assertEqual(quote.status_code, 404, quote.data)
        self.assertEqual(quote.data["error"]["code"], "NOT_FOUND")

        order = self.mutate(
            "/api/seed-orders/",
            {
                "quote_id": str(uuid.uuid4()),
                "quote_hash": "0" * 64,
                "preparation_version": 1,
                "notice_version": "seed-enrollment-test-2026-09.v1",
                "confirmations": {
                    "facts": True,
                    "rights": True,
                    "amount_and_cancel": True,
                    "future_visibility": True,
                    "test_only": True,
                },
            },
        )
        self.assertEqual(order.status_code, 404, order.data)
        self.assertEqual(order.data["error"]["code"], "NOT_FOUND")

    def test_order_endpoints_are_private_and_hide_payment_key(self):
        quote = self.mutate(
            "/api/seed-enrollment-quotes/",
            {
                "preparation_id": str(self.preparation.id),
                "batch_id": str(self.preparation.current_batch_id),
            },
        )
        self.assertEqual(quote.status_code, 201, quote.data)
        created = self.mutate(
            "/api/seed-orders/",
            {
                "quote_id": quote.data["quote_id"],
                "quote_hash": quote.data["hash"],
                "preparation_version": quote.data["preparation_version"],
                "notice_version": "seed-enrollment-test-2026-09.v1",
                "confirmations": {
                    "facts": True,
                    "rights": True,
                    "amount_and_cancel": True,
                    "future_visibility": True,
                    "test_only": True,
                },
            },
        )
        self.assertEqual(created.status_code, 201, created.data)
        order_id = created.data["id"]
        confirmed = self.mutate(
            f"/api/seed-orders/{order_id}/confirm/",
            {
                "payment_key": "fake_private_key",
                "provider_order_id": created.data["payment"]["provider_order_id"],
                "amount": created.data["total_amount"],
            },
            version=created.data["version"],
        )
        self.assertEqual(confirmed.status_code, 202, confirmed.data)
        self.assertNotIn("fake_private_key", str(confirmed.data))

        operation = claim_operation()
        process_operation(operation)
        enrollment_list = self.client.get("/api/seed-enrollments/")
        self.assertEqual(enrollment_list.status_code, 200, enrollment_list.data)
        self.assertEqual(len(enrollment_list.data["items"]), 2)
        self.assertEqual(enrollment_list.data["items"][0]["order"]["id"], order_id)
        ledger = self.client.get("/api/billing/transactions/")
        self.assertEqual(ledger.status_code, 200, ledger.data)
        reserve = next(item for item in ledger.data["items"] if item["type"] == "reserve")
        self.assertEqual(len(reserve["enrollment_ids"]), 2)
        self.assertNotIn("fake_private_key", str(ledger.data))

        bad_webhook = self.client.post(
            "/api/billing/webhooks/toss/",
            {
                "eventType": "PAYMENT_STATUS_CHANGED",
                "data": {
                    "orderId": created.data["payment"]["provider_order_id"],
                    "paymentKey": "forged-key",
                    "status": "DONE",
                },
            },
            format="json",
        )
        self.assertEqual(bad_webhook.status_code, 200)
        self.assertEqual(BillingWebhookInbox.objects.count(), 0)

        other_user = type(self.advertiser.owner_user).objects.create_user("billing-other")
        AccountProfile.objects.create(
            user=other_user,
            status=AccountProfile.Status.ACTIVE,
            display_name="다른 광고주",
            signup_completed_at=timezone.now(),
        )
        other = AdvertiserAccount.objects.create(owner_user=other_user)
        for document in ConsentDocument.objects.all():
            ConsentAcceptance.objects.create(
                user=other_user,
                document=document,
                source=ConsentAcceptance.Source.SIGNUP,
            )
        self.client.logout()
        self.client.force_login(other.owner_user)
        session = self.client.session
        session["auth_version"] = other.owner_user.account_profile.auth_version
        session["authenticated_at"] = timezone.now().isoformat()
        session["last_seen_at"] = timezone.now().isoformat()
        session.save()
        hidden = self.client.get(f"/api/seed-orders/{order_id}/")
        self.assertEqual(hidden.status_code, 404)
