from django.contrib import admin

from .models import (
    BillingEvent,
    ContractAsset,
    Enrollment,
    EnrollmentContract,
    EnrollmentQuote,
    Order,
)


class ReadOnlyAdmin(admin.ModelAdmin):
    def get_readonly_fields(self, request, obj=None):
        return tuple(field.name for field in self.model._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Order)
class OrderAdmin(ReadOnlyAdmin):
    list_display = ["id", "mode", "status", "total_amount", "last_checked_at", "created_at"]
    list_filter = ["mode", "status"]
    search_fields = ["id", "payment_attempt__provider_order_id"]


@admin.register(Enrollment)
class EnrollmentAdmin(ReadOnlyAdmin):
    list_display = ["id", "cohort", "cohort_version", "status", "amount", "queued_at"]
    list_filter = ["status", "cohort"]


@admin.register(EnrollmentQuote, EnrollmentContract, ContractAsset, BillingEvent)
class EnrollmentAuditAdmin(ReadOnlyAdmin):
    pass
