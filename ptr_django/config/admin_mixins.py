from django.contrib import admin
from django.contrib.admin import helpers
from django.contrib.admin.widgets import AdminSplitDateTime
from django.core.exceptions import PermissionDenied
from django.db import models
from django.template.response import TemplateResponse
from django.urls import reverse
from django.utils.html import format_html


def admin_change_link(obj, label=None):
    """연관 객체를 텍스트가 아니라 실제 Admin 링크로 표시한다."""

    if obj is None:
        return "—"
    opts = obj._meta
    url = reverse(f"admin:{opts.app_label}_{opts.model_name}_change", args=[obj.pk])
    return format_html('<a class="ops-related-link" href="{}">{}</a>', url, label or str(obj))


def status_badge(label, tone="neutral"):
    return format_html(
        '<span class="ops-badge ops-badge--{}">{}</span>',
        tone,
        label or "—",
    )


class AccessibleAdminSplitDateTime(AdminSplitDateTime):
    """Django의 날짜·시간 하위 입력에 각각 접근 가능한 이름을 제공한다."""

    def __init__(self, attrs=None):
        super().__init__(attrs)
        self.widgets[0].attrs.setdefault("aria-label", "날짜")
        self.widgets[1].attrs.setdefault("aria-label", "시각")


class SecureActionsMixin:
    def get_actions(self, request):
        actions = super().get_actions(request)
        # 앞으로 추가되는 액션도 권한 표시를 빠뜨렸다고 조회자에게 열리지 않는다.
        return {
            name: value
            for name, value in actions.items()
            if hasattr(value[0], "allowed_permissions") or self.has_change_permission(request)
        }


class OperationsAdmin(SecureActionsMixin, admin.ModelAdmin):
    """운영 화면 전반의 탐색성과 대용량 목록 기본값."""

    empty_value_display = "—"
    list_per_page = 50
    list_max_show_all = 200
    preserve_filters = True
    save_on_top = True
    show_full_result_count = False
    formfield_overrides = {
        models.DateTimeField: {"widget": AccessibleAdminSplitDateTime},
    }


class ProtectedAdmin(OperationsAdmin):
    """서비스 이력 객체는 Django 삭제 대신 검증된 상태 전이만 허용한다."""

    def has_delete_permission(self, request, obj=None):
        return False

    def get_actions(self, request):
        actions = super().get_actions(request)
        actions.pop("delete_selected", None)
        return actions


class ReadOnlyAdmin(ProtectedAdmin):
    """수집·감사·동의 기록을 수정 없이 조회한다."""

    actions = None

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


class ConfirmActionMixin:
    """영향이 큰 Admin action에 명시적인 2단계 확인을 붙인다."""

    confirmation_template = "admin/confirm_action.html"

    def confirm_action(
        self,
        request,
        queryset,
        *,
        action_name,
        title,
        message,
        confirm_label,
        danger=True,
        force_preview=False,
    ):
        from accounts.admin_security import REASON_CODES, REASONS, audit, require_recent_auth

        if not self.has_change_permission(request):
            raise PermissionDenied
        sensitive = danger or action_name == "force_logout"
        reason = request.POST.get("operation_reason", "")
        error = ""
        if request.POST.get("confirm_action") == action_name and not force_preview:
            if sensitive:
                reauth = require_recent_auth(request, self.admin_site)
                if reauth is not None:
                    return reauth
                if reason not in REASON_CODES:
                    error = "처리 사유를 선택해 주세요."
                else:
                    audit(
                        "sensitive_action",
                        request=request,
                        reason=reason,
                        resource=f"{self.model._meta.label_lower}.{action_name}",
                    )
            if not error:
                return None
        preview_limit = 50
        object_count = queryset.count()
        context = {
            **self.admin_site.each_context(request),
            "title": title,
            "message": message,
            "confirm_label": confirm_label,
            "danger": danger,
            "action_name": action_name,
            "queryset": queryset[:preview_limit],
            "object_count": object_count,
            "preview_limit": preview_limit,
            "selected": request.POST.getlist(helpers.ACTION_CHECKBOX_NAME),
            "select_across": request.POST.get("select_across", "0"),
            "opts": self.model._meta,
            "media": self.media,
            "operation_reasons": REASONS if sensitive else (),
            "operation_reason": reason,
            "reason_error": error,
        }
        request.current_app = self.admin_site.name
        return TemplateResponse(request, self.confirmation_template, context)
