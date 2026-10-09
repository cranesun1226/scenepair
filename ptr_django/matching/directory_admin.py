"""기업 조사 정보와 공개 상태를 운영팀이 한 화면에서 관리한다."""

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
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_GET, require_http_methods

from accounts.admin_security import REASON_CODES, audit, require_admin_session
from accounts.models import AdminCredential
from compliance.advertiser_policy import advertiser_write
from config.admin_mixins import (
    ConfirmActionMixin,
    ProtectedAdmin,
    ReadOnlyAdmin,
    admin_change_link,
    status_badge,
)

from .directory_services import require_directory_manager, transition_entries
from .logo_application import read_application, require_application_session, sign_application
from .logo_candidates import application_snapshot, transition_logo_candidates
from .logos import normalize_logo
from .models import (
    BusinessAccount,
    CompanyAdvertisingEvidence,
    CompanyDirectoryDeletion,
    CompanyDirectoryEntry,
    CompanyDirectoryLogo,
    CompanyIdentityHandoffReview,
    CompanyLogoCandidate,
    CompanyLogoReview,
    OperationLog,
)


class DirectoryEntryForm(forms.ModelForm):
    logo_upload = forms.FileField(
        label="로고 후보 파일",
        required=False,
        help_text="2MB 이하의 정적 PNG·JPEG·WebP. 후보로만 저장하며 검수·적용 전에는 공개 로고가 바뀌지 않습니다.",
    )
    logo_source_url = forms.URLField(label="후보 원본 이미지 URL", max_length=1000, required=False)
    logo_source_page = forms.URLField(
        label="후보 공식 출처 페이지", max_length=1000, required=False
    )
    logo_usage_conditions = forms.CharField(
        label="후보 사용 조건·제한", max_length=2000, required=False, widget=forms.Textarea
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
        if data.get("remove_logo") and self.instance.status == "PUBLISHED":
            raise ValidationError("공개 기업 로고는 필수입니다. 검수된 로고로 교체해 주세요.")
        if data.get("logo_upload") and data.get("remove_logo"):
            raise ValidationError("로고 업로드와 제거 중 한 가지를 선택해 주세요.")
        if data.get("logo_upload"):
            candidate = CompanyLogoCandidate(
                source_url=data.get("logo_source_url", ""),
                source_page_url=data.get("logo_source_page", ""),
            )
            if not candidate.source_url or not candidate.source_page_url:
                raise ValidationError(
                    "후보 원본 이미지와 공식 출처 페이지 URL을 모두 입력해 주세요."
                )
            try:
                candidate.clean()
            except ValidationError as exc:
                raise ValidationError(exc.messages) from exc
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

    def __init__(self, *args, action, entry=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.entry = entry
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
            if entry and entry.origin == CompanyDirectoryEntry.Origin.YOUTUBE:
                from .identity_handoff import handoff_fields, handoff_fingerprint

                self.fields.update(handoff_fields(fingerprint=handoff_fingerprint(entry)))

    def clean(self):
        data = super().clean()
        if (
            self.entry
            and self.entry.origin == CompanyDirectoryEntry.Origin.YOUTUBE
            and data.get("business")
        ):
            from .identity_handoff import handoff_intent

            if not data.get("handoff_fingerprint"):
                raise ValidationError("기업 확인 화면을 새로 열고 인계 내용을 확인해 주세요.")
            data["identity_handoff"] = handoff_intent(self.entry, data["business"], data)
        return data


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
    actions = ["publish_entries", "hide_entries", "remove_logo_free_profiles"]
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
        "logo_candidates_link",
        "duplicate_candidates",
        "operations_link",
    ]
    fieldsets = [
        (
            "공개 기업 정보",
            {
                "description": "새 기업은 초안으로 저장됩니다. 공개 중인 기업은 저장 즉시 수정 내용이 반영됩니다. 공식 자료 인계 기업은 승인 내용·근거·로고가 바뀌면 초안으로 돌아가 재공개 검수가 필요합니다. 사이트와 광고 근거는 공개에 필수입니다.",
                "fields": [
                    "name",
                    "website",
                    "description",
                    "products",
                    "logo_preview",
                    "logo_upload",
                    "logo_source_url",
                    "logo_source_page",
                    "logo_usage_conditions",
                    "logo_candidates_link",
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
                        if field
                        not in {
                            "logo_upload",
                            "logo_source_url",
                            "logo_source_page",
                            "logo_usage_conditions",
                            "remove_logo",
                        }
                    ],
                },
            )
            for title, options in self.fieldsets
        ]

    def changeform_view(self, request, object_id=None, form_url="", extra_context=None):
        try:
            with advertiser_write():
                return super().changeform_view(request, object_id, form_url, extra_context)
        except ValidationError as exc:
            self.message_user(request, " ".join(exc.messages), messages.ERROR)
            return HttpResponseRedirect(request.path)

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

    @admin.display(description="로고 후보 검수")
    def logo_candidates_link(self, obj):
        if not obj.pk:
            return "기업 저장 후 후보를 등록할 수 있습니다."
        return format_html(
            '<a href="{}?entry__id__exact={}">출처·사용 조건과 후보 보기</a>',
            reverse("admin:matching_companylogocandidate_changelist"),
            obj.pk,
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
            CompanyLogoCandidate.objects.create(
                entry=obj,
                content=content,
                source_url=form.cleaned_data["logo_source_url"],
                source_page_url=form.cleaned_data["logo_source_page"],
                usage_conditions=form.cleaned_data["logo_usage_conditions"],
                created_by=request.user,
            )
            self.message_user(
                request, "로고 후보를 저장했습니다. 출처·사용 범위를 검토하고 별도로 적용해 주세요."
            )
        elif form.cleaned_data.get("remove_logo"):
            CompanyDirectoryLogo.objects.filter(entry=obj).delete()
        OperationLog.objects.create(
            actor=request.user,
            directory_entry=obj,
            action="광고주 기업 수정" if change else "광고주 기업 등록",
        )

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        current = CompanyDirectoryEntry.objects.get(pk=form.instance.pk)
        if current.status == "DRAFT" and hasattr(current, "official_source_candidate"):
            self.message_user(
                request,
                "공식 자료 승인 묶음과 현재 내용을 확인한 뒤 별도로 공개해 주세요. 초안은 탐색에 노출되지 않습니다.",
                messages.WARNING,
            )

    def get_urls(self):
        return [
            path(
                "remove-confirm/",
                self.admin_site.admin_view(self.removal_confirmation_view),
                name="matching_companydirectoryentry_remove_confirm",
            ),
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

    def get_actions(self, request):
        actions = super().get_actions(request)
        if not request.user.has_perm("matching.delete_companydirectoryentry"):
            actions.pop("remove_logo_free_profiles", None)
        return actions

    @admin.action(
        description="선택한 미가입·무로고 사실 소개 기업 삭제 확인", permissions=["change"]
    )
    def remove_logo_free_profiles(self, request, queryset):
        from .directory_removal import removal_snapshot, require_removal_manager, sign_removal

        require_removal_manager(request.user)
        require_admin_session(request)
        if request.POST.get("select_across", "0") != "0":
            raise PermissionDenied("삭제 대상은 목록에서 개별 선택해 주세요.")
        try:
            snapshot = removal_snapshot(queryset.values_list("pk", flat=True))
        except ValidationError as exc:
            self.message_user(request, " ".join(exc.messages), messages.ERROR)
            return None
        return TemplateResponse(
            request,
            "admin/directory_removal.html",
            {
                **self.admin_site.each_context(request),
                "opts": self.model._meta,
                "title": "미가입·무로고 기업 영구 삭제 확인",
                "rows": snapshot,
                "token": sign_removal(request, snapshot),
                "confirmation_url": reverse("admin:matching_companydirectoryentry_remove_confirm"),
                "cancel_url": reverse("admin:matching_companydirectoryentry_changelist"),
            },
        )

    @method_decorator(require_http_methods(["POST"]))
    @method_decorator(sensitive_post_parameters())
    def removal_confirmation_view(self, request):
        from .directory_removal import read_removal, remove_confirmed, require_removal_manager

        require_removal_manager(request.user)
        require_admin_session(request)
        token = request.POST.get("removal_token", "")
        data = read_removal(request, token)
        if (
            request.POST.get("confirmation") != "영구 삭제"
            or request.POST.get("preserve_history") != "yes"
            or sorted(request.POST.getlist("_selected_action")) != sorted(data["ids"])
            or request.POST.get("select_across", "0") != "0"
        ):
            raise PermissionDenied("확인한 정확한 대상 목록과 삭제·감사 보존 확인이 필요합니다.")
        try:
            with transaction.atomic():
                archives = remove_confirmed(request, token, request.POST.get("reason", ""))
                audit(
                    "sensitive_action",
                    request=request,
                    reason="policy",
                    resource="matching.companydirectoryentry.remove_logo_free_profiles",
                )
        except ValidationError as exc:
            self.message_user(request, " ".join(exc.messages), messages.ERROR)
            return HttpResponseRedirect(reverse("admin:matching_companydirectoryentry_changelist"))
        self.message_user(
            request,
            f"{len(archives)}개 기업을 삭제했습니다. 검수·감사 이력은 기업 삭제 기록에 보존했습니다.",
        )
        return HttpResponseRedirect(reverse("admin:matching_companydirectorydeletion_changelist"))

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
            request.POST if request.method == "POST" else None,
            action=action,
            entry=detail if action == "link" else None,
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
                        handoff=form.cleaned_data.get("identity_handoff"),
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


@admin.register(CompanyDirectoryDeletion)
class DirectoryDeletionAdmin(ReadOnlyAdmin):
    list_display = ["name", "original_company_id", "actor", "created_at"]
    search_fields = ["name", "original_company_id"]
    readonly_fields = [
        "original_company_id",
        "name",
        "snapshot",
        "digest",
        "actor",
        "reason",
        "created_at",
        "candidate_link",
        "operations_link",
    ]
    fields = readonly_fields

    @admin.display(description="보존된 공식 자료 후보·검수")
    def candidate_link(self, obj):
        return admin_change_link(getattr(obj, "official_candidate", None))

    @admin.display(description="보존된 운영 이력")
    def operations_link(self, obj):
        return format_html(
            '<a href="{}?deleted_directory__id__exact={}">운영 이력 {}개</a>',
            reverse("admin:matching_operationlog_changelist"),
            obj.pk,
            obj.operation_logs.count(),
        )


@admin.register(CompanyDirectoryLogo)
class DirectoryLogoAdmin(ReadOnlyAdmin):
    list_display = ["entry_link", "version"]
    fields = ["entry_link", "version", "preview", "review_record"]
    readonly_fields = fields
    search_fields = ["entry__name"]
    list_select_related = ["entry"]

    @admin.display(description="기업")
    def entry_link(self, obj):
        return admin_change_link(obj.entry)

    @admin.display(description="현재 버전의 후보 검수 기록")
    def review_record(self, obj):
        candidate = CompanyLogoCandidate.objects.filter(
            entry_id=obj.entry_id,
            applied_version=obj.version,
            status=CompanyLogoCandidate.Status.APPLIED,
        ).first()
        return (
            admin_change_link(candidate)
            if candidate
            else "기존 등록 경로의 로고입니다. 후보 권리 검수 기록으로 간주하지 않습니다."
        )

    @admin.display(description="로고 미리보기")
    def preview(self, obj):
        return format_html(
            '<img src="{}" alt="{} 로고" width="64" height="64">',
            reverse("admin:matching_companydirectoryentry_logo", args=[obj.entry_id]),
            obj.entry.name,
        )


class LogoCandidateForm(forms.ModelForm):
    image_file = forms.FileField(
        label="후보 이미지 파일",
        required=False,
        help_text="정적 PNG·JPEG·WebP, 최대 2MB. URL을 입력해도 서버가 파일을 내려받지 않습니다.",
    )

    class Meta:
        model = CompanyLogoCandidate
        fields = [
            "entry",
            "source_url",
            "source_page_url",
            "usage_conditions",
            "rights_status",
            "rights_basis",
        ]

    def clean_image_file(self):
        upload = self.cleaned_data.get("image_file")
        return normalize_logo(upload) if upload else None


@admin.register(CompanyLogoCandidate)
class LogoCandidateAdmin(ConfirmActionMixin, ProtectedAdmin):
    form = LogoCandidateForm
    list_display = ["entry_link", "status", "rights_status", "created_at", "reviewed_at"]
    list_filter = ["status", "rights_status"]
    search_fields = ["entry__name", "source_url", "source_page_url"]
    list_select_related = ["entry", "created_by", "reviewed_by"]
    readonly_fields = [
        "preview",
        "status",
        "created_by",
        "created_at",
        "reviewed_by",
        "reviewed_at",
        "approved_review",
        "review_history",
        "applied_at",
        "applied_version",
    ]
    fields = [
        "entry",
        "preview",
        "image_file",
        "source_url",
        "source_page_url",
        "usage_conditions",
        "rights_status",
        "rights_basis",
        *readonly_fields[1:],
    ]
    actions = ["approve_candidates", "apply_candidates", "reject_candidates"]

    @admin.display(description="기업")
    def entry_link(self, obj):
        return admin_change_link(obj.entry)

    @admin.display(description="승인 당시 검수 기록")
    def review_history(self, obj):
        if not obj.pk:
            return "—"
        return (
            format_html_join(
                " · ", "{}", ((admin_change_link(review),) for review in obj.reviews.all())
            )
            or "—"
        )

    def has_change_permission(self, request, obj=None):
        return super().has_change_permission(request, obj) and (
            obj is None or obj.status != CompanyLogoCandidate.Status.APPLIED
        )

    def get_readonly_fields(self, request, obj=None):
        return [*self.readonly_fields, "entry"] if obj else self.readonly_fields

    def get_fields(self, request, obj=None):
        return [
            field
            for field in self.fields
            if field != "image_file" or self.has_change_permission(request, obj)
        ]

    @admin.display(description="후보 미리보기 · 공개 적용 전")
    def preview(self, obj):
        if not obj or not obj.content:
            return "후보 파일이 없습니다. 출처 URL만 저장되어 있으며 공개 로고는 바뀌지 않습니다."
        return format_html(
            '<img src="{}" alt="{} 로고 후보" width="300" height="120" style="object-fit:contain;background:#eee;padding:12px">',
            reverse("admin:matching_companylogocandidate_preview", args=[obj.pk]),
            obj.entry.name,
        )

    def get_urls(self):
        return [
            path(
                "apply-confirm/",
                self.admin_site.admin_view(self.apply_confirmation_view),
                name="matching_companylogocandidate_apply_confirm",
            ),
            path(
                "<uuid:object_id>/preview/",
                self.admin_site.admin_view(self.preview_view),
                name="matching_companylogocandidate_preview",
            ),
        ] + super().get_urls()

    def application_page(self, request, queryset, token):
        response = self.confirm_action(
            request,
            queryset,
            action_name="apply_candidates",
            title="검수 후보를 로고에 적용",
            message="확인한 후보를 적용하면 기존 기업 로고가 교체됩니다. 공식 자료 인계 기업의 승인 묶음과 달라진 로고는 재공개 검수가 필요합니다. 계정 연결·협업 의사는 별도로 확인합니다.",
            confirm_label="검수 로고 적용",
            force_preview=True,
        )
        response.template_name = "admin/logo_application.html"
        response.context_data.update(
            {
                "confirmation_url": reverse("admin:matching_companylogocandidate_apply_confirm"),
                "application_token": token,
                "selected": [str(item.pk) for item in queryset],
                "select_across": "0",
            }
        )
        return response

    @method_decorator(require_http_methods(["GET", "POST"]))
    @method_decorator(sensitive_post_parameters())
    @method_decorator(sensitive_variables())
    def apply_confirmation_view(self, request):
        require_directory_manager(request.user)
        if not self.has_change_permission(request):
            raise PermissionDenied
        if request.method == "GET":
            self.message_user(
                request,
                "로고 후보 목록에서 대상과 검수 내용을 다시 확인해 주세요. 이전 요청은 자동으로 적용되지 않습니다.",
                level=messages.WARNING,
            )
            return HttpResponseRedirect(reverse("admin:matching_companylogocandidate_changelist"))
        try:
            return self.apply_confirmed_selection(request)
        except PermissionDenied:
            return TemplateResponse(
                request,
                "admin/logo_application_recovery.html",
                {
                    **self.admin_site.each_context(request),
                    "opts": self.model._meta,
                    "title": "로고 적용을 완료하지 못했습니다",
                },
                status=403,
            )

    def apply_confirmed_selection(self, request):
        data = read_application(request, request.POST.get("application_token", ""))
        if (
            request.POST.get("action") != "apply_candidates"
            or request.POST.get("confirm_action") != "apply_candidates"
        ):
            raise PermissionDenied
        ids = [item["candidate"] for item in data["snapshot"]]
        if (
            sorted(request.POST.getlist("_selected_action")) != sorted(ids)
            or request.POST.get("select_across", "0") != "0"
        ):
            raise PermissionDenied
        queryset = CompanyLogoCandidate.objects.filter(pk__in=ids)
        try:
            if application_snapshot(queryset) != data["snapshot"]:
                raise ValidationError(
                    "확인한 로고 후보가 변경되었습니다. 목록에서 다시 확인해 주세요."
                )
        except ValidationError as exc:
            raise PermissionDenied(" ".join(exc.messages)) from exc
        reason = data["reason"] or request.POST.get("operation_reason", "")
        if data["reason"] and request.POST.get("operation_reason", reason) != reason:
            raise PermissionDenied
        if reason not in REASON_CODES:
            response = self.application_page(request, queryset, request.POST["application_token"])
            response.context_data["reason_error"] = "처리 사유를 선택해 주세요."
            return response
        try:
            with transaction.atomic():
                credential = (
                    AdminCredential.objects.select_for_update().filter(user=request.user).first()
                )
                if credential is None:
                    raise PermissionDenied
                require_application_session(request, credential)
                actor = credential.user

                def check_session():
                    actor.refresh_from_db(fields=["is_active", "is_staff", "is_superuser"])
                    for cache_name in ("_perm_cache", "_user_perm_cache", "_group_perm_cache"):
                        actor.__dict__.pop(cache_name, None)
                    require_application_session(request, credential)
                    require_directory_manager(actor)
                    if not actor.has_perm("matching.change_companylogocandidate"):
                        raise PermissionDenied

                check_session()
                # 후보 잠금 안에서 동일한 검수 지문을 재검증한다. APPLIED는 재실행을 거부한다.
                count = transition_logo_candidates(
                    actor,
                    queryset,
                    "apply",
                    expected_snapshot=data["snapshot"],
                    session_guard=check_session,
                )
                audit(
                    "sensitive_action",
                    request=request,
                    reason=reason,
                    resource="matching.companylogocandidate.apply_candidates",
                )
        except ValidationError as exc:
            raise PermissionDenied(" ".join(exc.messages)) from exc
        self.message_user(request, f"{count}개 후보를 처리했습니다.")
        return HttpResponseRedirect(reverse("admin:matching_companylogocandidate_changelist"))

    @method_decorator(require_GET)
    def preview_view(self, request, object_id):
        candidate = get_object_or_404(CompanyLogoCandidate, pk=object_id)
        if not self.has_view_permission(request, candidate):
            raise PermissionDenied
        if not candidate.content:
            return HttpResponse(status=404)
        response = HttpResponse(bytes(candidate.content), content_type="image/webp")
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response

    def save_model(self, request, obj, form, change):
        require_directory_manager(request.user)
        if change:
            CompanyDirectoryEntry.objects.select_for_update().get(pk=obj.entry_id)
            current = CompanyLogoCandidate.objects.select_for_update().get(pk=obj.pk)
            if current.status == CompanyLogoCandidate.Status.APPLIED:
                raise PermissionDenied
            if not form.has_changed():
                return
        else:
            obj.created_by = request.user
        content = form.cleaned_data.get("image_file")
        if content:
            obj.content = content
        if form.has_changed():
            obj.status = CompanyLogoCandidate.Status.PENDING
            obj.reviewed_by, obj.reviewed_at = None, None
            obj.approved_review = None
        super().save_model(request, obj, form, change)
        OperationLog.objects.create(
            actor=request.user,
            directory_entry=obj.entry,
            action="로고 후보 수정" if change else "로고 후보 등록",
            reason=str(obj.pk),
        )

    def transition(self, request, queryset, action, action_name, title, message, confirm_label):
        if action == "apply":
            require_directory_manager(request.user)
            if not self.has_change_permission(request):
                raise PermissionDenied
            try:
                snapshot = application_snapshot(queryset)
            except ValidationError as exc:
                self.message_user(request, " ".join(exc.messages), level=messages.ERROR)
                return None
            return self.application_page(request, queryset, sign_application(request, snapshot))
        response = self.confirm_action(
            request,
            queryset,
            action_name=action_name,
            title=title,
            message=message,
            confirm_label=confirm_label,
            danger=action == "apply",
        )
        if response is not None:
            return response
        try:
            count = transition_logo_candidates(request.user, queryset, action)
            self.message_user(request, f"{count}개 후보를 처리했습니다.")
        except ValidationError as exc:
            self.message_user(request, " ".join(exc.messages), level=messages.ERROR)

    @admin.action(description="선택한 후보 적용 승인 (공개 반영 안 함)", permissions=["change"])
    def approve_candidates(self, request, queryset):
        return self.transition(
            request,
            queryset,
            "approve",
            "approve_candidates",
            "사용 범위 검토 후 적용 승인",
            "원본·공식 출처·사용 조건과 판단 근거를 확인합니다. 승인만으로 공개 로고가 바뀌지는 않습니다.",
            "적용 승인 기록",
        )

    @admin.action(description="승인된 후보를 기업 로고에 적용", permissions=["change"])
    def apply_candidates(self, request, queryset):
        return self.transition(
            request,
            queryset,
            "apply",
            "apply_candidates",
            "검수 후보를 로고에 적용",
            "기업마다 한 후보를 선택하세요. 적용하면 기존 기업 로고가 교체됩니다. 공식 자료 인계 기업의 승인 묶음과 달라진 로고는 재공개 검수가 필요합니다. 계정 연결·협업 의사는 별도로 확인합니다.",
            "검수 로고 적용",
        )

    @admin.action(description="선택한 후보 제외", permissions=["change"])
    def reject_candidates(self, request, queryset):
        return self.transition(
            request,
            queryset,
            "reject",
            "reject_candidates",
            "로고 후보 제외",
            "후보와 출처 기록은 보존합니다. 현재 공개 로고는 바뀌지 않습니다.",
            "후보 제외",
        )


@admin.register(CompanyLogoReview)
class LogoReviewAdmin(ReadOnlyAdmin):
    list_display = ["candidate_link", "reviewed_by", "reviewed_at", "content_sha256"]
    list_select_related = ["candidate__entry", "reviewed_by"]
    fields = [
        "candidate_link",
        "preview",
        "content_sha256",
        "source_url",
        "source_page_url",
        "usage_conditions",
        "rights_status",
        "rights_basis",
        "reviewed_by",
        "reviewed_at",
    ]
    readonly_fields = fields

    @admin.display(description="후보")
    def candidate_link(self, obj):
        return admin_change_link(obj.candidate)

    @admin.display(description="승인 당시 이미지")
    def preview(self, obj):
        return format_html(
            '<img src="{}" alt="승인 당시 로고 후보" width="300" height="120" style="object-fit:contain;background:#eee;padding:12px">',
            reverse("admin:matching_companylogoreview_preview", args=[obj.pk]),
        )

    def get_urls(self):
        return [
            path(
                "<uuid:object_id>/preview/",
                self.admin_site.admin_view(self.preview_view),
                name="matching_companylogoreview_preview",
            )
        ] + super().get_urls()

    @method_decorator(require_GET)
    def preview_view(self, request, object_id):
        review = get_object_or_404(CompanyLogoReview, pk=object_id)
        if not self.has_view_permission(request, review):
            raise PermissionDenied
        response = HttpResponse(bytes(review.content), content_type="image/webp")
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response


@admin.register(CompanyIdentityHandoffReview)
class IdentityHandoffReviewAdmin(ReadOnlyAdmin):
    list_display = ["company", "business", "actor", "created_at"]
    list_select_related = ["company", "business", "actor"]
    readonly_fields = [field.name for field in CompanyIdentityHandoffReview._meta.fields]
