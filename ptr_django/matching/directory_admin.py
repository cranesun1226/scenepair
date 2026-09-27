"""기업 조사 정보와 공개 상태를 운영팀이 한 화면에서 관리한다."""

import uuid
from urllib.parse import urlsplit

from django import forms
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Count, Max, Min, Q
from django.forms.models import BaseInlineFormSet
from django.http import HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils.decorators import method_decorator
from django.utils.html import format_html, format_html_join
from django.views.decorators.http import require_GET

from config.admin_mixins import (
    ConfirmActionMixin,
    ProtectedAdmin,
    ReadOnlyAdmin,
    admin_change_link,
    status_badge,
)

from .directory_services import transition_entries
from .logos import normalize_logo
from .models import (
    BusinessAccount,
    CompanyAdvertisingEvidence,
    CompanyDirectoryEntry,
    CompanyDirectoryLogo,
    OperationLog,
)


class DirectoryEntryForm(forms.ModelForm):
    logo_upload = forms.FileField(
        label="로고 업로드",
        required=False,
        help_text="2MB 이하의 정적 PNG·JPEG·WebP. 저장할 때 검증·축소합니다.",
    )
    remove_logo = forms.BooleanField(label="기존 로고 제거", required=False)

    class Meta:
        model = CompanyDirectoryEntry
        fields = ["name", "website", "description", "products", "contact", "internal_note"]

    def clean_logo_upload(self):
        upload = self.cleaned_data.get("logo_upload")
        return normalize_logo(upload) if upload else None

    def clean(self):
        data = super().clean()
        if data.get("logo_upload") and data.get("remove_logo"):
            raise ValidationError("로고 업로드와 제거 중 한 가지를 선택해 주세요.")
        return data


class EvidenceFormSet(BaseInlineFormSet):
    def clean(self):
        super().clean()
        if any(self.errors):
            return
        if self.instance.status == "PUBLISHED" and not self.instance.linked_business_id:
            valid = [
                form
                for form in self.forms
                if form.cleaned_data
                and not form.cleaned_data.get("DELETE")
                and form.cleaned_data.get("url")
            ]
            if not valid:
                raise ValidationError(
                    "공개 중인 기업은 광고 근거가 필요합니다. 먼저 비공개 처리해 주세요."
                )


class EvidenceInline(admin.StackedInline):
    model = CompanyAdvertisingEvidence
    formset = EvidenceFormSet
    fields = [
        "source",
        "url",
        "title",
        "channel_name",
        "published_on",
        "checked_on",
        "candidate",
        "internal_note",
    ]
    extra = 1

    def has_delete_permission(self, request, obj=None):
        # 독립 객체 삭제가 아닌 기업 편집의 일부. 공개 중 마지막 근거는 formset이 보호한다.
        return request.user.has_perm("matching.change_companydirectoryentry")


class DirectoryOperationForm(forms.Form):
    reason = forms.CharField(
        label="작업 사유", max_length=1000, widget=forms.Textarea(attrs={"rows": 3}), required=True
    )

    def __init__(self, *args, action, **kwargs):
        super().__init__(*args, **kwargs)
        if action == "publish":
            self.fields.pop("reason")
        elif action == "link":
            self.fields = {
                "business": forms.ModelChoiceField(
                    label="연결할 가입 광고주",
                    queryset=BusinessAccount.objects.filter(
                        status="REVIEW_APPROVED",
                        user__is_active=True,
                        directory_registered_at__isnull=False,
                        directory_entry__isnull=True,
                    ).order_by("name"),
                    help_text="기업명과 공식 사이트를 비교하고 같은 기업임을 확인해 주세요.",
                    widget=forms.Select(attrs={"class": "ops-business-select"}),
                ),
                **self.fields,
            }
            self.fields["business"].label_from_instance = lambda obj: f"{obj.name} · {obj.website}"


@admin.register(CompanyDirectoryEntry)
class CompanyDirectoryAdmin(ConfirmActionMixin, ProtectedAdmin):
    form = DirectoryEntryForm
    inlines = [EvidenceInline]
    confirmation_template = "admin/directory_confirmation.html"
    change_form_template = "admin/directory_change_form.html"
    list_display = [
        "name",
        "website",
        "status_display",
        "last_checked_on",
        "interest_count",
        "uncontacted_count",
        "next_contact",
        "business_link",
        "updated_by",
        "updated_at",
    ]
    list_filter = ["status", "evidence__source", ("linked_business", admin.EmptyFieldListFilter)]
    search_fields = ["name", "website"]
    ordering = ["-updated_at", "pk"]
    actions = ["publish_entries", "hide_entries"]
    readonly_fields = [
        "status_display",
        "published_at",
        "business_link",
        "linked_by",
        "linked_at",
        "created_by",
        "updated_by",
        "created_at",
        "updated_at",
        "logo_preview",
        "duplicate_candidates",
        "operations_link",
    ]
    fieldsets = [
        (
            "공개 기업 정보",
            {
                "description": "새 기업은 초안으로 저장됩니다. 공개 중인 기업은 저장 즉시 수정 내용이 반영됩니다. 사이트와 광고 근거는 공개에 필수입니다.",
                "fields": [
                    "name",
                    "website",
                    "description",
                    "products",
                    "logo_preview",
                    "logo_upload",
                    "remove_logo",
                ],
            },
        ),
        (
            "공개·계정 연결",
            {
                "fields": [
                    "status_display",
                    "published_at",
                    "duplicate_candidates",
                    "business_link",
                    "linked_by",
                    "linked_at",
                    "operations_link",
                ]
            },
        ),
        (
            "운영 내부 정보",
            {
                "description": "내부 메모와 작업 이력은 인플루언서에게 공개하지 않습니다.",
                "fields": [
                    "contact",
                    "internal_note",
                    "created_by",
                    "updated_by",
                    "created_at",
                    "updated_at",
                ],
            },
        ),
    ]

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .select_related("linked_business", "created_by", "updated_by", "linked_by")
            .annotate(
                _last_checked_on=Max("evidence__checked_on"),
                _interest_count=Count(
                    "offers",
                    filter=Q(offers__source="CREATOR_PITCHED", offers__closed_at=None),
                    distinct=True,
                ),
                _uncontacted_count=Count(
                    "offers",
                    filter=Q(
                        offers__source="CREATOR_PITCHED",
                        offers__closed_at=None,
                        offers__delivered_at=None,
                    ),
                    distinct=True,
                ),
                _next_contact=Min("offers__next_update_at", filter=Q(offers__closed_at=None)),
            )
        )

    def get_fieldsets(self, request, obj=None):
        if (
            self.has_change_permission(request, obj)
            or obj is None
            and self.has_add_permission(request)
        ):
            return self.fieldsets
        return [
            (
                title,
                {
                    **options,
                    "fields": [
                        field
                        for field in options["fields"]
                        if field not in {"logo_upload", "remove_logo"}
                    ],
                },
            )
            for title, options in self.fieldsets
        ]

    def get_object(self, request, object_id, from_field=None):
        obj = super().get_object(request, object_id, from_field)
        if obj and request.method == "POST" and request.path.endswith("/change/"):
            # Django changeform_view wraps the entire parent/inline save in atomic().
            obj = CompanyDirectoryEntry.objects.select_for_update().get(pk=obj.pk)
        return obj

    @admin.display(description="공개 상태")
    def status_display(self, obj):
        return status_badge(
            "가입 계정 연결" if obj.linked_business_id else obj.get_status_display(),
            "success" if obj.status == "PUBLISHED" else "neutral",
        )

    @admin.display(description="광고 이력 확인일", ordering="_last_checked_on")
    def last_checked_on(self, obj):
        return obj._last_checked_on

    @admin.display(description="진행 중 역제안", ordering="_interest_count")
    def interest_count(self, obj):
        return obj._interest_count

    @admin.display(description="미전달", ordering="_uncontacted_count")
    def uncontacted_count(self, obj):
        return obj._uncontacted_count

    @admin.display(description="다음 연락", ordering="_next_contact")
    def next_contact(self, obj):
        return obj._next_contact

    @admin.display(description="연결된 가입 광고주")
    def business_link(self, obj):
        return admin_change_link(obj.linked_business)

    @admin.display(description="현재 로고")
    def logo_preview(self, obj):
        if not obj.pk or not CompanyDirectoryLogo.objects.filter(entry=obj).exists():
            return "—"
        return format_html(
            '<img src="{}" alt="{} 로고" width="64" height="64">',
            reverse("admin:matching_companydirectoryentry_logo", args=[obj.pk]),
            obj.name,
        )

    @admin.display(description="작업 이력")
    def operations_link(self, obj):
        if obj._state.adding:
            return "저장 후 확인할 수 있습니다."
        return format_html(
            '<a href="{}?directory_entry__id__exact={}">운영 이력 보기</a>',
            reverse("admin:matching_operationlog_changelist"),
            obj.pk,
        )

    @admin.display(description="중복·연결 후보")
    def duplicate_candidates(self, obj):
        name = obj.name.strip()
        host = (urlsplit(obj.website).hostname or "").lower().removeprefix("www.")
        if not name and not host:
            return "기업명 또는 사이트를 입력하고 저장하면 후보를 확인할 수 있습니다."
        predicate = Q(name__icontains=name) if name else Q(pk__in=[])
        if host:
            predicate |= Q(website__icontains=host)
        items = list(CompanyDirectoryEntry.objects.filter(predicate).exclude(pk=obj.pk)[:8])
        items += list(BusinessAccount.objects.filter(predicate, user__is_active=True)[:8])
        if not items:
            return "후보 없음"
        return format_html_join(
            " · ", "{}", ((admin_change_link(item, f"{item} · {item.website}"),) for item in items)
        )

    def save_model(self, request, obj, form, change):
        if not change:
            obj.status = "DRAFT"
            obj.created_by = request.user
        obj.updated_by = request.user
        super().save_model(request, obj, form, change)
        content = form.cleaned_data.get("logo_upload")
        if content:
            CompanyDirectoryLogo.objects.update_or_create(
                entry=obj, defaults={"content": content, "version": uuid.uuid4()}
            )
        elif form.cleaned_data.get("remove_logo"):
            CompanyDirectoryLogo.objects.filter(entry=obj).delete()
        OperationLog.objects.create(
            actor=request.user,
            directory_entry=obj,
            action="광고주 기업 수정" if change else "광고주 기업 등록",
        )

    def get_urls(self):
        return [
            path(
                "<uuid:object_id>/preview/",
                self.admin_site.admin_view(self.preview_view),
                name="matching_companydirectoryentry_preview",
            ),
            path(
                "<uuid:object_id>/logo/",
                self.admin_site.admin_view(self.logo_view),
                name="matching_companydirectoryentry_logo",
            ),
            path(
                "<uuid:object_id>/operate/<str:action>/",
                self.admin_site.admin_view(self.operation_view),
                name="matching_companydirectoryentry_operate",
            ),
        ] + super().get_urls()

    @method_decorator(require_GET)
    def logo_view(self, request, object_id):
        if not self.has_view_permission(request):
            raise PermissionDenied
        logo = get_object_or_404(CompanyDirectoryLogo, entry_id=object_id)
        response = HttpResponse(bytes(logo.content), content_type="image/webp")
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response

    @method_decorator(require_GET)
    def preview_view(self, request, object_id):
        obj = get_object_or_404(CompanyDirectoryEntry, pk=object_id)
        if not self.has_view_permission(request, obj):
            raise PermissionDenied
        return TemplateResponse(
            request,
            "admin/directory_preview.html",
            {
                **self.admin_site.each_context(request),
                "opts": self.model._meta,
                "title": f"{obj.name} 공개 미리보기",
                "entry": obj,
                "evidence": obj.evidence.all(),
                "logo": self.logo_preview(obj),
            },
        )

    def operation_view(self, request, object_id, action):
        if request.method not in {"GET", "POST"}:
            return HttpResponse(status=405)
        obj = get_object_or_404(CompanyDirectoryEntry, pk=object_id)
        if not self.has_change_permission(request, obj):
            raise PermissionDenied
        return self.operation_response(
            request, CompanyDirectoryEntry.objects.filter(pk=obj.pk), action, detail=obj
        )

    def operation_response(self, request, queryset, action, detail=None):
        if not self.has_change_permission(request):
            raise PermissionDenied
        labels = {
            "publish": "공개",
            "hide": "비공개",
            "link": "가입 계정 연결",
            "unlink": "가입 계정 연결 해제",
        }
        if action not in labels:
            return HttpResponse(status=404)
        form = DirectoryOperationForm(
            request.POST if request.method == "POST" else None, action=action
        )
        name = f"directory_{action}"
        confirmed = request.method == "POST" and request.POST.get("confirm_action") == name
        if confirmed and form.is_valid():
            try:
                with transaction.atomic():
                    changed = transition_entries(
                        request.user,
                        queryset,
                        action,
                        form.cleaned_data.get("reason", ""),
                        getattr(form.cleaned_data.get("business"), "pk", None),
                    )
                    for obj in queryset:
                        self.log_change(request, obj, f"기업 {labels[action]}")
                self.message_user(request, f"{changed}개 기업을 처리했습니다.", messages.SUCCESS)
                return HttpResponseRedirect(
                    reverse("admin:matching_companydirectoryentry_change", args=[detail.pk])
                    if detail
                    else reverse("admin:matching_companydirectoryentry_changelist")
                )
            except ValidationError as exc:
                form.add_error(None, " ".join(exc.messages))
        # Always build the preview, including errors from a confirmed POST.
        response = self.confirm_action(
            request,
            queryset,
            action_name=name,
            title=f"기업 {labels[action]}",
            message="저장된 기업 정보와 광고 근거를 확인해 주세요. 계정 연결 시 기업 ID와 제안·대화를 유지하여 인증된 담당자에게 인계합니다. 연결 해제 후에는 비공개 상태를 유지합니다.",
            confirm_label=labels[action],
            danger=action != "publish",
            force_preview=True,
        )
        response.context_data.update(
            {"operation_form": form, "directory_targets": queryset[:50], "detail": detail}
        )
        return response

    @admin.action(description="선택한 기업 공개", permissions=["change"])
    def publish_entries(self, request, queryset):
        return self.operation_response(request, queryset, "publish")

    @admin.action(description="선택한 기업 비공개", permissions=["change"])
    def hide_entries(self, request, queryset):
        return self.operation_response(request, queryset, "hide")


@admin.register(CompanyAdvertisingEvidence)
class AdvertisingEvidenceAdmin(ReadOnlyAdmin):
    list_display = ["entry_link", "source", "checked_on", "url"]
    list_filter = ["source", "checked_on"]
    search_fields = ["entry__name", "url"]
    list_select_related = ["entry"]

    @admin.display(description="기업")
    def entry_link(self, obj):
        return admin_change_link(obj.entry)


@admin.register(CompanyDirectoryLogo)
class DirectoryLogoAdmin(ReadOnlyAdmin):
    list_display = ["entry_link", "version"]
    fields = ["entry_link", "version", "preview"]
    readonly_fields = fields
    search_fields = ["entry__name"]
    list_select_related = ["entry"]

    @admin.display(description="기업")
    def entry_link(self, obj):
        return admin_change_link(obj.entry)

    @admin.display(description="로고 미리보기")
    def preview(self, obj):
        return format_html(
            '<img src="{}" alt="{} 로고" width="64" height="64">',
            reverse("admin:matching_companydirectoryentry_logo", args=[obj.entry_id]),
            obj.entry.name,
        )
