from django.contrib import admin

from billing.services.operator_actions import is_billing_operator

from .models import (
    BillingOperation,
    BillingWebhookInbox,
    FundLot,
    LedgerAccount,
    LedgerEntry,
    LedgerTransaction,
    PaymentAttempt,
    ProviderCancel,
    RefundRequest,
)


class BillingReadOnlyAdmin(admin.ModelAdmin):
    def has_module_permission(self, request):
        return is_billing_operator(request.user)

    def has_view_permission(self, request, obj=None):
        return is_billing_operator(request.user)

    def get_readonly_fields(self, request, obj=None):
        excluded = set(self.exclude or ())
        return tuple(field.name for field in self.model._meta.fields if field.name not in excluded)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(PaymentAttempt)
class PaymentAttemptAdmin(BillingReadOnlyAdmin):
    list_display = ["provider_order_id", "provider", "status", "confirmed_amount", "refunded_amount", "last_verified_at"]
    list_filter = ["provider", "status"]
    exclude = ["payment_key_ciphertext", "payment_key_hash"]


@admin.register(RefundRequest)
class RefundAdmin(BillingReadOnlyAdmin):
    list_display = ["id", "order", "status", "requested_amount", "settled_amount", "requested_at"]
    list_filter = ["status"]


@admin.register(BillingOperation)
class OperationAdmin(BillingReadOnlyAdmin):
    list_display = ["id", "kind", "state", "attempts", "next_run_at", "last_error_code"]
    list_filter = ["kind", "state"]


@admin.register(FundLot, LedgerAccount, LedgerTransaction, LedgerEntry, ProviderCancel, BillingWebhookInbox)
class BillingAuditAdmin(BillingReadOnlyAdmin):
    pass
