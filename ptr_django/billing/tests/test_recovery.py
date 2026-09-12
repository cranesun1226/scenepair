from datetime import timedelta
from unittest.mock import Mock, patch

from django.utils import timezone

from billing.models import BillingOperation, LedgerTransaction
from billing.services.intents import confirm_intent
from billing.services.operations import process_operation
from billing.services.providers import CancelResult, PaymentResult, ProviderError
from seed_enrollment.models import Order
from seed_enrollment.services.orders import enqueue, request_cancellation
from seed_enrollment.tests.test_flow import SeedEnrollmentTestCase


class BillingRecoveryTests(SeedEnrollmentTestCase):
    def intent(self, order):
        return confirm_intent(order, {
            "payment_key": "fake_done_test",
            "provider_order_id": order.payment_attempt.provider_order_id,
            "amount": order.total_amount,
        })[0]

    def result(self, order, status="DONE", *, method="CARD", cancels=()):
        return PaymentResult(status, "fake_done_test", order.payment_attempt.provider_order_id,
                             order.total_amount, "KRW", method, "test_fake", timezone.now(), cancels)

    def test_lookup_network_failure_does_not_send_confirmation(self):
        _, order = self.make_order()
        operation = self.intent(order)
        provider = Mock()
        provider.lookup_by_payment.side_effect = ProviderError("PROVIDER_NETWORK", retryable=True)
        with patch("billing.services.operations.get_provider", return_value=provider):
            process_operation(operation)
        provider.confirm.assert_not_called()
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAYMENT_UNKNOWN)

    def test_unsupported_method_is_rejected_before_confirmation(self):
        _, order = self.make_order()
        operation = self.intent(order)
        provider = Mock()
        provider.lookup_by_payment.return_value = self.result(order, "IN_PROGRESS", method="VIRTUAL_ACCOUNT")
        with patch("billing.services.operations.get_provider", return_value=provider):
            process_operation(operation)
        provider.confirm.assert_not_called()
        self.assertFalse(LedgerTransaction.objects.filter(order=order).exists())

    def test_unauthenticated_ready_payment_keeps_order_open(self):
        _, order = self.make_order()
        operation = enqueue(order.payment_attempt, "reconcile")
        with patch("billing.services.operations.get_provider") as provider:
            provider.return_value.lookup_by_order.return_value = self.result(order, "READY", method="")
            process_operation(operation)
            provider.return_value.confirm.assert_not_called()
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.AWAITING_PAYMENT)

    def test_reconcile_never_sends_a_new_confirmation(self):
        _, order = self.make_order()
        self.intent(order)
        operation = enqueue(order.payment_attempt, "reconcile")
        provider = Mock()
        provider.lookup_by_payment.return_value = self.result(order, "IN_PROGRESS")
        with patch("billing.services.operations.get_provider", return_value=provider):
            process_operation(operation)
        provider.confirm.assert_not_called()

    def test_cancelled_intent_does_not_approve_authenticated_payment(self):
        _, order = self.make_order()
        operation = self.intent(order)
        request_cancellation(order, actor=self.advertiser.owner_user, reason="user_cancelled")
        provider = Mock()
        provider.lookup_by_payment.return_value = self.result(order, "IN_PROGRESS")
        with patch("billing.services.operations.get_provider", return_value=provider):
            process_operation(operation)
        provider.confirm.assert_not_called()

    def test_manual_review_done_is_refunded_without_entering_queue(self):
        _, order = self.make_order()
        operation = self.intent(order)
        Order.objects.filter(pk=order.pk).update(status="manual_review")
        with patch("billing.services.operations.get_provider") as provider:
            provider.return_value.lookup_by_payment.return_value = self.result(order)
            process_operation(operation)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.REFUND_PENDING)
        self.assertEqual(order.enrollments.count(), 0)

    def test_old_confirmation_only_queries_provider(self):
        _, order = self.make_order()
        operation = self.intent(order)
        BillingOperation.objects.filter(pk=operation.pk).update(created_at=timezone.now() - timedelta(days=16))
        operation.refresh_from_db()
        with patch("billing.services.operations.get_provider") as provider:
            provider.return_value.lookup_by_payment.return_value = self.result(order, "IN_PROGRESS")
            process_operation(operation)
            provider.return_value.confirm.assert_not_called()

    def test_refund_response_loss_recovers_by_lookup_without_cancelling_again(self):
        _, order = self.make_order()
        self.confirm(order)
        request_cancellation(order, actor=self.advertiser.owner_user, reason="user_cancelled")
        operation = order.payment_attempt.operations.get(kind="cancel")
        result = self.result(order, "CANCELED", cancels=(CancelResult("recovered-cancel", 20_000, timezone.now()),))
        with patch("billing.services.operations.get_provider") as provider:
            provider.return_value.lookup_by_payment.return_value = result
            process_operation(operation)
            provider.return_value.cancel_full.assert_not_called()
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.REFUNDED)

    def test_reconcile_failure_does_not_regress_fully_refunded_order(self):
        _, order = self.make_order()
        self.confirm(order)
        request_cancellation(order, actor=self.advertiser.owner_user, reason="user_cancelled")
        process_operation(order.payment_attempt.operations.get(kind="cancel"))
        operation = enqueue(order.payment_attempt, "reconcile")
        with patch("billing.services.operations.get_provider") as provider:
            provider.return_value.lookup_by_payment.side_effect = ProviderError("PROVIDER_NETWORK", retryable=True)
            process_operation(operation)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.REFUNDED)

    def test_pending_webhook_wrong_json_type_is_rejected(self):
        from rest_framework.test import APIClient
        for value in ([], {"eventType": "PAYMENT_STATUS_CHANGED", "data": []}):
            with self.subTest(value=value):
                response = APIClient().post("/api/billing/webhooks/toss/", value, format="json")
                self.assertEqual(response.status_code, 400)

    def test_scheduler_recovers_payment_without_browser_confirmation(self):
        from billing.services.scheduling import schedule_reconciliation

        _, order = self.make_order()
        self.assertFalse(order.payment_attempt.payment_key_hash)
        schedule_reconciliation()
        operation = order.payment_attempt.operations.get(kind="reconcile")
        with patch("billing.services.operations.get_provider") as provider:
            provider.return_value.lookup_by_order.return_value = self.result(order)
            process_operation(operation)
            provider.return_value.confirm.assert_not_called()
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.QUEUED)
        self.assertEqual(order.enrollments.count(), 2)

    def test_scheduler_refunds_invalidated_queued_cohort(self):
        from billing.services.scheduling import schedule_reconciliation

        _, order = self.make_order()
        self.confirm(order)
        cohort = order.preparation.current_product_review.cohort
        cohort.status = "inactive"
        cohort.save()
        schedule_reconciliation()
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.REFUND_PENDING)
        self.assertFalse(order.enrollments.filter(status="queued").exists())

    def test_late_payment_after_new_order_is_refunded_without_relocking_preparation(self):
        _, old_order = self.make_order()
        request_cancellation(old_order, actor=self.advertiser.owner_user, reason="user_cancelled")
        _, new_order = self.make_order()
        operation = enqueue(old_order.payment_attempt, "reconcile")
        with patch("billing.services.operations.get_provider") as provider:
            provider.return_value.lookup_by_order.return_value = self.result(old_order)
            process_operation(operation)
        old_order.refresh_from_db()
        new_order.refresh_from_db()
        self.assertEqual(old_order.status, Order.Status.REFUND_PENDING)
        self.assertFalse(old_order.intake_lock_active)
        self.assertTrue(new_order.intake_lock_active)
        self.assertEqual(new_order.status, Order.Status.AWAITING_PAYMENT)

    def test_late_payment_with_missing_contract_stays_unresolved(self):
        from creative_agent.services.storage import delete_bytes
        from seed_enrollment.services.contracts import EnrollmentError
        from seed_preparation.services import SeedServiceError, archive_preparation

        _, order = self.make_order()
        request_cancellation(order, actor=self.advertiser.owner_user, reason="user_cancelled")
        delete_bytes(order.contract.assets.first().private_storage_key)
        operation = enqueue(order.payment_attempt, "reconcile")
        with patch("billing.services.operations.get_provider") as provider:
            provider.return_value.lookup_by_order.return_value = self.result(order)
            process_operation(operation)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.MANUAL_REVIEW)
        self.assertFalse(order.intake_lock_active)
        self.assertFalse(LedgerTransaction.objects.filter(order=order).exists())
        with self.assertRaisesMessage(EnrollmentError, "ACTIVE_ENROLLMENT"):
            self.make_order()
        with self.assertRaisesMessage(SeedServiceError, "ACTIVE_ENROLLMENT"):
            archive_preparation(self.preparation, self.advertiser.owner_user)

    def test_manual_mismatch_removes_queue_and_freezes_only_this_lot(self):
        _, order = self.make_order()
        self.confirm(order)
        operation = enqueue(order.payment_attempt, "reconcile")
        from dataclasses import replace

        with patch("billing.services.operations.get_provider") as provider:
            provider.return_value.lookup_by_payment.return_value = replace(self.result(order), total_amount=999)
            process_operation(operation)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.MANUAL_REVIEW)
        self.assertFalse(order.enrollments.filter(status="queued").exists())
        self.assertTrue(order.payment_attempt.fund_lot.frozen)
