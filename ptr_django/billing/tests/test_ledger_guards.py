import io
import tempfile
import uuid

from django.core.management import call_command
from django.db import DatabaseError, connection, transaction
from django.db.models import F
from django.test import TransactionTestCase, override_settings

from accounts.models import AdvertiserAccount
from billing.models import LedgerAccount, LedgerEntry, LedgerTransaction
from billing.services.intents import confirm_intent
from billing.services.operations import process_operation
from seed_enrollment.services import create_order, create_quote
from seed_preparation.models import SeedPreparation


@override_settings(
    DEBUG=True,
    SEED_PREPARATION_ENABLED=True,
    BILLING_MODE="test",
    BILLING_PROVIDER="fake",
)
class LedgerDatabaseGuardTests(TransactionTestCase):
    def setUp(self):
        if connection.vendor != "postgresql":
            self.skipTest("PostgreSQL constraint trigger 전용 테스트입니다.")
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
        preparation = self.advertiser.seed_preparations.get(
            status=SeedPreparation.Status.PREPARED
        )
        quote, _created = create_quote(
            self.advertiser,
            preparation.id,
            preparation.current_batch_id,
        )
        self.order, _created = create_order(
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
        operation, _created = confirm_intent(
            self.order,
            {
                "payment_key": "fake_guard_payment",
                "provider_order_id": self.order.payment_attempt.provider_order_id,
                "amount": self.order.total_amount,
            },
        )
        process_operation(operation)

    def test_posted_entry_cannot_be_updated_or_deleted(self):
        entry = LedgerEntry.objects.filter(transaction__order=self.order).first()
        with self.assertRaises(DatabaseError), transaction.atomic():
            LedgerEntry.objects.filter(pk=entry.pk).update(delta=F("delta") + 1)
        with self.assertRaises(DatabaseError), transaction.atomic():
            LedgerEntry.objects.filter(pk=entry.pk).delete()

    def test_unbalanced_transaction_cannot_commit(self):
        account = LedgerAccount.objects.get(
            advertiser=self.advertiser,
            kind=LedgerAccount.Kind.AVAILABLE,
        )
        lot = self.order.payment_attempt.fund_lot
        with self.assertRaises(DatabaseError), transaction.atomic():
            ledger = LedgerTransaction.objects.create(
                business_key=f"invalid:{uuid.uuid4()}",
                kind=LedgerTransaction.Kind.RESERVE,
                order=self.order,
            )
            LedgerEntry.objects.create(
                transaction=ledger,
                account=account,
                lot=lot,
                delta=1,
            )
            LedgerAccount.objects.filter(pk=account.pk).update(balance=F("balance") + 1)
            with connection.cursor() as cursor:
                cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
