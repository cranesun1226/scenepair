import csv

from django import forms
from django.conf import settings
from django.contrib import admin
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import HttpResponse
from django.utils.html import format_html

from .models import Experiment, Product, Recommendation, Visit
from .validators import NEEDS, ROLES

admin.site.site_header = "포투런 · 운영"
admin.site.site_title = "포투런 운영"
admin.site.index_title = "제품 검토와 성장 실험"


class ProductForm(forms.ModelForm):
    target_roles = forms.MultipleChoiceField(
        label="대상 역할", choices=ROLES, widget=forms.CheckboxSelectMultiple, required=False
    )
    needs = forms.MultipleChoiceField(
        label="필요한 일", choices=NEEDS, widget=forms.CheckboxSelectMultiple, required=False
    )

    class Meta:
        model = Product
        fields = "__all__"


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    form = ProductForm
    list_display = ["__str__", "status", "category", "created_at"]
    list_filter = ["status", "category"]
    search_fields = ["url", "name"]
    readonly_fields = [
        "advertiser",
        "receipt_enabled",
        "receipt_disabled_at",
        "created_at",
        "updated_at",
        "founder_link",
    ]
    fieldsets = [
        (
            "제출 정보",
            {
                "fields": [
                    "url",
                    "advertiser",
                    "receipt_enabled",
                    "receipt_disabled_at",
                    "created_at",
                    "founder_link",
                ]
            },
        ),
        (
            "운영팀 제품 검토",
            {"fields": ["name", "tagline", "description", "category", "target_roles", "needs"]},
        ),
        (
            "선정",
            {"fields": ["status", "public_note", "internal_notes", "updated_at"]},
        ),
    ]

    @admin.display(description="제품 제작자 비공개 확인 링크")
    def founder_link(self, obj):
        if not obj or not obj.pk:
            return "저장 후 생성됩니다."
        url = f"{settings.PUBLIC_SITE_URL}/s/{obj.receipt_token}"
        if obj.advertiser_id or not obj.receipt_enabled:
            return "계정에 귀속되어 기존 링크가 비활성화됐습니다."
        return format_html('<a href="{}" target="_blank" rel="noreferrer">{}</a>', url, url)


@admin.register(Experiment)
class ExperimentAdmin(admin.ModelAdmin):
    list_display = ["name", "product", "status", "spend", "outbound_count", "cpc"]
    list_filter = ["status", "channel"]
    search_fields = ["name", "product__name", "slug"]
    autocomplete_fields = ["product"]
    readonly_fields = ["campaign_link", "funnel"]
    actions = ["export_results"]

    def save_model(self, request, obj, form, change):
        if obj.status != Experiment.Status.RUNNING or not obj.product.advertiser_id:
            return super().save_model(request, obj, form, change)
        with transaction.atomic():
            profile = obj.product.advertiser.owner_user.account_profile
            type(profile).objects.select_for_update().get(pk=profile.pk)
            profile.refresh_from_db()
            if profile.status != profile.Status.ACTIVE:
                raise PermissionDenied("활성 광고주의 실험만 시작할 수 있습니다.")
            return super().save_model(request, obj, form, change)

    def get_readonly_fields(self, request, obj=None):
        # Preserve the identity of historical recommendations and campaign links.
        return [*self.readonly_fields, "product", "slug"] if obj else self.readonly_fields
    fieldsets = [
        (
            "실험 설계",
            {
                "fields": [
                    "product",
                    "name",
                    "slug",
                    "hypothesis",
                    "channel",
                    "budget",
                    "status",
                    "target_cost_per_outbound",
                    "public_summary",
                    "starts_at",
                    "ends_at",
                ]
            },
        ),
        ("광고에 사용할 링크", {"fields": ["campaign_link"]}),
        (
            "실적",
            {
                "fields": [
                    "funnel",
                    "spend",
                    "reported_conversions",
                    "report_as_of",
                    "conversion_definition",
                    "learnings",
                ]
            },
        ),
    ]

    @admin.display(description="캠페인 유입 링크")
    def campaign_link(self, obj):
        if not obj or not obj.pk:
            return "저장 후 생성됩니다. 진행 중인 실험에만 유입을 보낼 수 있습니다."
        url = f"{settings.PUBLIC_SITE_URL}/find?campaign={obj.slug}"
        return format_html('<a href="{}" target="_blank" rel="noreferrer">{}</a>', url, url)

    @admin.display(description="측정 결과")
    def funnel(self, obj):
        if not obj or not obj.pk:
            return "실험을 저장하면 측정이 시작됩니다."
        m = obj.metrics()
        return format_html(
            "캠페인 방문 {} → 질문 완료 {} → 제품 추천 {} → 제품 이동 {} · 이동당 비용 {}원<br>일반 추천 {} · 일반 제품 이동 {} (광고 비용 계산에서 제외)",
            m["visits"],
            m["questionnaires"],
            m["matches"],
            m["clicks"],
            m["cost_per_click"] or "—",
            m["organic_matches"],
            m["organic_clicks"],
        )

    @admin.display(description="제품 이동")
    def outbound_count(self, obj):
        return obj.metrics()["clicks"]

    @admin.display(description="이동당 비용 (원)")
    def cpc(self, obj):
        return obj.metrics()["cost_per_click"] or "—"

    @admin.action(description="선택한 실험 성과 CSV 내보내기")
    def export_results(self, request, queryset):
        response = HttpResponse(content_type="text/csv; charset=utf-8-sig")
        response["Content-Disposition"] = 'attachment; filename="porturun-experiments.csv"'
        response.write("\ufeff")
        writer = csv.writer(response)
        writer.writerow(
            [
                "실험",
                "캠페인",
                "방문",
                "질문 완료",
                "추천",
                "제품 이동",
                "집행액 (원)",
                "이동당 비용 (원)",
                "수동 전환",
                "기준일",
                "전환 정의",
            ]
        )
        for exp in queryset:
            m = exp.metrics()
            values = [
                exp.name,
                exp.slug,
                m["visits"],
                m["questionnaires"],
                m["matches"],
                m["clicks"],
                m["spend"],
                m["cost_per_click"],
                m["reported_conversions"],
                exp.report_as_of,
                exp.conversion_definition,
            ]
            # Spreadsheet formula injection protection for operator-entered text.
            writer.writerow(
                [
                    "'" + value
                    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r"))
                    else value
                    for value in values
                ]
            )
        return response


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Visit)
class VisitAdmin(ReadOnlyAdmin):
    list_display = ["id", "experiment", "role", "need", "created_at", "answered_at"]
    list_filter = ["experiment", "role", "need"]


@admin.register(Recommendation)
class RecommendationAdmin(ReadOnlyAdmin):
    list_display = ["id", "experiment", "clicked_at"]
    list_filter = ["experiment"]
