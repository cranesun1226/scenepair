from django.contrib import admin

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
class ExperimentMetaBindingAdmin(ReadOnlyMetaAdmin):
    list_display = ["experiment", "campaign", "measurement_status", "bound_at", "verified_at"]
    list_filter = ["measurement_status"]


@admin.register(MetaSyncJob)
class MetaSyncJobAdmin(ReadOnlyMetaAdmin):
    list_display = ["id", "kind", "status", "attempts", "next_run_at", "error_code"]
    list_filter = ["kind", "status", "error_code"]
    exclude = ["provider_trace_id"]


admin.site.register(MetaCampaignDaily, ReadOnlyMetaAdmin)
admin.site.register(MetaSyncCoverage, ReadOnlyMetaAdmin)
admin.site.register(ExperimentVisitDaily, ReadOnlyMetaAdmin)
admin.site.register(MetaDeletionRequest, ReadOnlyMetaAdmin)
