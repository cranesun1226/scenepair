from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

from django.db import close_old_connections, connection
from django.test import TransactionTestCase, override_settings
from django.utils import timezone

from billing.models import BillingOperation, LedgerAccount, LedgerTransaction
from billing.services.intents import confirm_intent
from billing.services.operations import process_operation
from billing.services.providers import PaymentResult
from seed_enrollment.models import Order
from seed_enrollment.services.orders import enqueue, request_cancellation
from seed_enrollment.tests.test_flow import SeedEnrollmentFixtures


@override_settings(DEBUG=True, SEED_PREPARATION_ENABLED=True, BILLING_MODE="test", BILLING_PROVIDER="fake")
class BillingConcurrencyTests(SeedEnrollmentFixtures, TransactionTestCase):
    def race(self, *operations):
        barrier = Barrier(len(operations))

        def run(operation_id):
            close_old_connections()
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET statement_timeout = '10s'")
                barrier.wait(timeout=10)
                process_operation(BillingOperation.objects.get(pk=operation_id))
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=len(operations)) as pool:
            futures = [pool.submit(run, operation.pk) for operation in operations]
            for future in futures:
                future.result(timeout=30)

    def test_duplicate_workers_capture_and_reserve_only_once(self):
        _, order = self.make_order()
        operation, _ = confirm_intent(order, {
            "payment_key": "fake_done_concurrent",
            "provider_order_id": order.payment_attempt.provider_order_id,
            "amount": order.total_amount,
        })
        self.race(operation, operation)
        order.refresh_from_db()
        operation.refresh_from_db()
        self.assertEqual(order.status, "queued")
        self.assertEqual(operation.state, "succeeded")
        self.assertEqual(LedgerTransaction.objects.filter(order=order, kind="capture").count(), 1)
        self.assertEqual(order.enrollments.count(), 2)

    def test_late_refund_and_new_reservation_share_owner_without_mixing_lots(self):
        _, old_order = self.make_order()
        request_cancellation(old_order, actor=self.advertiser.owner_user, reason="user_cancelled")
        _, new_order = self.make_order()
        old_operation = enqueue(old_order.payment_attempt, "reconcile")
        new_operation, _ = confirm_intent(new_order, {
            "payment_key": "fake_new_payment", "provider_order_id": new_order.payment_attempt.provider_order_id,
            "amount": new_order.total_amount,
        })

        class Provider:
            def lookup_by_order(self, provider_order_id, **kwargs):
                return PaymentResult("DONE", "fake_old_payment", provider_order_id, kwargs["amount"], "KRW", "CARD", "test_fake", timezone.now())

            def lookup_by_payment(self, payment_key, **kwargs):
                return PaymentResult("DONE", payment_key, kwargs["provider_order_id"], kwargs["amount"], "KRW", "CARD", "test_fake", timezone.now())

        with patch("billing.services.operations.get_provider", return_value=Provider()):
            self.race(old_operation, new_operation)
        old_order = Order.objects.get(pk=old_order.pk)
        new_order.refresh_from_db()
        self.assertEqual(old_order.status, "refund_pending")
        self.assertEqual(new_order.status, "queued")
        self.assertFalse(old_order.intake_lock_active)
        self.assertEqual(LedgerAccount.objects.get(advertiser=self.advertiser, kind="refund_pending").balance, 20_000)
        self.assertEqual(sum(new_order.enrollments.values_list("reserved_account__balance", flat=True)), 20_000)
