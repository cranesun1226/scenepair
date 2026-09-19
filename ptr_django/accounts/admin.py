from django.contrib import admin, messages
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.core.exceptions import ValidationError

from matching.services import log

from .models import KakaoIdentity, WithdrawalRecord
from .services import apply_kakao_unlink, invalidate_sessions, withdraw_user

User = get_user_model()
admin.site.unregister(User)


@admin.register(User)
class MemberAdmin(BaseUserAdmin):
    list_display = ["username", "first_name", "is_active", "kakao_linked", "date_joined"]
    list_filter = ["is_active"]
    search_fields = ["username", "first_name"]
    actions = ["force_logout", "withdraw_member", "force_withdraw_member"]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("kakaoidentity")

    @admin.display(description="카카오 연결", boolean=True)
    def kakao_linked(self, obj):
        identity = getattr(obj, "kakaoidentity", None)
        return bool(identity and identity.linked)

    @admin.action(description="선택한 회원을 모든 기기에서 로그아웃")
    def force_logout(self, request, queryset):
        for member in queryset:
            invalidate_sessions(member.pk)
            log(request.user, "강제 로그아웃: " + member.username)

    @admin.action(description="선택한 회원을 탈퇴 처리(즉시 확정)")
    def withdraw_member(self, request, queryset):
        for member in queryset:
            try:
                withdraw_user(member.pk, "운영자 처리")
            except ValidationError as exc:
                self.message_user(
                    request, member.username + ": " + " ".join(exc.messages), messages.ERROR
                )
            else:
                log(request.user, "회원 탈퇴 처리: " + member.username)

    @admin.action(description="선택한 회원을 강제 탈퇴 처리(미정산 협업 우회)")
    def force_withdraw_member(self, request, queryset):
        for member in queryset:
            try:
                withdraw_user(member.pk, "운영자 강제 처리", force=True)
            except ValidationError as exc:
                self.message_user(
                    request, member.username + ": " + " ".join(exc.messages), messages.ERROR
                )
            else:
                log(request.user, "회원 강제 탈퇴 처리: " + member.username)


@admin.register(KakaoIdentity)
class KakaoIdentityAdmin(admin.ModelAdmin):
    list_display = ["user", "linked", "withdrawn_at", "created_at"]
    list_filter = ["linked"]
    search_fields = ["user__username"]
    readonly_fields = [
        "user",
        "subject_hash",
        "linked",
        "unlinked_at",
        "withdrawn_at",
        "created_at",
    ]
    actions = ["manual_unlink"]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.action(description="선택한 계정의 카카오 연결 해제")
    def manual_unlink(self, request, queryset):
        for identity in queryset:
            if identity.withdrawn_at:
                self.message_user(
                    request,
                    str(identity.user) + ": 탈퇴한 계정은 처리하지 않았습니다.",
                    messages.WARNING,
                )
                continue
            apply_kakao_unlink(identity.pk)
            log(request.user, "카카오 연결 해제 처리: " + str(identity.user))


@admin.register(WithdrawalRecord)
class WithdrawalRecordAdmin(admin.ModelAdmin):
    list_display = ["user", "created_at", "reason"]
    search_fields = ["user__username"]
    readonly_fields = ["user", "subject_hash", "reason", "created_at"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
