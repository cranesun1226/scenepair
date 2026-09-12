from django.contrib import admin
from django.utils import timezone

from .models import (
    AccountJob,
    AccountProfile,
    AdvertiserAccount,
    AuditEvent,
    ConsentAcceptance,
    ConsentDocument,
    OwnershipClaim,
    SocialIdentity,
    UnlinkEvent,
)
from .services.ownership import OwnershipError, approve_claim


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(AccountProfile)
class AccountProfileAdmin(ReadOnlyAdmin):
    list_display = [
        "id",
        "display_name",
        "status",
        "withdrawal_reason",
        "last_authenticated_at",
        "created_at",
    ]
    list_filter = ["status", "withdrawal_reason"]
    search_fields = ["id", "display_name"]


@admin.register(AdvertiserAccount)
class AdvertiserAccountAdmin(admin.ModelAdmin):
    list_display = ["id", "owner_user", "seed_preparation_enabled", "seed_billing_enabled", "created_at"]
    list_filter = ["seed_preparation_enabled", "seed_billing_enabled"]
    search_fields = ["id", "owner_user__username"]
    fields = ["id", "owner_user", "seed_preparation_enabled", "seed_billing_enabled", "billing_customer_key", "created_at"]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser or request.user.groups.filter(name="seed_manager").exists()

    def get_readonly_fields(self, request, obj=None):
        fields = ["id", "owner_user", "billing_customer_key", "created_at"]
        if not request.user.is_superuser:
            fields.append("seed_billing_enabled")
        return fields


@admin.register(SocialIdentity)
class SocialIdentityAdmin(ReadOnlyAdmin):
    list_display = ["id", "provider", "masked_subject", "linked_at", "unlinked_at"]

    @admin.display(description="회원번호")
    def masked_subject(self, obj):
        return f"••••{obj.provider_subject[-4:]}" if obj.provider_subject else "—"


@admin.register(ConsentDocument)
class ConsentDocumentAdmin(ReadOnlyAdmin):
    list_display = ["key", "version", "effective_at", "requires_acceptance"]


@admin.register(ConsentAcceptance)
class ConsentAcceptanceAdmin(ReadOnlyAdmin):
    list_display = ["user", "document", "source", "accepted_at"]


@admin.register(OwnershipClaim)
class OwnershipClaimAdmin(admin.ModelAdmin):
    list_display = ["id", "product", "claimant", "status", "created_at", "decided_at"]
    list_filter = ["status"]
    readonly_fields = [
        "product",
        "claimant",
        "status",
        "evidence_reference",
        "decided_by",
        "decision_reason",
        "created_at",
        "decided_at",
    ]
    actions = ["approve_selected", "reject_selected"]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.action(description="선택한 관리 신청 승인")
    def approve_selected(self, request, queryset):
        approved = 0
        for claim in queryset:
            try:
                approve_claim(claim.id, request.user)
                approved += 1
            except OwnershipError:
                continue
        self.message_user(request, f"관리 신청 {approved}건을 승인했습니다.")

    @admin.action(description="선택한 관리 신청 거절")
    def reject_selected(self, request, queryset):
        pending = queryset.filter(status=OwnershipClaim.Status.PENDING)
        count = pending.update(
            status=OwnershipClaim.Status.REJECTED,
            decided_by=request.user,
            decided_at=timezone.now(),
        )
        self.message_user(request, f"관리 신청 {count}건을 거절했습니다.")


@admin.register(AccountJob)
class AccountJobAdmin(ReadOnlyAdmin):
    list_display = ["id", "kind", "status", "attempts", "next_run_at", "completed_at"]
    list_filter = ["kind", "status"]


@admin.register(UnlinkEvent)
class UnlinkEventAdmin(ReadOnlyAdmin):
    list_display = ["id", "app_id", "referrer_type", "received_at", "result_code"]


@admin.register(AuditEvent)
class AuditEventAdmin(ReadOnlyAdmin):
    list_display = ["id", "action", "result_code", "request_id", "created_at"]
