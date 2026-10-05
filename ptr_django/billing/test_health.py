import json
import uuid
from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import OperationalError
from django.test import TestCase, override_settings
from django.utils import timezone

from matching.models import BusinessAccount

from .health import health_status
from .models import CreditEntry, PaymentOrder, Refund, Wallet, WebhookNotice


@override_settings(
    TOSS_MODE="off", PAYMENTS_WRITE_ENABLED=False, ADVERTISER_MONETIZATION_ENABLED=False
)
class BillingHealthTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(username="billing-health-synthetic")
        business = BusinessAccount.objects.create(user=user, name="상태 점검 테스트")
        self.wallet = Wallet.objects.create(business=business)
        self.now = timezone.now()

    def order(self, status="CREATED", *, age=0, due=None):
        value = PaymentOrder.objects.create(
            wallet=self.wallet,
            client_key=uuid.uuid4(),
            quantity=2,
            amount=2000,
            status=status,
            next_check_at=due,
        )
        PaymentOrder.objects.filter(pk=value.pk).update(
            created_at=self.now - timedelta(minutes=age)
        )
        return value

    def refund(self, status="PENDING", *, age=0, manual=False, due=None):
        value = Refund.objects.create(
            order=self.order("PAID"),
            client_key=uuid.uuid4(),
            quantity=1,
            amount=1000,
            status=status,
            manual=manual,
            next_check_at=due,
        )
        Refund.objects.filter(pk=value.pk).update(created_at=self.now - timedelta(minutes=age))
        return value

    def status(self):
        with patch("billing.health.timezone.now", return_value=self.now):
            return health_status()

    def test_empty_and_abandoned_checkout_are_quiet_while_payments_off(self):
        self.order(age=1440, due=self.now - timedelta(hours=12))
        self.order("FAILED", age=1440, due=self.now - timedelta(hours=12))
        self.order("CANCELED", age=1440, due=self.now - timedelta(hours=12))
        result = self.status()
        self.assertEqual(result.pop("policy"), "billing-health-v1")
        self.assertTrue(result)
        self.assertEqual(set(result.values()), {0})

    def test_aged_financial_work_remains_visible_when_new_payments_are_off(self):
        Wallet.objects.filter(pk=self.wallet.pk).update(review_required=True)
        self.order("REVIEW")
        self.order("CONFIRMING", age=31, due=self.now - timedelta(minutes=16))
        self.order("PAID", due=self.now - timedelta(minutes=16))
        self.refund("REVIEW", age=60)
        self.refund(age=31, due=self.now - timedelta(minutes=16))
        self.refund(age=1441, manual=True, due=self.now - timedelta(minutes=16))
        notice = WebhookNotice.objects.create(event_key="synthetic-event", order=self.order("PAID"))
        WebhookNotice.objects.filter(pk=notice.pk).update(
            created_at=self.now - timedelta(minutes=31)
        )
        self.assertEqual(
            self.status(),
            {
                "policy": "billing-health-v1",
                "review_wallets": 1,
                "review_orders": 1,
                "review_refunds": 1,
                "old_confirming_orders": 1,
                "old_pending_refunds": 1,
                "old_manual_refunds": 1,
                "overdue_order_checks": 2,
                "overdue_refund_checks": 1,
                "old_webhooks": 1,
            },
        )

    def test_thresholds_future_schedules_and_terminal_states_do_not_alert(self):
        self.order("CONFIRMING", age=30, due=self.now - timedelta(minutes=15))
        self.order("PAID", due=self.now + timedelta(minutes=1))
        self.refund(age=30, due=self.now - timedelta(minutes=15))
        self.refund(age=1440, manual=True)
        self.refund("DONE", age=2000, due=self.now - timedelta(hours=1))
        self.refund("FAILED", age=2000, due=self.now - timedelta(hours=1))
        for key, age, processed in [
            ("at-boundary", 30, None),
            ("processed", 100, self.now),
            ("future", -10, None),
        ]:
            notice = WebhookNotice.objects.create(
                event_key=key, order=self.order("PAID"), processed_at=processed
            )
            WebhookNotice.objects.filter(pk=notice.pk).update(
                created_at=self.now - timedelta(minutes=age)
            )
        result = self.status()
        self.assertEqual({v for k, v in result.items() if k != "policy"}, {0})

    def test_command_is_bounded_read_only_and_omits_identifiers_or_provider_data(self):
        self.order("CONFIRMING", age=60)
        self.refund(age=60)
        before = (
            list(PaymentOrder.objects.values()),
            list(Refund.objects.values()),
            list(Wallet.objects.values()),
            CreditEntry.objects.count(),
        )
        output = StringIO()
        with patch("billing.toss.call") as provider, self.assertNumQueries(4):
            call_command("billing_health_check", stdout=output)
        provider.assert_not_called()
        after = (
            list(PaymentOrder.objects.values()),
            list(Refund.objects.values()),
            list(Wallet.objects.values()),
            CreditEntry.objects.count(),
        )
        self.assertEqual(before, after)
        self.assertEqual(json.loads(output.getvalue()), self.status())
        self.assertNotIn(str(self.wallet.pk), output.getvalue())
        self.assertNotIn("payment_key", output.getvalue())

    def test_database_failure_has_only_a_fixed_safe_error(self):
        with patch(
            "billing.management.commands.billing_health_check.health_status",
            side_effect=OperationalError("synthetic-secret-query"),
        ):
            with self.assertRaisesMessage(
                CommandError, "결제 상태 집계를 조회할 수 없습니다."
            ) as error:
                call_command("billing_health_check", stdout=StringIO())
        self.assertNotIn("synthetic-secret", str(error.exception))
