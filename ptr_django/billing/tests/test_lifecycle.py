import io
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.utils import timezone

from billing.models import LedgerTransaction
from billing.services.operations import process_operation
from billing.services.operator_actions import operator_action
from billing.services.providers import CancelResult, PaymentResult
from creative_agent.services.storage import absolute_path
from seed_enrollment.services.contracts import EnrollmentError
from seed_enrollment.services.orders import enqueue, request_cancellation
from seed_enrollment.tests.test_flow import SeedEnrollmentTestCase


class BillingLifecycleTests(SeedEnrollmentTestCase):
    def test_operator_finishes_verified_partial_refund(self):
        _, order = self.make_order()
        self.confirm(order)
        attempt = order.payment_attempt
        first = CancelResult("partial-first", 10_000, timezone.now())
        partial = PaymentResult("PARTIAL_CANCELED", "fake_done_test", attempt.provider_order_id,
                                20_000, "KRW", "CARD", "test_fake", timezone.now(), (first,), 10_000)
        with patch("billing.services.operations.get_provider") as provider:
            provider.return_value.lookup_by_payment.return_value = partial
            process_operation(enqueue(attempt, "reconcile"))
        order.refresh_from_db()
        staff = User.objects.create_user("billing-operator-test", is_staff=True)
        staff.groups.add(Group.objects.get_or_create(name="billing_operator")[0])
        operator_action(order.id, actor=staff, action="refund_remaining", expected_version=order.version,
                        expected_remaining=10_000, reason="외부 부분 취소를 재조회하고 잔여액을 확인했습니다.")
        final = PaymentResult("CANCELED", "fake_done_test", attempt.provider_order_id,
                              20_000, "KRW", "CARD", "test_fake", timezone.now(),
                              (first, CancelResult("partial-final", 10_000, timezone.now())), 0)
        with patch("billing.services.operations.get_provider") as provider:
            provider.return_value.lookup_by_payment.return_value = partial
            provider.return_value.cancel_full.return_value = final
            process_operation(attempt.operations.filter(kind="cancel", state="queued").get())
            self.assertEqual(provider.return_value.cancel_full.call_args.kwargs["amount"], 10_000)
        order.refresh_from_db()
        self.assertEqual(order.status, "refunded")
        self.assertEqual(order.refund.settled_amount, 20_000)
        self.assertTrue(order.events.filter(type="operator_refund_remaining", actor=staff).exists())

    def test_seed_manager_cannot_operate_payment_or_see_payment_secrets(self):
        from django.contrib import admin
        from django.test import RequestFactory

        from billing.models import PaymentAttempt

        _, order = self.make_order()
        staff = User.objects.create_user("seed-manager-only", is_staff=True)
        staff.groups.add(Group.objects.get_or_create(name="seed_manager")[0])
        with self.assertRaises(EnrollmentError):
            operator_action(order.id, actor=staff, action="cancel", expected_version=order.version, reason="권한 없이 취소를 요청하는 테스트입니다.")
        request = RequestFactory().get("/admin/")
        request.user = staff
        payment_admin = admin.site._registry[PaymentAttempt]
        self.assertFalse(payment_admin.has_view_permission(request))
        self.assertNotIn("payment_key_ciphertext", payment_admin.get_readonly_fields(request))

    def test_purge_keeps_unresolved_contract_but_removes_old_terminal_content(self):
        _, order = self.make_order()
        self.confirm(order)
        files = [absolute_path(asset.private_storage_key) for asset in order.contract.assets.all()]
        call_command("purge_billing_data", stdout=io.StringIO())
        self.assertTrue(all(path.exists() for path in files))
        request_cancellation(order, actor=self.advertiser.owner_user, reason="user_cancelled")
        process_operation(order.payment_attempt.operations.get(kind="cancel"))
        order.refresh_from_db()
        order.terminal_at = timezone.now() - timedelta(days=91)
        order.save(update_fields=["terminal_at"])
        transactions = LedgerTransaction.objects.filter(order=order).count()
        call_command("purge_billing_data", stdout=io.StringIO())
        order.refresh_from_db()
        self.assertIsNotNone(order.content_purged_at)
        self.assertFalse(any(path.exists() for path in files))
        self.assertFalse(order.payment_attempt.payment_key_ciphertext)
        self.assertNotIn("product", order.contract.snapshot)
        self.assertEqual(LedgerTransaction.objects.filter(order=order).count(), transactions)

    def test_operator_admin_renders_and_rejects_stale_operation(self):
        from django.test import Client
        from django.urls import reverse

        _, order = self.make_order()
        staff = User.objects.create_user("operator-admin-test", is_staff=True)
        staff.groups.add(Group.objects.get_or_create(name="billing_operator")[0])
        client = Client()
        client.force_login(staff)
        detail = client.get(reverse("admin:seed_enrollment_order_change", args=[order.id]))
        self.assertEqual(detail.status_code, 200)
        self.assertContains(detail, "운영 요청 저장")
        self.assertContains(detail, 'name="expected_version"')
        rejected = client.post(reverse("admin:seed-order-operation", args=[order.id]), {
            "action": "cancel", "expected_version": order.version + 1,
            "reason": "현재 주문 버전과 다른 요청을 검사합니다.",
        })
        self.assertEqual(rejected.status_code, 409)
        self.assertContains(rejected, "VERSION_CONFLICT", status_code=409)
        self.assertEqual(client.get(reverse("admin:seed-order-queue")).status_code, 200)
