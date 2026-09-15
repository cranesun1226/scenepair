from django.contrib import admin

from .models import KakaoIdentity


@admin.register(KakaoIdentity)
class KakaoIdentityAdmin(admin.ModelAdmin):
    list_display = ["user", "linked", "created_at"]
    readonly_fields = ["user", "subject_hash", "linked", "unlinked_at", "created_at"]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
