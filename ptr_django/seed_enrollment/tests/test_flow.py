import io
import tempfile
import uuid

from django.core.management import call_command
from django.test import TestCase, override_settings

from accounts.models import AdvertiserAccount
from billing.models import LedgerAccount, LedgerEntry, LedgerTransaction
from billing.services.intents import confirm_intent
from billing.services.operations import claim_operation, process_operation
from seed_enrollment.models import Enrollment, Order
from seed_enrollment.services import (
    EnrollmentError,
    create_order,
    create_quote,
    request_cancellation,
)
from seed_preparation.models import SeedPreparation
from seed_preparation.services import SeedServiceError, archive_preparation


@override_settings(DEBUG=True, SEED_PREPARATION_ENABLED=True, BILLING_MODE="test", BILLING_PROVIDER="fake")
class SeedEnrollmentFlowTests(TestCase):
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
