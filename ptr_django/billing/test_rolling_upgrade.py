"""새 스키마에서도 이전 슬롯의 주문·환불 INSERT가 유지되어야 한다."""

import uuid

from django.contrib.auth import get_user_model
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase

from matching.models import BusinessAccount

from .models import PaymentOrder, Refund, Wallet


class RollingUpgradeTests(TestCase):
    def test_previous_slot_can_create_orders_and_refunds(self):
        user = get_user_model().objects.create_user(username="rolling-upgrade")
        business = BusinessAccount.objects.create(user=user, name="이전 슬롯")
        wallet = Wallet.objects.create(business=business)
        old = (
            MigrationExecutor(connection)
            .loader.project_state([("billing", "0002_immutable_ledger")])
            .apps
        )
        order = old.get_model("billing", "PaymentOrder").objects.create(
            wallet_id=wallet.pk,
            client_key=uuid.uuid4(),
            quantity=1,
            amount=1000,
        )
        refund = old.get_model("billing", "Refund").objects.create(
            order_id=order.pk,
            client_key=uuid.uuid4(),
            quantity=1,
            amount=1000,
        )
        current = PaymentOrder.objects.get(pk=order.pk)
        self.assertEqual(current.manual_refunded_amount, 0)
        for name in ("purchase_version", "purchase_hash", "terms_version", "terms_hash"):
            self.assertEqual(getattr(current, name), "")
        current_refund = Refund.objects.get(pk=refund.pk)
        self.assertFalse(current_refund.manual)
        self.assertEqual(current_refund.manual_reference, "")
        self.assertIsNone(current_refund.manual_source_id)
