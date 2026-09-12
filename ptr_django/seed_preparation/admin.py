import io

from django.contrib import admin, messages
from django.http import FileResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import path, reverse
from django.utils import timezone

from creative_agent.models import CreativeAsset
from creative_agent.services.storage import read_bytes

from .forms import ReviewDecisionForm
from .models import (
    SeedApprovalBatch,
    SeedApprovalItem,
    SeedAssessment,
    SeedCohort,
    SeedEvent,
    SeedLegacyLink,
    SeedLegacyObjectMap,
    SeedPreparation,
    SeedReview,
    SeedWorkflowOperation,
)
from .services import SeedServiceError, decide_review
from .validity import cohort_supply


def is_reviewer(user):
    return user.is_superuser or user.groups.filter(name__in=["seed_reviewer", "seed_manager"]).exists()


@admin.register(SeedCohort)
class SeedCohortAdmin(admin.ModelAdmin):
    list_display = ("name", "version", "status", "conversion_difficulty", "prepared_products", "prepared_creatives")
    list_filter = ("status", "conversion_difficulty")
    search_fields = ("name", "target_customer", "problem")
    readonly_fields = ("stage", "version", "created_at", "updated_at")

    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser or request.user.groups.filter(name="seed_manager").exists()

    def has_add_permission(self, request):
        return self.has_change_permission(request)

    @admin.display(description="준비 완료 제품")
    def prepared_products(self, obj):
        return cohort_supply(obj)[0]

    @admin.display(description="승인 소재")
    def prepared_creatives(self, obj):
        return cohort_supply(obj)[1]


@admin.register(SeedPreparation)
class SeedPreparationAdmin(admin.ModelAdmin):
    list_display = ("product", "status", "advertiser", "lock_version", "updated_at")
    list_filter = ("status",)
    search_fields = ("product__name", "product__url")
    readonly_fields = tuple(field.name for field in SeedPreparation._meta.fields)
    actions = None

    def has_add_permission(self, request):
        return False


@admin.register(SeedReview)
class SeedReviewAdmin(admin.ModelAdmin):
    change_form_template = "admin/seed_preparation/seedreview/change_form.html"
    list_display = ("kind", "status", "preparation", "requested_at", "elapsed", "warning_count")
    list_filter = ("kind", "status", "cohort")
    ordering = ("requested_at", "id")
    list_per_page = 25
    readonly_fields = tuple(field.name for field in SeedReview._meta.fields)
    actions = None

    def has_module_permission(self, request):
        return is_reviewer(request.user)

    def has_view_permission(self, request, obj=None):
        return is_reviewer(request.user)

    def has_change_permission(self, request, obj=None):
        return is_reviewer(request.user)

    def has_add_permission(self, request):
        return False

    @admin.display(description="경과")
    def elapsed(self, obj):
        delta = (obj.decided_at or timezone.now()) - obj.requested_at
        hours = int(delta.total_seconds() // 3600)
        return f"{hours}시간" + (" · 지연" if obj.status == "pending" and hours >= 24 else "")

    @admin.display(description="경고")
    def warning_count(self, obj):
        analysis = obj.subject_snapshot.get("analysis", {})
        return len(analysis.get("warnings", [])) + len(analysis.get("policy_flags", []))

    def get_urls(self):
        return [
            path("<uuid:review_id>/decision/", self.admin_site.admin_view(self.decision_view), name="seed-review-decision"),
            path("asset/<uuid:asset_id>/", self.admin_site.admin_view(self.asset_view), name="seed-review-asset"),
        ] + super().get_urls()

    def asset_view(self, request, asset_id):
        if not is_reviewer(request.user):
            return HttpResponseForbidden()
        asset = get_object_or_404(
            CreativeAsset,
            pk=asset_id,
            project__seed_preparation__isnull=False,
            status=CreativeAsset.Status.READY,
        )
        return FileResponse(
            io.BytesIO(read_bytes(asset.storage_key)),
            content_type=asset.mime_type,
            as_attachment=False,
            filename=f"seed-review-{asset.id}.png",
        )

    def render_change_form(self, request, context, *args, **kwargs):
        obj = context.get("original")
        if obj and obj.status == "pending":
            initial = {
                "expected_lock_version": obj.preparation.lock_version,
                "subject_hash": obj.subject_hash,
                "cohort_version": obj.cohort.version if obj.cohort_id else None,
                "checklist": '{"landing": true, "category": true, "evidence": true, "comparability": true}' if obj.kind == "product" else "{}",
            }
            context["decision_form"] = ReviewDecisionForm(initial=initial)
            context["decision_url"] = reverse("admin:seed-review-decision", args=[obj.id])
        if obj and obj.batch_id:
            context["asset_previews"] = [
                {
                    "slot": item.get("slot"),
                    "url": reverse("admin:seed-review-asset", args=[item["asset_id"]]),
                }
                for item in obj.subject_snapshot.get("items", [])
                if item.get("asset_id")
            ]
        return super().render_change_form(request, context, *args, **kwargs)

    def decision_view(self, request, review_id):
        if request.method != "POST" or not is_reviewer(request.user):
            return HttpResponseForbidden()
        review = get_object_or_404(SeedReview, pk=review_id)
        form = ReviewDecisionForm(request.POST)
        status = 400
        if form.is_valid():
            try:
                decide_review(review.id, actor=request.user, **form.cleaned_data)
            except SeedServiceError as exc:
                form.add_error(None, f"{exc.code}: {exc.details}")
                if exc.code in {
                    "APPROVAL_STALE", "COHORT_VERSION_CHANGED", "INVALID_STATE",
                    "REVIEW_ALREADY_DECIDED", "VERSION_CONFLICT",
                }:
                    status = 409
            else:
                self.message_user(request, "운영 검토 결정을 저장했습니다.", messages.SUCCESS)
                return redirect(reverse("admin:seed_preparation_seedreview_change", args=[review.id]))
        context = self.admin_site.each_context(request)
        context.update({"title": "Seed 검토 결정", "review": review, "decision_form": form, "opts": self.model._meta})
        return render(request, "admin/seed_preparation/seedreview/decision_form.html", context, status=status)


@admin.register(
    SeedAssessment,
    SeedWorkflowOperation,
    SeedApprovalBatch,
    SeedApprovalItem,
    SeedEvent,
    SeedLegacyLink,
    SeedLegacyObjectMap,
)
class SeedAuditAdmin(admin.ModelAdmin):
    readonly_fields = ()

    def get_readonly_fields(self, request, obj=None):
        return tuple(field.name for field in self.model._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
