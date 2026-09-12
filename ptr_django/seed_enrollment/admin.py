from django.contrib import admin, messages
from django.db.models import F
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import path, reverse

from billing.services.operator_actions import is_billing_operator, operator_action
from creative_agent.services.common import content_hash
from seed_enrollment.services.contracts import EnrollmentError
from seed_preparation.validity import SeedValidityError, cohort_supply, validate_prepared

from .forms import BillingActionForm
from .models import (
    BillingEvent,
    ContractAsset,
    Enrollment,
    EnrollmentContract,
    EnrollmentQuote,
    Order,
)


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_module_permission(self, request):
        return is_billing_operator(request.user)

    def has_view_permission(self, request, obj=None):
        return is_billing_operator(request.user)

    def get_readonly_fields(self, request, obj=None):
        return tuple(field.name for field in self.model._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Order)
class OrderAdmin(ReadOnlyAdmin):
    change_form_template = "admin/seed_enrollment/order/change_form.html"
    change_list_template = "admin/seed_enrollment/order/change_list.html"
    list_display = ["id", "mode", "status", "total_amount", "last_checked_at", "created_at"]
    list_filter = ["mode", "status"]
    search_fields = ["id", "payment_attempt__provider_order_id"]

    def get_urls(self):
        return [
            path("queue/", self.admin_site.admin_view(self.queue_view), name="seed-order-queue"),
            path("<uuid:order_id>/operation/", self.admin_site.admin_view(self.operation_view), name="seed-order-operation"),
        ] + super().get_urls()

    def queue_view(self, request):
        if not is_billing_operator(request.user):
            return HttpResponseForbidden()
        rows = Enrollment.objects.filter(
            status="queued", order__status="queued", order__payment_attempt__status="confirmed",
            reserved_account__balance=F("amount"), cohort__status="active",
            cohort__version=F("cohort_version"), contract__execution_authorized=False,
            order__advertiser__owner_user__account_profile__status="ACTIVE",
        ).select_related("order__preparation", "contract", "cohort").order_by("queued_at", "id")
        groups = {}
        for row in rows:
            try:
                prepared, _ = validate_prepared(row.order.preparation, verify_files=False)
            except SeedValidityError:
                continue
            if prepared.current_batch_id != row.contract.batch_id or content_hash(row.contract.snapshot) != row.contract.hash:
                continue
            key = (str(row.cohort_id), row.cohort_version, row.contract.notice_version, row.order.mode)
            item = groups.setdefault(key, {
                "cohort": row.cohort, "version": row.cohort_version, "notice": row.contract.notice_version,
                "products": set(), "count": 0, "amount": 0, "oldest": row.queued_at,
                "prepared": cohort_supply(row.cohort)[0],
            })
            item["products"].add(row.product_id)
            item["count"] += 1
            item["amount"] += row.amount
        context = self.admin_site.each_context(request)
        context.update({"title": "경쟁군별 테스트 참가 대기", "groups": list(groups.values())})
        return render(request, "admin/seed_enrollment/order/queue.html", context)

    def render_change_form(self, request, context, *args, **kwargs):
        order = context.get("original")
        if order:
            refund = getattr(order, "refund", None)
            remaining = refund.requested_amount - refund.settled_amount if refund else 0
            context.update({
                "operation_form": BillingActionForm(initial={"expected_version": order.version, "expected_remaining": remaining}),
                "operation_url": reverse("admin:seed-order-operation", args=[order.id]),
                "remaining_amount": remaining,
                "can_operate": order.advertiser.owner_user_id != request.user.id,
            })
        return super().render_change_form(request, context, *args, **kwargs)

    def operation_view(self, request, order_id):
        if request.method != "POST" or not is_billing_operator(request.user):
            return HttpResponseForbidden()
        order = get_object_or_404(Order, pk=order_id)
        form = BillingActionForm(request.POST)
        if form.is_valid():
            try:
                operator_action(order.id, actor=request.user, **form.cleaned_data)
            except EnrollmentError as exc:
                form.add_error(None, f"{exc.code}: 현재 주문 상태를 다시 확인해주세요.")
            else:
                self.message_user(request, "운영 요청을 저장했습니다. PG 확인 후 결과가 반영됩니다.", messages.SUCCESS)
                return redirect(reverse("admin:seed_enrollment_order_change", args=[order.id]))
        context = self.admin_site.each_context(request)
        context.update({"title": "테스트 결제 운영 요청", "operation_form": form, "order": order, "opts": self.model._meta})
        return render(request, "admin/seed_enrollment/order/operation_form.html", context, status=409 if form.is_bound else 400)


@admin.register(Enrollment)
class EnrollmentAdmin(ReadOnlyAdmin):
    list_display = ["id", "cohort", "cohort_version", "status", "amount", "queued_at"]
    list_filter = ["status", "cohort"]


@admin.register(EnrollmentQuote, EnrollmentContract, ContractAsset, BillingEvent)
class EnrollmentAuditAdmin(ReadOnlyAdmin):
    pass
