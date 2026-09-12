from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from billing.models import BillingWebhookInbox
from billing.services.locking import lock_order
from creative_agent.services.storage import delete_bytes, root_path
from seed_enrollment.models import ContractAsset, EnrollmentQuote, Order


class Command(BaseCommand):
    help = "종결 후 90일이 지난 테스트 주문의 개인 내용과 고아 계약 파일을 정리합니다."

    def handle(self, *args, **options):
        now = timezone.now()
        due = Order.objects.filter(
            mode="test", status__in=["refunded", "cancelled", "expired", "payment_failed"],
            terminal_at__lte=now - timedelta(days=90), content_purged_at__isnull=True,
        )
        count = 0
        for order_id in due.values_list("id", flat=True):
            with transaction.atomic():
                order = lock_order(order_id)
                attempt = order.payment_attempt
                if order.status not in {"refunded", "cancelled", "expired", "payment_failed"}:
                    continue
                if attempt.operations.filter(state__in=["queued", "running", "retry", "manual_review"]).exists():
                    continue
                lot = getattr(attempt, "fund_lot", None)
                if lot:
                    balances = list(lot.entries.values("account__kind").annotate(amount=Sum("delta")))
                    if lot.frozen or lot.confirmed_amount != lot.refunded_amount or any(item["amount"] for item in balances):
                        continue
                elif attempt.confirmed_amount:
                    continue
                # 삭제 실패 시 표시를 먼저 지우지 않는다. 재실행으로 남은 파일을 정리한다.
                for asset in order.contract.assets.all():
                    delete_bytes(asset.private_storage_key)
                order.contract.snapshot = {
                    "mode": "test", "currency": "KRW", "execution_authorized": False,
                    "item_count": order.total_amount // 10_000, "total_amount": order.total_amount,
                }
                order.contract.accepted_by = None
                order.contract.save(update_fields=["snapshot", "accepted_by", "updated_at"])
                EnrollmentQuote.objects.filter(pk=order.contract.quote_id).update(snapshot={})
                order.events.update(safe_summary={}, actor=None)
                order.cancellation_note = ""
                order.content_purged_at = now
                order.version += 1
                order.save()
                BillingWebhookInbox.objects.filter(order_id=attempt.provider_order_id).update(
                    payment_key_hash="", transaction_key="", body_hash="",
                )
                attempt.payment_key_ciphertext = ""
                attempt.payment_key_hash = None
                attempt.provider_order_id = f"purged_{attempt.id.hex}"
                attempt.save()
                count += 1
        EnrollmentQuote.objects.filter(contract__isnull=True, expires_at__lte=now - timedelta(days=1)).delete()
        orphan_count = 0
        contract_root = root_path() / "contracts"
        if contract_root.exists():
            for path in contract_root.rglob("*.png"):
                if path.stat().st_mtime > (now - timedelta(days=1)).timestamp():
                    continue
                key = str(path.relative_to(root_path()))
                if not ContractAsset.objects.filter(private_storage_key=key).exists():
                    delete_bytes(key)
                    orphan_count += 1
        self.stdout.write(f"테스트 주문 내용 정리 {count}건 · 고아 계약 파일 {orphan_count}개")
