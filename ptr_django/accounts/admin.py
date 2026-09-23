import json

from django.contrib import admin, messages
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count
from django.utils import timezone
from django.utils.html import format_html

from config.admin_mixins import (
    ConfirmActionMixin,
    ProtectedAdmin,
    ReadOnlyAdmin,
    admin_change_link,
    status_badge,
)
from matching.services import log

from .models import KakaoAttempt, KakaoIdentity, WithdrawalRecord
from .services import apply_kakao_unlink, invalidate_sessions, withdraw_user

User = get_user_model()
admin.site.unregister(User)


@admin.register(User)
class MemberAdmin(ConfirmActionMixin, BaseUserAdmin):
    list_display = [
        "username",
        "display_name",
        "role_summary",
        "is_active",
        "kakao_linked",
        "channel_count",
        "date_joined",
    ]
    list_filter = ["is_active", "is_staff", "is_superuser", "date_joined"]
    search_fields = ["username", "first_name", "last_name", "email"]
    ordering = ["-date_joined"]
    date_hierarchy = "date_joined"
    list_per_page = 50
    show_full_result_count = False
    actions = ["force_logout", "withdraw_member", "force_withdraw_member"]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def get_actions(self, request):
        actions = super().get_actions(request)
        actions.pop("delete_selected", None)
        return actions

    def get_readonly_fields(self, request, obj=None):
        fields = list(super().get_readonly_fields(request, obj))
        if not request.user.is_superuser:
            fields.extend(
                [
                    "username",
                    "password",
                    "first_name",
                    "last_name",
                    "email",
                    "is_active",
                    "is_staff",
                    "is_superuser",
                    "groups",
                    "user_permissions",
                ]
            )
        return list(dict.fromkeys(fields))

    def user_change_password(self, request, id, form_url=""):
        if not request.user.is_superuser:
            raise PermissionDenied
        return super().user_change_password(request, id, form_url)

    def get_queryset(self, request):
        queryset = (
            super()
            .get_queryset(request)
            .select_related("kakaoidentity", "businessaccount", "creatorprofile")
            .annotate(_channel_count=Count("channel", distinct=True))
        )
        if not request.user.is_superuser:
            queryset = queryset.filter(is_superuser=False)
        return queryset

    def can_run_member_action(self, request, member, *, allow_superuser=False):
        if member.pk == request.user.pk:
            self.message_user(request, "현재 로그인한 운영자 본인은 처리할 수 없습니다.", messages.WARNING)
            return False
        if member.is_superuser and not allow_superuser:
            self.message_user(request, f"{member}: 최고 관리자 계정은 처리하지 않았습니다.", messages.WARNING)
            return False
        if member.is_staff and not request.user.is_superuser:
            self.message_user(request, f"{member}: 운영자 계정은 최고 관리자만 처리할 수 있습니다.", messages.WARNING)
            return False
        return True

    @admin.display(description="표시 이름", ordering="first_name")
    def display_name(self, obj):
        return obj.get_full_name() or "—"

    @admin.display(description="역할")
    def role_summary(self, obj):
        labels = []
        if obj.is_superuser:
            labels.append(("최고 관리자", "danger"))
        elif obj.is_staff:
            labels.append(("운영자", "primary"))
        if hasattr(obj, "businessaccount"):
            labels.append(("광고주", "neutral"))
        if hasattr(obj, "creatorprofile"):
            labels.append(("인플루언서", "neutral"))
        if not labels:
            labels.append(("일반 회원", "neutral"))
        return format_html(
            "{}", format_html(" ").join(status_badge(label, tone) for label, tone in labels)
        )

    @admin.display(description="카카오 연결", boolean=True)
    def kakao_linked(self, obj):
        identity = getattr(obj, "kakaoidentity", None)
        return bool(identity and identity.linked)

    @admin.display(description="채널", ordering="_channel_count")
    def channel_count(self, obj):
        return obj._channel_count

    @admin.action(description="선택한 회원을 모든 기기에서 로그아웃(확인 필요)")
    def force_logout(self, request, queryset):
        confirmation = self.confirm_action(
            request,
            queryset,
            action_name="force_logout",
            title="선택한 회원을 모든 기기에서 로그아웃할까요?",
            message="현재 로그인 세션을 모두 만료합니다. 회원 데이터와 연결 정보는 유지됩니다.",
            confirm_label="모든 세션 만료",
            danger=False,
        )
        if confirmation:
            return confirmation
        count = 0
        for member in queryset:
            if not self.can_run_member_action(
                request, member, allow_superuser=request.user.is_superuser
            ):
                continue
            invalidate_sessions(member.pk)
            log(request.user, "강제 로그아웃: " + member.username)
            count += 1
        self.message_user(request, f"{count}명의 로그인 세션을 만료했습니다.")

    @admin.action(description="선택한 회원을 탈퇴 처리(확인 필요)")
    def withdraw_member(self, request, queryset):
        confirmation = self.confirm_action(
            request,
            queryset,
            action_name="withdraw_member",
            title="회원 탈퇴를 확정할까요?",
            message=(
                "개인정보와 연결 데이터를 파기하고 계정을 비활성화합니다. "
                "미정산 협업이 있으면 해당 회원은 처리되지 않습니다."
            ),
            confirm_label="검증 후 탈퇴 처리",
        )
        if confirmation:
            return confirmation
        completed = 0
        for member in queryset:
            if not self.can_run_member_action(request, member):
                continue
            try:
                withdraw_user(member.pk, "운영자 처리")
            except ValidationError as exc:
                self.message_user(
                    request, member.username + ": " + " ".join(exc.messages), messages.ERROR
                )
            else:
                completed += 1
                log(request.user, "회원 탈퇴 처리: " + member.username)
        if completed:
            self.message_user(request, f"{completed}명을 탈퇴 처리했습니다.")

    @admin.action(description="선택한 회원을 강제 탈퇴(미정산 우회·확인 필요)")
    def force_withdraw_member(self, request, queryset):
        confirmation = self.confirm_action(
            request,
            queryset,
            action_name="force_withdraw_member",
            title="미정산 협업을 우회해 강제 탈퇴할까요?",
            message=(
                "일반 탈퇴가 막히는 미정산 협업이 있어도 개인정보를 파기합니다. "
                "분쟁·정산 대응에 필요한 거래 골격만 익명 상태로 남습니다."
            ),
            confirm_label="영향을 이해했으며 강제 탈퇴",
        )
        if confirmation:
            return confirmation
        completed = 0
        for member in queryset:
            if not self.can_run_member_action(request, member):
                continue
            try:
                withdraw_user(member.pk, "운영자 강제 처리", force=True)
            except ValidationError as exc:
                self.message_user(
                    request, member.username + ": " + " ".join(exc.messages), messages.ERROR
                )
            else:
                completed += 1
                log(request.user, "회원 강제 탈퇴 처리: " + member.username)
        if completed:
            self.message_user(request, f"{completed}명을 강제 탈퇴 처리했습니다.", messages.WARNING)


@admin.register(KakaoIdentity)
class KakaoIdentityAdmin(ConfirmActionMixin, ProtectedAdmin):
    list_display = ["user_link", "link_badge", "withdrawn_at", "created_at"]
    list_filter = ["linked", ("withdrawn_at", admin.EmptyFieldListFilter), "created_at"]
    search_fields = ["user__username", "user__first_name"]
    date_hierarchy = "created_at"
    fields = [
        "user_link",
        "masked_subject",
        "link_badge",
        "unlinked_at",
        "withdrawn_at",
        "signup_terms_pretty",
        "created_at",
    ]
    readonly_fields = fields
    actions = ["manual_unlink"]

    def has_add_permission(self, request):
        return False

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("user")

    @admin.display(description="회원", ordering="user__username")
    def user_link(self, obj):
        return admin_change_link(obj.user)

    @admin.display(description="식별 해시")
    def masked_subject(self, obj):
        return f"{obj.subject_hash[:8]}…{obj.subject_hash[-6:]}" if obj.subject_hash else "—"

    @admin.display(description="연결 상태", ordering="linked")
    def link_badge(self, obj):
        if obj.withdrawn_at:
            return status_badge("탈퇴", "neutral")
        return status_badge("연결됨", "success") if obj.linked else status_badge("해제됨", "warning")

    @admin.display(description="가입 약관 동의")
    def signup_terms_pretty(self, obj):
        return format_html(
            "<pre class='ops-json'>{}</pre>",
            json.dumps(obj.signup_terms, ensure_ascii=False, indent=2),
        )

    @admin.action(description="선택한 계정의 카카오 연결 해제(확인 필요)")
    def manual_unlink(self, request, queryset):
        confirmation = self.confirm_action(
            request,
            queryset,
            action_name="manual_unlink",
            title="카카오 연결을 해제할까요?",
            message="로그인 연결을 끊고 현재 세션을 만료합니다. 회원 탈퇴와는 다릅니다.",
            confirm_label="카카오 연결 해제",
        )
        if confirmation:
            return confirmation
        completed = 0
        for identity in queryset.select_related("user"):
            if identity.user.is_staff and not request.user.is_superuser:
                self.message_user(
                    request,
                    f"{identity.user}: 운영자 계정의 연결은 최고 관리자만 해제할 수 있습니다.",
                    messages.WARNING,
                )
                continue
            if identity.withdrawn_at:
                self.message_user(
                    request,
                    str(identity.user) + ": 탈퇴한 계정은 처리하지 않았습니다.",
                    messages.WARNING,
                )
                continue
            apply_kakao_unlink(identity.pk)
            completed += 1
            log(request.user, "카카오 연결 해제 처리: " + str(identity.user))
        if completed:
            self.message_user(request, f"{completed}개의 카카오 연결을 해제했습니다.")


@admin.register(KakaoAttempt)
class KakaoAttemptAdmin(ReadOnlyAdmin):
    list_display = ["id", "user_link", "surface", "consumed", "expiry_badge", "created_at"]
    list_filter = ["surface", "consumed", "created_at"]
    search_fields = ["user__username"]
    date_hierarchy = "created_at"
    fields = [
        "id",
        "user_link",
        "surface",
        "masked_state",
        "masked_browser",
        "consumed",
        "expiry_badge",
        "expires_at",
        "created_at",
    ]
    readonly_fields = fields

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("user")

    @admin.display(description="회원")
    def user_link(self, obj):
        return admin_change_link(obj.user)

    @admin.display(description="state 해시")
    def masked_state(self, obj):
        return f"{obj.state_hash[:8]}…"

    @admin.display(description="브라우저 해시")
    def masked_browser(self, obj):
        return f"{obj.browser_hash[:8]}…"

    @admin.display(description="유효 상태")
    def expiry_badge(self, obj):
        if obj.consumed:
            return status_badge("사용 완료", "neutral")
        if obj.expires_at <= timezone.now():
            return status_badge("만료", "warning")
        return status_badge("유효", "success")


@admin.register(WithdrawalRecord)
class WithdrawalRecordAdmin(ReadOnlyAdmin):
    list_display = ["id", "user_link", "created_at", "reason"]
    search_fields = ["user__username", "reason"]
    date_hierarchy = "created_at"
    fields = ["id", "user_link", "masked_subject", "reason", "created_at"]
    readonly_fields = fields

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("user")

    @admin.display(description="회원")
    def user_link(self, obj):
        return admin_change_link(obj.user)

    @admin.display(description="식별 해시")
    def masked_subject(self, obj):
        return f"{obj.subject_hash[:8]}…{obj.subject_hash[-6:]}" if obj.subject_hash else "—"
