from django.contrib import admin
from django.core.exceptions import PermissionDenied

from .models import (
    ExperimentMetaBinding,
    ExperimentVisitDaily,
    MetaAdAccount,
    MetaCampaign,
    MetaCampaignDaily,
    MetaConnection,
    MetaDeletionRequest,
    MetaSyncCoverage,
    MetaSyncJob,
)
from .services.bindings import invalidate_tracking, verify_tracking


class ReadOnlyMetaAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(MetaConnection)
class MetaConnectionAdmin(ReadOnlyMetaAdmin):
    list_display = ["id", "advertiser", "status", "masked_subject", "last_validated_at"]
    list_filter = ["status"]
    exclude = ["meta_subject", "access_token"]

    @admin.display(description="Meta 사용자")
    def masked_subject(self, obj):
        return f"••••{obj.subject_hmac[-6:]}" if obj.subject_hmac else "—"


@admin.register(MetaAdAccount)
class MetaAdAccountAdmin(ReadOnlyMetaAdmin):
    list_display = ["name", "masked_id", "currency", "timezone_name", "account_status"]

    @admin.display(description="광고 계정")
    def masked_id(self, obj):
        return f"••••{obj.external_id[-4:]}"


@admin.register(MetaCampaign)
class MetaCampaignAdmin(ReadOnlyMetaAdmin):
    list_display = ["name", "masked_id", "effective_status", "objective", "last_seen_at"]

    @admin.display(description="캠페인")
    def masked_id(self, obj):
        return f"••••{obj.external_id[-4:]}"


@admin.register(ExperimentMetaBinding)
class ExperimentMetaBindingAdmin(admin.ModelAdmin):
    list_display = ["experiment", "campaign", "measurement_status", "bound_at", "verified_at"]
    list_filter = ["measurement_status"]
    readonly_fields = [
        "experiment",
        "campaign",
        "tracking_key",
        "bound_at",
        "measurement_status",
        "comparable_from",
        "verified_by",
        "verified_at",
        "invalidated_at",
    ]
    actions = ["mark_verified", "mark_invalid"]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return request.user.has_perm("meta_ads.verify_tracking")

    @admin.action(description="선택한 실험 링크를 확인 완료로 표시")
    def mark_verified(self, request, queryset):
        if not request.user.has_perm("meta_ads.verify_tracking"):
            raise PermissionDenied("Meta 링크 확인 권한이 필요합니다.")
        for binding in queryset:
            verify_tracking(binding.id, request.user)

    @admin.action(description="선택한 실험 링크를 측정 오류로 표시")
    def mark_invalid(self, request, queryset):
        if not request.user.has_perm("meta_ads.verify_tracking"):
            raise PermissionDenied("Meta 링크 확인 권한이 필요합니다.")
        for binding in queryset:
            invalidate_tracking(binding.id, request.user)


@admin.register(MetaSyncJob)
class MetaSyncJobAdmin(ReadOnlyMetaAdmin):
    list_display = ["id", "kind", "status", "attempts", "next_run_at", "error_code"]
    list_filter = ["kind", "status", "error_code"]
    exclude = ["provider_trace_id"]


admin.site.register(MetaCampaignDaily, ReadOnlyMetaAdmin)
admin.site.register(MetaSyncCoverage, ReadOnlyMetaAdmin)
admin.site.register(ExperimentVisitDaily, ReadOnlyMetaAdmin)
admin.site.register(MetaDeletionRequest, ReadOnlyMetaAdmin)
