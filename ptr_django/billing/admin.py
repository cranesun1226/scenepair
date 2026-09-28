from django.contrib import admin, messages

from config.admin_mixins import OperationsAdmin, ReadOnlyAdmin
from matching.models import OperationLog

from .audit import audit_wallet
from .models import (
    ChannelAccess,
    CreditAllocation,
    CreditEntry,
    PaymentOrder,
    Refund,
    SearchLimit,
    UnlockQuote,
    Wallet,
    WebhookNotice,
)
from .services import process_refund, recover_order


class FinancialAdmin(OperationsAdmin):
    """금융 상태는 입력 폼으로 수정하지 않고 감사되는 복구 동작만 허용한다."""
    exclude = ()

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def get_readonly_fields(self, request, obj=None):
        return [f.name for f in self.model._meta.fields if f.name not in self.exclude]

    def get_actions(self, request):
        actions = super().get_actions(request)
        actions.pop("delete_selected", None)
        return actions


@admin.register(PaymentOrder)
class PaymentOrderAdmin(FinancialAdmin):
    exclude = ("payment_key_encrypted", "payment_key_hash", "receipt_url")
    list_display = ("id", "wallet", "quantity", "status", "remaining", "reserved", "refunded_amount", "error_code")
    list_filter = ("status",)
    search_fields = ("=id",)
    list_select_related = ("wallet__business",)
    actions = ("reconcile_orders",)

    @admin.action(description="토스 조회로 결제 상태 복구", permissions=["change"])
    def reconcile_orders(self, request, queryset):
        for order in queryset[:50]:
            recover_order(order.pk)
            OperationLog.objects.create(actor=request.user, action="크레딧 결제 복구", reason=str(order.pk))
        self.message_user(request, "결제 상태를 조회했습니다.", messages.SUCCESS)


@admin.register(Refund)
class RefundAdmin(FinancialAdmin):
    list_display = ("id", "order", "quantity", "status", "error_code", "created_at")
    list_filter = ("status",)
    actions = ("reconcile_refunds",)

    @admin.action(description="토스 조회·멱등 취소로 환불 복구", permissions=["change"])
    def reconcile_refunds(self, request, queryset):
        for refund in queryset[:50]:
            process_refund(refund.pk)
            OperationLog.objects.create(actor=request.user, action="크레딧 환불 복구", reason=str(refund.pk))
        self.message_user(request, "환불 상태를 조회했습니다.", messages.SUCCESS)


@admin.register(Wallet)
class WalletAdmin(FinancialAdmin):
    list_display = ("id", "business", "balance", "reserved", "review_required")
    list_filter = ("review_required",)
    readonly_fields = ("id", "business", "balance", "reserved", "review_required", "updated_at")
    actions = ("audit_balances",)

    @admin.action(description="원장·충전 잔량·환불 예약 점검", permissions=["change"])
    def audit_balances(self, request, queryset):
        for wallet in queryset[:50]:
            issues = audit_wallet(wallet.pk, request.user)
            OperationLog.objects.create(actor=request.user, action="크레딧 원장 점검", reason=f"{wallet.pk} {','.join(issues) or 'OK'}")
        self.message_user(request, "점검을 마쳤습니다. 불일치 지갑은 신규 사용을 차단했습니다.", messages.SUCCESS)


@admin.register(CreditEntry)
class LedgerAdmin(ReadOnlyAdmin):
    list_display = ("id", "wallet", "kind", "delta", "reserved_delta", "balance_after", "created_at")
    list_filter = ("kind",)
    readonly_fields = tuple(f.name for f in CreditEntry._meta.fields)


@admin.register(ChannelAccess, UnlockQuote, CreditAllocation, SearchLimit, WebhookNotice)
class BillingHistoryAdmin(ReadOnlyAdmin):
    def get_readonly_fields(self, request, obj=None):
        return [f.name for f in self.model._meta.fields]
