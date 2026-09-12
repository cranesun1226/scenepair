import json
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db.models import Sum
from django.utils import timezone

from billing.models import (
    BillingOperation,
    BillingWorkerHeartbeat,
    FundLot,
    LedgerAccount,
    LedgerEntry,
)


class Command(BaseCommand):
    help = "테스트 결제 worker와 원장 정합성을 확인합니다."

    def handle(self, *args, **options):
        now = timezone.now()
        heartbeat = BillingWorkerHeartbeat.objects.filter(name="billing").first()
        worker_stale = bool(BillingOperation.objects.exists() and (
            not heartbeat or heartbeat.last_seen_at < now - timedelta(minutes=5)
        ))
        stale = BillingOperation.objects.filter(state__in=["queued", "running", "retry"], next_run_at__lt=now - timedelta(minutes=30)).count()
        unresolved = BillingOperation.objects.filter(state__in=["running", "retry", "manual_review"], created_at__lt=now - timedelta(hours=24)).count()
        account_errors = 0
        for account in LedgerAccount.objects.all():
            calculated = account.entries.aggregate(value=Sum("delta"))["value"] or 0
            if calculated != account.balance:
                account_errors += 1
        lot_errors = 0
        for lot in FundLot.objects.all():
            balances = LedgerEntry.objects.filter(lot=lot, account__kind__in=["available", "reserved", "refund_pending"]).aggregate(value=Sum("delta"))["value"] or 0
            if lot.confirmed_amount != balances + lot.refunded_amount:
                lot_errors += 1
        payload = {"checked_at": now.isoformat(), "worker_last_heartbeat_at": heartbeat.last_seen_at.isoformat() if heartbeat else None, "worker_stale": worker_stale, "stale_operation_count": stale, "unresolved_24h_count": unresolved, "account_balance_error_count": account_errors, "lot_balance_error_count": lot_errors}
        self.stdout.write(json.dumps(payload, ensure_ascii=False, sort_keys=True))
        if worker_stale or stale or unresolved or account_errors or lot_errors:
            raise SystemExit(1)
