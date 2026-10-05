from datetime import timedelta

from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from accounts.admin_security import recent_auth
from billing.services import process_refund
from billing.toss import ProviderFailure
from config.admin_mixins import ConfirmActionMixin, ProtectedAdmin, ReadOnlyAdmin
from matching.models import OperationLog

from .content import POLICY_HASH
from .models import (
    AdvertisingRecord,
    BusinessVerification,
    FinancialIdentity,
    LegalAcceptance,
    LegalDocumentRevision,
    ReleaseApproval,
    ReportRetention,
    SettlementRecord,
    SharingGrant,
    SupplyPurchase,
    SupplyReturn,
    SupportCase,
)
from .returns import complete_manual, prepare_manual, return_supply
from .services import identity_hash, registration_number


class SensitiveAdmin(ConfirmActionMixin, ProtectedAdmin):
    def save_model(self, request, obj, form, change):
        if not (
            self.has_change_permission(request, obj) if change else self.has_add_permission(request)
        ):
            raise PermissionDenied
        if not recent_auth(request):
            raise PermissionDenied("최근 MFA 재인증 후 처리해 주세요.")
        super().save_model(request, obj, form, change)


@admin.register(SettlementRecord)
class SettlementAdmin(SensitiveAdmin):
    list_display = ("order", "provider_reference", "fee", "net_amount", "bank_amount", "settled_at")


@admin.register(BusinessVerification)
class VerificationAdmin(SensitiveAdmin):
    list_display = (
        "business",
        "registration_number",
        "registered_representative",
        "verified_at",
        "verified_by",
    )
    readonly_fields = ("verified_name", "identity_hash", "verified_by", "verified_at", "updated_at")
    actions = ("verify_business", "revoke_business")

    def save_model(self, request, obj, form, change):
        obj.registration_number = registration_number(obj.registration_number)
        if change and (
            "registration_number" in form.changed_data
            or "registered_representative" in form.changed_data
        ):
            obj.verified_at, obj.identity_hash = None, ""
        super().save_model(request, obj, form, change)

    @admin.action(description="등록증·대표자 권한·예외 계약능력 확인 완료", permissions=["change"])
    def verify_business(self, request, queryset):
        preview = self.confirm_action(
            request,
            queryset,
            action_name="verify_business",
            title="사업자와 대표자 권한을 검증할까요?",
            message="등록증 상호·번호·대표자와 신청자의 대표 또는 위임 권한을 확인합니다. 미성년 사업자는 영업 허락 등 적용 근거를 포함해야 합니다.",
            confirm_label="검증 완료",
        )
        if preview is not None:
            return preview
        with transaction.atomic():
            for row in queryset.select_for_update().select_related("business")[:50]:
                try:
                    registration_number(row.registration_number)
                    if not row.evidence.strip() or not row.registered_representative.strip():
                        raise ValidationError("대표자와 검증 근거가 필요합니다.")
                    row.verified_name, row.identity_hash = (
                        row.business.name,
                        identity_hash(row.business, row),
                    )
                    row.verified_by, row.verified_at = request.user, timezone.now()
                    row.save()
                    OperationLog.objects.create(
                        actor=request.user, action="사업자·대표자 검증", reason=str(row.business_id)
                    )
                except ValidationError as exc:
                    self.message_user(request, str(exc), messages.ERROR)

    @admin.action(description="사업자 검증 철회", permissions=["change"])
    def revoke_business(self, request, queryset):
        preview = self.confirm_action(
            request,
            queryset,
            action_name="revoke_business",
            title="사업자 검증을 철회할까요?",
            message="신규 구매와 협업 확정을 제한합니다. 기존 대화·조회·환불은 유지합니다.",
            confirm_label="검증 철회",
        )
        if preview is not None:
            return preview
        queryset.update(verified_at=None, identity_hash="")


@admin.register(ReleaseApproval)
class ApprovalAdmin(SensitiveAdmin):
    list_display = ("kind", "decision", "approved_at", "expires_at", "revoked_at", "reviewed_by")
    readonly_fields = ("policy_hash", "reviewed_by")

    def save_model(self, request, obj, form, change):
        obj.policy_hash, obj.reviewed_by = POLICY_HASH, request.user
        super().save_model(request, obj, form, change)
        OperationLog.objects.create(
            actor=request.user, action="출시 조건 근거 기록", reason=obj.kind
        )


@admin.register(SupportCase)
class SupportAdmin(SensitiveAdmin):
    list_display = ("id", "kind", "status", "due_at", "resolved_at")
    list_filter = ("kind", "status")
    readonly_fields = ("id", "created_at", "resolved_at", "retain_until")
    actions = ("statutory_return", "manual_prepare", "manual_complete")

    def save_model(self, request, obj, form, change):
        if obj.status != SupportCase.Status.RESOLVED:
            obj.resolved_at, obj.retain_until = None, None
        if obj.status == SupportCase.Status.RESOLVED and obj.resolved_at is None:
            obj.resolved_at = timezone.now()
            obj.retain_until = obj.resolved_at + timedelta(days=365 * 3 + 1)
        super().save_model(request, obj, form, change)

    def run_action(self, request, queryset, name, title, function):
        preview = self.confirm_action(
            request,
            queryset,
            action_name=name,
            title=title,
            message="요청자·원거래·검토 결과·외부 증빙 참조를 확인합니다. 모호한 PG 결과는 임의로 지급 완료 처리하지 않습니다.",
            confirm_label=title,
        )
        if preview is not None:
            return preview
        for case in queryset[:50]:
            try:
                function(case)
                OperationLog.objects.create(actor=request.user, action=title, reason=str(case.pk))
            except (ValidationError, ValueError, ProviderFailure) as exc:
                self.message_user(request, str(exc), messages.ERROR)

    @admin.action(description="법정·미공급·중복 공급 반환 예약", permissions=["change"])
    def statutory_return(self, request, queryset):
        def perform(case):
            refund = return_supply(case, request.user)
            process_refund(refund.pk)

        return self.run_action(request, queryset, "statutory_return", "예외 반환 예약", perform)

    @admin.action(description="PG 확정 거절 환불을 수동 지급 예약으로 이관", permissions=["change"])
    def manual_prepare(self, request, queryset):
        return self.run_action(
            request, queryset, "manual_prepare", "수동 환불 예약", prepare_manual
        )

    @admin.action(description="실제 수동 지급 증빙 기록·완료", permissions=["change"])
    def manual_complete(self, request, queryset):
        return self.run_action(
            request, queryset, "manual_complete", "수동 지급 완료", complete_manual
        )


@admin.register(
    LegalAcceptance,
    LegalDocumentRevision,
    SharingGrant,
    SupplyPurchase,
    SupplyReturn,
    AdvertisingRecord,
    ReportRetention,
)
class ComplianceHistoryAdmin(ReadOnlyAdmin):
    def get_readonly_fields(self, request, obj=None):
        return [f.name for f in self.model._meta.fields]


@admin.register(FinancialIdentity)
class IdentityRetentionAdmin(ReadOnlyAdmin):
    fields = ("wallet", "retain_until")
    readonly_fields = fields
