import json
import uuid

from django import forms
from django.contrib import admin, messages
from django.core import signing
from django.core.cache import cache
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import HttpResponse, HttpResponseRedirect
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils import timezone
from django.utils.html import format_html

from compliance.advertiser_policy import advertiser_write, require_advertiser_derivation
from config.admin_mixins import ProtectedAdmin, ReadOnlyAdmin
from matching.directory_services import require_directory_manager
from matching.models import CompanyDirectoryEntry

from . import official_admin  # noqa: F401
from .bundles import import_bundle, read_bundle
from .models import (
    AutomaticBrand,
    AutomaticDecision,
    AutomaticObservation,
    BrandSuggestion,
    CollectionJob,
)
from .services import review_brand


class ReviewForm(forms.ModelForm):
    expected_revision = forms.IntegerField(widget=forms.HiddenInput, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["expected_revision"].initial = self.instance.revision

    new_name = forms.CharField(label="새 기업 초안 이름", max_length=120, required=False)
    new_website = forms.URLField(label="새 기업 공식 사이트", max_length=1000, required=False)
    apply_company_details = forms.BooleanField(
        label="확인한 제품·업무 문의 정보를 기업에 반영", required=False
    )
    adopt_logo_candidate = forms.BooleanField(
        label="최신 로고 제안을 검수 로고로 선택", required=False
    )

    class Meta:
        model = BrandSuggestion
        fields = [
            "candidate",
            "brand",
            "status",
            "kind",
            "company",
            "evidence_excerpt",
            "timestamp_seconds",
            "product",
            "review_note",
            "logo_usage_confirmed",
            "research_website",
            "legal_name",
            "business_contact",
            "company_products",
            "company_verified_source",
            "company_verified_excerpt",
        ]

    def clean(self):
        data = super().clean()
        if (
            not self.instance._state.adding
            and self.is_bound
            and data.get("expected_revision") is None
        ):
            raise ValidationError("검수 화면을 새로 열어 주세요.")
        if data.get("company") and data.get("new_name"):
            raise ValidationError("기존 기업 또는 새 기업 중 하나를 선택해 주세요.")
        if data.get("new_name"):
            from .bundles import research_url

            if data.get("new_website"):
                research_url(data["new_website"])
            entry = CompanyDirectoryEntry(
                name=data["new_name"], website=data.get("new_website", "")
            )
            entry.full_clean()
            data["new_entry"] = entry
        if data.get("status") == "CONFIRMED":
            if (
                not (data.get("company") or data.get("new_entry"))
                or not data.get("evidence_excerpt", "").strip()
                or not data.get("brand", "").strip()
            ):
                raise ValidationError("확정 기업·브랜드·사람이 확인한 근거를 입력해 주세요.")
        if data.get("status") == "CONFIRMED":
            from .bundles import research_url

            target = data.get("company") or data.get("new_entry")
            if data.get("kind") != "PAID":
                raise ValidationError("유료 협찬 관계를 확인한 광고주만 확정할 수 있습니다.")
            if not target or not target.website:
                raise ValidationError("확정 기업의 공식 사이트를 확인해 주세요.")
            if (
                not data.get("company_verified_source")
                or not data.get("company_verified_excerpt", "").strip()
            ):
                raise ValidationError("기업 확인 공식 출처와 기업 실체 확인 내용을 입력해 주세요.")
            research_url(target.website)
            research_url(data["company_verified_source"])
        if data.get("status") == "IGNORED" and not data.get("review_note", "").strip():
            raise ValidationError("제외 사유를 입력해 주세요.")
        if data.get("timestamp_seconds") is not None and data["timestamp_seconds"] > 7 * 24 * 3600:
            raise ValidationError("영상 확인 시각을 확인해 주세요.")
        if data.get("adopt_logo_candidate") and not self.instance.incoming_logo:
            raise ValidationError("사용할 수 있는 최신 로고 후보가 없습니다.")
        if data.get("logo_usage_confirmed") and (self.instance.logo or self.instance.incoming_logo):
            logo = (
                self.instance.incoming_logo_source
                if data.get("adopt_logo_candidate")
                else self.instance.logo_source
            )
            if not logo.get("url") or not logo.get("source_url"):
                raise ValidationError("로고 원본과 출처를 먼저 확인해 주세요.")
        return data


@admin.register(BrandSuggestion)
class BrandSuggestionAdmin(ProtectedAdmin):
    form = ReviewForm
    change_list_template = "admin/research_list.html"
    list_display = [
        "brand",
        "candidate",
        "status",
        "kind",
        "company",
        "recheck_required",
        "fetched_at",
    ]
    list_filter = ["status", "kind", "recheck_required"]
    search_fields = ["brand", "candidate__video_id", "company__name"]
    autocomplete_fields = ["company", "candidate"]
    readonly_fields = [
        "proposed",
        "source_summary",
        "company_matches",
        "fetched_at",
        "reviewed_at",
        "reviewed_by",
        "recheck_required",
        "video_link",
        "video_details",
        "website_candidates",
        "logo_preview",
        "logo_source",
        "incoming_logo_preview",
        "incoming_logo_source",
    ]
    fields = [
        "candidate",
        "video_link",
        "video_details",
        "brand",
        "status",
        "kind",
        "company",
        "company_matches",
        "new_name",
        "new_website",
        "research_website",
        "source_summary",
        "website_candidates",
        "logo_preview",
        "logo_source",
        "incoming_logo_preview",
        "incoming_logo_source",
        "adopt_logo_candidate",
        "logo_usage_confirmed",
        "evidence_excerpt",
        "timestamp_seconds",
        "product",
        "legal_name",
        "business_contact",
        "company_products",
        "company_verified_source",
        "company_verified_excerpt",
        "expected_revision",
        "apply_company_details",
        "review_note",
        "recheck_required",
        "fetched_at",
        "reviewed_by",
        "reviewed_at",
    ]
    actions = ["export_enrichment"]

    def get_readonly_fields(self, request, obj=None):
        return [*self.readonly_fields, *(["candidate"] if obj else [])]

    @admin.display(description="영상 정상 재생")
    def video_link(self, obj):
        if not obj or not obj.candidate_id:
            return "—"
        url = obj.candidate.url
        if obj.timestamp_seconds is not None:
            url += "&t=" + str(obj.timestamp_seconds) + "s"
        return format_html(
            '<a href="{}" target="_blank" rel="noopener noreferrer">영상 열기 · 근거 확인</a>', url
        )

    @admin.display(description="로고 후보")
    def logo_preview(self, obj):
        if not obj or not obj.logo:
            return "—"
        return format_html(
            '<img src="{}" width="96" alt="공개 전 로고 후보">',
            reverse("admin:advertiser_research_logo", args=[obj.pk]),
        )

    @admin.display(description="영상 고지 · 원문 · 발견 경로")
    def video_details(self, obj):
        if not obj or not obj.candidate_id:
            return "—"
        identity = format_html(
            "<details><summary>검수 식별 정보</summary>"
            "<p>영상 후보 ID: {}<br>브랜드 후보 ID: {}<br>검수 버전: {}<br>영상 ID: {}</p>"
            "</details>",
            obj.candidate_id,
            obj.pk,
            obj.revision,
            obj.candidate.video_id,
        )
        snapshot = getattr(obj.candidate, "research_snapshot", None)
        if not snapshot:
            return format_html("{}<p>영상 원문 갱신 필요</p>", identity)
        metadata = format_html(
            "<p>원문 조회: {} · 보관 만료: {}</p>",
            snapshot.fetched_at.isoformat(),
            snapshot.expires_at.isoformat(),
        )
        if snapshot.expires_at <= timezone.now():
            return format_html("{}{}<p>영상 원문 갱신 필요</p>", identity, metadata)
        proof = obj.proposed.get("evidence", {})
        source = {"title": "영상 제목", "description": "영상 설명"}.get(
            proof.get("source_field"), "출처 미확인"
        )
        return format_html(
            "{}{}<p>API 유료 프로모션 표시: {}</p>"
            "<p>표시 없음·미확인은 유료 광고가 아니라는 뜻이 아닙니다. 영상과 고지 원문을 확인하세요.</p>"
            "<p>자동 고지 근거: {} · 문자 위치(0부터): {} · 영상 재생 시각과 다릅니다.</p>"
            "<p>{}</p><details><summary>영상 설명 원문</summary><pre>{}</pre></details>"
            "<details><summary>발견 경로</summary>{}</details>",
            identity,
            metadata,
            "미확인"
            if snapshot.paid_promotion is None
            else ("표시 있음" if snapshot.paid_promotion else "표시 없음"),
            source,
            proof.get("offset", "미확인"),
            proof.get("excerpt", ""),
            snapshot.payload.get("description", ""),
            snapshot.payload.get("discovery_details", []),
        )

    @admin.display(description="공식 사이트 후보 · 운영자 확인 필요")
    def website_candidates(self, obj):
        from django.utils.html import format_html_join

        if not obj:
            return "—"
        return (
            format_html_join(
                " · ",
                '<a href="{}" target="_blank" rel="noopener noreferrer">{}</a>',
                ((url, url) for url in obj.proposed.get("website_candidates", [])),
            )
            or "—"
        )

    @admin.display(description="최신 로고 제안")
    def incoming_logo_preview(self, obj):
        if not obj or not obj.incoming_logo:
            return "—"
        return format_html(
            '<img src="{}?candidate=1" width="96" alt="최신 로고 제안">',
            reverse("admin:advertiser_research_logo", args=[obj.pk]),
        )

    @admin.display(description="항목별 공식 출처 · 자동 제안")
    def source_summary(self, obj):
        from django.utils.html import format_html_join

        if not obj:
            return "—"
        rows = obj.proposed.get("sources", [])
        return (
            format_html_join(
                "",
                '<div><strong>{}</strong> · {}<br><a href="{}" target="_blank" rel="noopener noreferrer">공식 출처</a> · {}<details><summary>근거 문구</summary>{}</details></div>',
                (
                    (
                        row.get("field", ""),
                        row.get("value", ""),
                        row.get("url", ""),
                        row.get("checked_at", ""),
                        row.get("excerpt", ""),
                    )
                    for row in rows
                ),
            )
            or "공식 출처 확인 필요"
        )

    @admin.display(description="비슷한 기업 · 운영자 확인 필요")
    def company_matches(self, obj):
        from django.db.models import Q
        from django.utils.html import format_html_join

        if not obj or not obj.brand:
            return "—"
        legal = obj.proposed.get("company", {}).get("legal_name", "")
        matches = CompanyDirectoryEntry.objects.filter(
            Q(name__iexact=obj.brand) | Q(name__iexact=legal)
        )[:5]
        return (
            format_html_join(
                " · ",
                '<a href="{}">{}</a>',
                (
                    (
                        reverse("admin:matching_companydirectoryentry_change", args=[entry.pk]),
                        entry.name,
                    )
                    for entry in matches
                ),
            )
            or "일치 후보 없음"
        )

    def changeform_view(self, request, object_id=None, form_url="", extra_context=None):
        try:
            with advertiser_write():
                return super().changeform_view(request, object_id, form_url, extra_context)
        except ValidationError as exc:
            self.message_user(request, " ".join(exc.messages), messages.ERROR)
            return HttpResponseRedirect(request.path)

    @transaction.atomic
    @advertiser_write()
    def save_model(self, request, obj, form, change):
        require_directory_manager(request.user)
        require_advertiser_derivation()
        if not change:
            obj.fetched_at = timezone.now()
            # 새 수동 후보도 기존 영상 검수 흐름으로 처리한다.
            obj.status = "NEW"
            obj.save()
        values = dict(form.cleaned_data)
        if not change:
            values["expected_revision"] = obj.revision
        reviewed = review_brand(request.user, obj.pk, values, form.cleaned_data.get("new_entry"))
        obj.__dict__.update(reviewed.__dict__)

    def get_urls(self):
        from .workspace import workspace_view

        return [
            path(
                "discover/", self.admin_site.admin_view(workspace_view), name="advertiser_discovery"
            ),
            path(
                "import/",
                self.admin_site.admin_view(self.import_view),
                name="advertiser_research_import",
            ),
            path(
                "<uuid:object_id>/logo/",
                self.admin_site.admin_view(self.logo_view),
                name="advertiser_research_logo",
            ),
        ] + super().get_urls()

    def logo_view(self, request, object_id):
        if not self.has_view_permission(request):
            raise PermissionDenied
        from django.shortcuts import get_object_or_404

        field = "incoming_logo" if request.GET.get("candidate") == "1" else "logo"
        obj = get_object_or_404(BrandSuggestion, pk=object_id, **{field + "__isnull": False})
        response = HttpResponse(bytes(getattr(obj, field)), content_type="image/webp")
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response

    def import_view(self, request):
        require_directory_manager(request.user)
        if (
            not self.has_add_permission(request)
            or not self.has_change_permission(request)
            or not request.user.has_perm("matching.add_advertisingcandidate")
        ):
            raise PermissionDenied
        data, preview, error = None, "", ""
        if request.method == "POST":
            try:
                if request.POST.get("confirm"):
                    token = signing.loads(
                        request.POST.get("preview", ""), salt="advertiser-research", max_age=900
                    )
                    if token["user"] != str(request.user.pk):
                        raise PermissionDenied
                    key = "advertiser-research:" + token["id"]
                    data = cache.get(key)
                    if not data:
                        raise ValidationError("미리보기가 만료되었습니다. 다시 가져와 주세요.")
                    counts = import_bundle(request.user, data)
                    cache.delete(key)
                    self.message_user(
                        request,
                        f"등록 {counts['created']}건 · 갱신 {counts['updated']}건 · 기존 검수 보존",
                        messages.SUCCESS,
                    )
                    return HttpResponseRedirect(
                        reverse("admin:advertiser_research_brandsuggestion_changelist")
                    )
                upload = request.FILES.get("file")
                if not upload or upload.size > 10 * 1024 * 1024:
                    raise ValidationError("10MB 이하의 조사 ZIP을 선택해 주세요.")
                data = read_bundle(upload.read())
                preview_id = str(uuid.uuid4())
                from datetime import datetime

                remaining = (
                    datetime.fromisoformat(data["manifest"]["expires_at"]) - timezone.now()
                ).total_seconds()
                cache.set(
                    "advertiser-research:" + preview_id,
                    data,
                    timeout=max(1, min(900, int(remaining))),
                )
                preview = signing.dumps(
                    {"id": preview_id, "user": str(request.user.pk)}, salt="advertiser-research"
                )
            except (ValidationError, signing.BadSignature) as exc:
                error = (
                    " ".join(exc.messages)
                    if isinstance(exc, ValidationError)
                    else "미리보기가 만료되었습니다. 다시 가져와 주세요."
                )
        return TemplateResponse(
            request,
            "admin/research_import.html",
            {
                **self.admin_site.each_context(request),
                "title": "광고주 조사 ZIP 가져오기",
                "opts": self.model._meta,
                "data": data,
                "preview": preview,
                "error": error,
            },
        )

    @admin.action(description="선택한 후보의 보완 조사 파일 내려받기", permissions=["view"])
    def export_enrichment(self, request, queryset):
        require_directory_manager(request.user)
        try:
            with advertiser_write():
                return self.enrichment_response(request, queryset)
        except ValidationError as exc:
            self.message_user(request, " ".join(exc.messages), messages.ERROR)
            return None

    def enrichment_response(self, request, queryset):
        require_advertiser_derivation()
        rows = []
        size = 100
        for obj in queryset.select_related("candidate", "candidate__research_snapshot")[:500]:
            snapshot = getattr(obj.candidate, "research_snapshot", None)
            if not snapshot or snapshot.expires_at <= timezone.now():
                continue
            proposed = dict(obj.proposed)
            proposed.update(
                id=str(obj.pk),
                video_id=obj.candidate.video_id,
                brand=obj.brand,
                kind=obj.kind,
                status="NEW",
                evidence={
                    "url": obj.candidate.url,
                    "excerpt": "",
                    "checked_at": snapshot.fetched_at.isoformat(),
                },
            )
            proposed.setdefault("company", {})
            proposed.setdefault("sources", [])
            row = {
                "candidate": snapshot.payload,
                "suggestion": proposed,
                "website": obj.research_website
                or (
                    obj.company.website
                    if obj.company
                    else obj.proposed.get("company", {}).get("website", "")
                ),
            }
            row_size = len(json.dumps(row, ensure_ascii=False).encode()) + 2
            if size + row_size > 2 * 1024 * 1024:
                self.message_user(
                    request,
                    f"보완 파일의 2MB 상한에 따라 {len(rows)}건만 내보냈습니다. 남은 후보는 별도로 선택해 주세요.",
                    messages.WARNING,
                )
                break
            rows.append(row)
            size += row_size
        response = HttpResponse(
            json.dumps({"version": 1, "suggestions": rows}, ensure_ascii=False),
            content_type="application/json",
        )
        from accounts.admin_security import audit

        audit("record_exported", request=request, resource=self.model._meta.label_lower)
        response["Content-Disposition"] = 'attachment; filename="advertiser-enrichment.json"'
        response["Cache-Control"] = "private, no-store"
        return response


@admin.register(CollectionJob)
class CollectionJobAdmin(ReadOnlyAdmin):
    list_display = ["id", "kind", "status", "requested_by", "created_at", "updated_at"]
    list_filter = ["status", "kind"]
    exclude = ["lease_token"]


@admin.register(AutomaticDecision)
class AutomaticDecisionAdmin(ReadOnlyAdmin):
    list_display = ["candidate", "state", "reason", "model", "policy_version", "checked_at"]
    list_filter = ["state", "reason", "policy_version"]
    list_select_related = ["candidate"]


@admin.register(AutomaticObservation)
class AutomaticObservationAdmin(ReadOnlyAdmin):
    list_display = ["candidate", "state", "reason", "checked_at", "expires_at"]
    list_filter = ["state", "reason"]
    list_select_related = ["candidate"]


@admin.register(AutomaticBrand)
class AutomaticBrandAdmin(ReadOnlyAdmin):
    list_display = ["brand", "company", "website", "verified_at", "expires_at"]
    search_fields = ["brand", "company__name"]
    list_select_related = ["company"]
    exclude = ["logo"]
