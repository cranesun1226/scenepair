"""운영자의 인증·매칭·협업 전 과정을 객체 단위로 안전하게 관리한다."""

from io import BytesIO

from django import forms
from django.contrib import admin, messages
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Count, F, Max
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from django.urls import path, reverse
from django.utils import timezone
from django.utils.html import format_html
from django.utils.http import content_disposition_header

from config.admin_mixins import (
    ConfirmActionMixin,
    ProtectedAdmin,
    ReadOnlyAdmin,
    admin_change_link,
    status_badge,
)
from config.analytics import capture_event, current_analytics_id

from .models import (
    Brief,
    BusinessAccount,
    BusinessAuthAttempt,
    BusinessLogo,
    Campaign,
    CampaignMessage,
    CampaignReadCursor,
    ChannelAudienceSlice,
    ChatPin,
    CollaborationPrice,
    CollaborationProfile,
    ContactPreference,
    InquiryThread,
    MatchOffer,
    Message,
    Notification,
    OperationLog,
    OperatorAlert,
    Publication,
    QuickPhrase,
    Report,
    ReviewComment,
    RoomFile,
    RoomReadCursor,
    SchedulePlan,
    Settlement,
    Submission,
)
from .services import (
    ACTIVE_CAMPAIGNS,
    email_ready,
    ensure_sourceable,
    log,
    notify,
    publish_offer,
)
from .slack import queue_business_alert


class BusinessReviewForm(forms.ModelForm):
    class Meta:
        model = BusinessAccount
        fields = ["status", "review_note", "login_email"]

    def clean_login_email(self):
        email = (self.cleaned_data.get("login_email") or "").strip().lower()
        if (
            email
            and BusinessAccount.objects.filter(login_email=email)
            .exclude(pk=self.instance.pk)
            .exists()
        ):
            raise forms.ValidationError("이미 다른 광고주가 쓰는 로그인 이메일입니다.")
        return email

    def clean(self):
        data = super().clean()
        original = BusinessAccount.objects.get(pk=self.instance.pk) if self.instance.pk else None
        if original and data.get("status") != original.status:
            if data.get("status") == "REVIEW_APPROVED" and not (
                original.name
                and original.website
                and original.representative
                and original.contact_phone
                and original.contact_email
            ):
                raise forms.ValidationError("광고주 정보와 담당자 연락처가 모두 있어야 승인할 수 있습니다.")
            if data.get("status") in ["WAITLIST", "REVIEW_APPROVED"] and original.login_email:
                from .business_enrollment import email_is_verified
                # 같은 저장에서 주소를 바꾸면 새 주소의 소유가 증명되지 않은 것이다.
                login_changed = (data.get("login_email") or "") != (original.login_email or "")
                if login_changed or not email_is_verified(original):
                    raise forms.ValidationError("가입 이메일 확인 후 전화 심사·승인을 진행해 주세요.")
            if not data.get("review_note"):
                raise forms.ValidationError(
                    "광고주에 전달할 검수 결과 또는 보완 내용을 입력해 주세요."
                )
        return data


class LoginEmailFilter(admin.SimpleListFilter):
    title = "로그인 이메일"
    parameter_name = "login_email"

    def lookups(self, request, model_admin):
        return [("empty", "비어 있음"), ("set", "등록됨")]

    def queryset(self, request, queryset):
        if self.value() == "empty":
            return queryset.filter(login_email="")
        if self.value() == "set":
            return queryset.exclude(login_email="")
        return queryset


@admin.register(BusinessAccount)
class BusinessAdmin(ConfirmActionMixin, ProtectedAdmin):
    form = BusinessReviewForm
    list_display = [
        "name",
        "representative",
        "contact_phone",
        "login_email",
        "contact_email",
        "status_display",
        "site_change_display",
        "campaign_count",
        "waitlist_requested_at",
        "updated_at",
    ]
    list_filter = ["status", ("pending_website", admin.EmptyFieldListFilter), LoginEmailFilter, "waitlist_requested_at", "updated_at"]
    actions = ["approve_website_change", "send_password_setup"]
    search_fields = ["name", "website", "representative", "login_email", "contact_email", "contact_phone"]
    date_hierarchy = "updated_at"
    fieldsets = [
        (
            "회원·광고주 정보",
            {
                "fields": [
                    "user_link",
                    "name",
                    "website",
                    "pending_website",
                    "representative",
                    "login_email",
                    "contact_phone",
                    "contact_email",
                    "waitlist_requested_at",
                ]
            },
        ),
        (
            "운영 검수",
            {
                "description": "담당자 전화번호로 직접 연락해 심사·승인 결과를 안내한 뒤 상태와 광고주에 전달할 검수 안내를 기록해 주세요. 이메일 인증 전 신청은 심사를 시작하지 않습니다.",
                "fields": ["status", "review_note", "reviewed_by", "reviewed_at"],
            },
        ),
        ("관련 업무", {"fields": ["campaign_count", "researched_company", "directory_registered_at", "started_at", "updated_at"]}),
    ]
    readonly_fields = [
        "user_link",
        "name",
        "website",
        "pending_website",
        "representative",
        "contact_phone",
        "contact_email",
        "waitlist_requested_at",
        "reviewed_by",
        "reviewed_at",
        "started_at",
        "directory_registered_at",
        "campaign_count",
        "researched_company",
        "updated_at",
    ]

    def has_add_permission(self, request):
        return False

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .select_related("user", "reviewed_by")
            .annotate(_campaign_count=Count("campaigns", distinct=True))
        )

    @admin.display(description="회원")
    def user_link(self, obj):
        return admin_change_link(obj.user)

    @admin.display(description="운영 조사 기업")
    def researched_company(self, obj):
        return admin_change_link(getattr(obj, "directory_entry", None))

    @admin.display(description="인증 상태", ordering="status")
    def status_display(self, obj):
        tones = {
            BusinessAccount.Status.REVIEW_APPROVED: "success",
            BusinessAccount.Status.WAITLIST: "primary",
            BusinessAccount.Status.NEEDS_INFO: "warning",
            BusinessAccount.Status.UNVERIFIED: "neutral",
        }
        return status_badge(obj.get_status_display(), tones.get(obj.status, "neutral"))

    @admin.display(description="사이트 변경")
    def site_change_display(self, obj):
        return status_badge("검수 대기", "warning") if obj.pending_website else "—"

    @admin.display(description="매칭 요청", ordering="_campaign_count")
    def campaign_count(self, obj):
        if not obj.pk:
            return 0
        url = reverse("admin:matching_campaign_changelist") + f"?business__id__exact={obj.pk}"
        return format_html('<a href="{}">{}건 보기</a>', url, obj._campaign_count)

    def get_object(self, request, object_id, from_field=None):
        obj = super().get_object(request, object_id, from_field)
        if obj and request.method == "POST" and request.path.endswith("/change/"):
            return BusinessAccount.objects.select_for_update().get(pk=obj.pk)
        return obj

    @admin.action(description="선택한 광고주의 변경 사이트를 확인 후 공개")
    def approve_website_change(self, request, queryset):
        candidates = queryset.filter(
            status=BusinessAccount.Status.REVIEW_APPROVED
        ).exclude(pending_website="")
        confirmation = self.confirm_action(
            request,
            candidates,
            action_name="approve_website_change",
            title="변경된 광고주 사이트를 공개할까요?",
            message="검수 대기 사이트를 확인한 광고주만 선택해 주세요. 공개 즉시 탐색 목록의 외부 링크가 바뀝니다.",
            confirm_label="사이트 공개",
            danger=False,
        )
        if confirmation:
            return confirmation
        updated = 0
        for candidate in candidates:
            with transaction.atomic():
                business = BusinessAccount.objects.select_for_update().get(pk=candidate.pk)
                if business.status != BusinessAccount.Status.REVIEW_APPROVED or not business.pending_website:
                    continue
                business.website = business.pending_website
                business.pending_website = ""
                business.save(update_fields=["website", "pending_website", "updated_at"])
                log(request.user, "광고주 사이트 변경 승인", business=business)
                notify(
                    business.user,
                    "business",
                    "광고주 사이트 변경이 확인되어 탐색 목록에 반영됐습니다.",
                    target="profile",
                )
                updated += 1
        self.message_user(request, f"사이트 변경 {updated}건을 공개했습니다.")

    @admin.action(description="선택한 광고주에 비밀번호 설정 메일 발송")
    def send_password_setup(self, request, queryset):
        from .business_auth import reset_tokens, send_link

        if not email_ready():
            self.message_user(
                request, "이메일 발송을 준비 중입니다.", level=messages.ERROR
            )
            return
        sent, skipped = 0, 0
        for business in queryset.select_related("user"):
            if not business.login_email or not business.user.is_active:
                skipped += 1
                continue
            send_link(
                business.login_email,
                "[포투런] 광고주 비밀번호 설정",
                "아래 링크를 눌러 광고주 비밀번호를 설정해 주세요.",
                "/reset-password",
                business.user,
                reset_tokens,
            )
            sent += 1
        if sent:
            log(request.user, f"광고주 비밀번호 설정 메일 {sent}건 발송")
        self.message_user(
            request, f"{sent}건 발송했습니다. 건너뜀 {skipped}건(이메일 없음·비활성)."
        )

    @transaction.atomic
    def save_model(self, request, obj, form, change):
        status_changed = "status" in form.changed_data
        if status_changed:
            obj.reviewed_by, obj.reviewed_at = request.user, timezone.now()
        super().save_model(request, obj, form, change)
        if "login_email" in form.changed_data and obj.login_email:
            # 새 주소의 확인을 다시 받아야 이전 주소의 확인 상태가 이어지지 않는다.
            ContactPreference.objects.filter(user_id=obj.user_id).update(
                email=obj.login_email, email_verified=False
            )
            log(request.user, "광고주 로그인 이메일 정정", business=obj)
        if status_changed:
            log(request.user, "광고주 검수: " + obj.status, business=obj)
            notify(
                obj.user,
                "business",
                "광고주 승인 심사 결과가 도착했습니다. 광고주 정보에서 확인해 주세요.",
                target="profile",
            )
            if obj.status == "REVIEW_APPROVED":
                capture_event(
                    request,
                    "business_verified",
                    distinct_id=current_analytics_id(obj.user),
                    surface="advertiser",
                    role="business",
                )
            alert_kind = {
                BusinessAccount.Status.NEEDS_INFO: OperatorAlert.Kind.BUSINESS_NEEDS_INFO,
                BusinessAccount.Status.REVIEW_APPROVED: OperatorAlert.Kind.BUSINESS_APPROVED,
            }.get(obj.status)
            if alert_kind:
                queue_business_alert(obj, alert_kind, obj.reviewed_at)


class CampaignAdminForm(forms.ModelForm):
    reply_text = forms.CharField(
        label="상담 답장", required=False, max_length=3000,
        widget=forms.Textarea(attrs={"rows": 3}),
        help_text="저장하면 광고주의 의뢰 상담방에 메시지로 전달됩니다.",
    )

    class Meta:
        model = Campaign
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "operator" in self.fields:
            self.fields["operator"].label = "담당 운영자"

    def clean(self):
        data = super().clean()
        status = data.get("status")
        original = Campaign.objects.get(pk=self.instance.pk)
        if status == "AGREED" and original.status != "AGREED":
            raise forms.ValidationError("조건 확정은 광고주·인플루언서 양쪽 승인으로만 처리합니다.")
        if status == "COMPLETED" and original.status not in ["AGREED", "COMPLETED"]:
            raise forms.ValidationError("조건 확정 후 실제 완료를 확인해야 합니다.")
        if original.status in ["AGREED", "COMPLETED", "CLOSED"] and status not in [
            original.status,
            "COMPLETED",
            "CLOSED",
        ]:
            raise forms.ValidationError("확정 또는 종료된 요청을 다시 접수할 수 없습니다.")
        mode = data.get("mode") or original.mode
        if original.origin == "PITCH" and (mode != "DIRECT" or data.get("published_at")):
            raise forms.ValidationError("역제안 전용 요청은 비공개 직접 거래로 유지해야 합니다.")
        if (
            status in ACTIVE_CAMPAIGNS
            and mode == "OPERATOR"
            and (not data.get("public_note") or not data.get("next_update_at"))
        ):
            raise forms.ValidationError("진행 안내와 다음 안내 시점을 입력해 주세요.")
        if data.get("reply_text") and mode == "DIRECT":
            raise forms.ValidationError("직접 거래 캠페인은 상담 답장을 사용하지 않습니다.")
        if status not in ["DRAFT", "CLOSED"] and not original.business.verified:
            raise forms.ValidationError("광고주 승인이 필요합니다.")
        if data.get("reply_text") and status in ["DRAFT", "CLOSED", "COMPLETED"]:
            raise forms.ValidationError("접수된 진행 중 의뢰에만 상담 답장을 보낼 수 있습니다.")
        return data


class CampaignMessageInline(admin.TabularInline):
    model = CampaignMessage
    fields = ["side_display", "text_display", "created_at_display"]
    readonly_fields = fields
    extra = 0
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False

    @admin.display(description="작성 주체")
    def side_display(self, obj):
        return obj.get_side_display()

    @admin.display(description="메시지")
    def text_display(self, obj):
        return obj.text

    @admin.display(description="작성 시각")
    def created_at_display(self, obj):
        return timezone.localtime(obj.created_at).strftime("%Y-%m-%d %H:%M")


class CampaignAttentionFilter(admin.SimpleListFilter):
    title = "운영 주의 항목"
    parameter_name = "attention"

    def lookups(self, request, model_admin):
        return [
            ("active", "진행 중 전체"),
            ("overdue", "안내 시점 경과"),
            ("unassigned", "담당자 미배정"),
        ]

    def queryset(self, request, queryset):
        active = ["RECEIVED", "NEEDS_INFO", "SOURCING", "PROPOSED", "NEGOTIATING"]
        if self.value() == "active":
            return queryset.filter(status__in=active)
        if self.value() == "overdue":
            return queryset.filter(status__in=active, next_update_at__lt=timezone.now())
        if self.value() == "unassigned":
            return queryset.filter(status__in=active, operator__isnull=True)
        return queryset


@admin.register(Campaign)
class CampaignAdmin(ProtectedAdmin):
    form = CampaignAdminForm
    list_display = [
        "title",
        "business_link",
        "status_display",
        "mode",
        "origin",
        "operator_link",
        "next_update_display",
        "latest_consultation",
    ]
    list_filter = [
        CampaignAttentionFilter,
        "status",
        "mode",
        "origin",
        "desired_ppl_type",
        ("business", admin.RelatedOnlyFieldListFilter),
    ]
    search_fields = ["title", "business__name", "brand", "business__contact_email"]
    date_hierarchy = "created_at"
    fieldsets = [
        (
            "운영 제어",
            {
                "description": "진행 상태·담당자·다음 안내 약속을 함께 관리합니다.",
                "fields": [
                    "status",
                    "mode",
                    "origin",
                    "published_at",
                    "public_note",
                    "next_update_at",
                    "operator",
                    "reply_text",
                ],
            },
        ),
        (
            "광고주와 요청 개요",
            {
                "fields": [
                    "business_link",
                    "title",
                    "desired_ppl_type",
                    "brand",
                    "product_url",
                    "objective",
                    "audience",
                ]
            },
        ),
        (
            "거래 조건",
            {
                "fields": [
                    "budget_min_display",
                    "budget_max_display",
                    "schedule",
                    "deliverables",
                    "rights",
                    "revisions",
                ]
            },
        ),
        ("기록", {"classes": ["collapse"], "fields": ["created_at", "updated_at"]}),
    ]
    readonly_fields = [
        "business_link",
        "budget_min_display",
        "budget_max_display",
        "origin",
        "title",
        "desired_ppl_type",
        "brand",
        "product_url",
        "objective",
        "audience",
        "budget_min",
        "budget_max",
        "schedule",
        "deliverables",
        "rights",
        "revisions",
        "created_at",
        "updated_at",
    ]
    inlines = [CampaignMessageInline]

    def get_inlines(self, request, obj):
        if not obj or not obj.consultation_messages.exists():
            return []
        return super().get_inlines(request, obj)

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .select_related("business", "operator")
            .annotate(latest_consultation_at=Max("consultation_messages__created_at"))
            .order_by(F("latest_consultation_at").desc(nulls_last=True), "-updated_at")
        )

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "operator":
            kwargs["queryset"] = get_user_model().objects.filter(is_staff=True, is_active=True)
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    @admin.display(description="광고주", ordering="business__name")
    def business_link(self, obj):
        return admin_change_link(obj.business)

    @admin.display(description="최소 총예산(원)", ordering="budget_min")
    def budget_min_display(self, obj):
        return f"{obj.budget_min:,}" if obj.budget_min is not None else "—"

    @admin.display(description="최대 총예산(원)", ordering="budget_max")
    def budget_max_display(self, obj):
        return f"{obj.budget_max:,}" if obj.budget_max is not None else "—"

    @admin.display(description="상태", ordering="status")
    def status_display(self, obj):
        tones = {
            Campaign.Status.COMPLETED: "success",
            Campaign.Status.CLOSED: "neutral",
            Campaign.Status.NEEDS_INFO: "warning",
            Campaign.Status.RECEIVED: "primary",
            Campaign.Status.SOURCING: "primary",
            Campaign.Status.PROPOSED: "primary",
            Campaign.Status.NEGOTIATING: "warning",
            Campaign.Status.AGREED: "success",
        }
        return status_badge(obj.get_status_display(), tones.get(obj.status, "neutral"))

    @admin.display(description="담당자", ordering="operator__username")
    def operator_link(self, obj):
        return admin_change_link(obj.operator) if obj.operator_id else status_badge("미배정", "warning")

    @admin.display(description="다음 안내", ordering="next_update_at")
    def next_update_display(self, obj):
        if not obj.next_update_at:
            return "—"
        if obj.status in ACTIVE_CAMPAIGNS and obj.next_update_at < timezone.now():
            return format_html(
                '{} <span class="ops-date-note">{}</span>',
                status_badge("경과", "danger"),
                timezone.localtime(obj.next_update_at).strftime("%m/%d %H:%M"),
            )
        return timezone.localtime(obj.next_update_at).strftime("%m/%d %H:%M")

    @admin.display(description="최근 상담", ordering="latest_consultation_at")
    def latest_consultation(self, obj):
        last = obj.consultation_messages.order_by("-id").first()
        return f"{last.get_side_display()} · {last.created_at:%m/%d %H:%M}" if last else "-"

    def has_add_permission(self, request):
        return False

    def get_object(self, request, object_id, from_field=None):
        obj = super().get_object(request, object_id, from_field)
        if obj and request.method == "POST" and request.path.endswith("/change/"):
            return Campaign.objects.select_for_update().get(pk=obj.pk)
        return obj

    @transaction.atomic
    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        reply = form.cleaned_data.get("reply_text", "").strip()
        if reply and obj.status not in [Campaign.Status.DRAFT, Campaign.Status.CLOSED, Campaign.Status.COMPLETED]:
            CampaignMessage.objects.create(campaign=obj, author=request.user, side="operator", text=reply)
            notify(obj.business.user, "business", "포투런이 의뢰 상담에 답장을 남겼습니다.", target=f"campaign:{obj.pk}")
        log(request.user, "운영 진행 안내: " + obj.status, campaign=obj)
        if {"status", "public_note", "next_update_at"}.intersection(form.changed_data):
            notify(
                obj.business.user,
                "business",
                "매칭 요청의 진행 안내가 업데이트되었습니다.",
                target=f"campaign:{obj.pk}",
            )
        if obj.status == "CLOSED":
            for offer in obj.offers.exclude(status__in=["WITHDRAWN", "DECLINED", "EXPIRED"]):
                offer.status = "WITHDRAWN"
                offer.save()
                notify(
                    offer.channel.user,
                    "creator",
                    "캠페인이 종료되었습니다. 협의 기록을 확인해 주세요."
                    if obj.mode == "DIRECT"
                    else "포투런이 캠페인 종료를 안내했습니다. 협의 기록을 확인해 주세요.",
                    target=f"offer:{offer.pk}",
                )


class OfferAdminForm(forms.ModelForm):
    class Meta:
        model = MatchOffer
        fields = "__all__"

    def clean(self):
        data = super().clean()
        if self.instance.pk and MatchOffer.objects.filter(pk=self.instance.pk).exists():
            original = MatchOffer.objects.select_related("campaign").get(pk=self.instance.pk)
            if original.campaign.mode == "DIRECT" and "final_terms" in self.changed_data:
                raise forms.ValidationError(
                    "직접 거래 협업의 최종 조건은 양측이 직접 제안합니다."
                )
            if original.status == "CONFIRMED" and any(
                key in self.changed_data
                for key in [
                    "proposed_fee_min",
                    "proposed_fee_max",
                    "operator_note",
                    "expires_at",
                    "final_terms",
                ]
            ):
                raise forms.ValidationError(
                    "확정 조건은 수정할 수 없습니다. 별도 협의 기록을 남겨주세요."
                )
            if "final_terms" in self.changed_data and original.status != "SELECTED":
                raise forms.ValidationError(
                    "광고주가 협의를 요청한 후보의 최종 조건만 작성할 수 있습니다."
                )
            if original.status != "DRAFT" and any(
                key in self.changed_data
                for key in ["proposed_fee_min", "proposed_fee_max"]
            ):
                raise forms.ValidationError(
                    "발송한 제안 금액은 수정하지 않고 최종 조건에 변경 합의를 기록합니다."
                )
        else:
            if data.get("campaign") and data["campaign"].mode == "DIRECT":
                raise forms.ValidationError(
                    "직접 거래 캠페인은 운영 섭외 대신 인플루언서 지원을 사용합니다."
                )
            try:
                candidate = MatchOffer(
                    **{
                        key: data[key]
                        for key in [
                            "campaign",
                            "channel",
                            "expires_at",
                            "proposed_fee_min",
                            "proposed_fee_max",
                        ]
                        if key in data
                    }
                )
                ensure_sourceable(candidate)
            except (ValidationError, AttributeError) as exc:
                raise forms.ValidationError(
                    getattr(exc, "messages", ["광고주·채널과 제안 조건을 확인해 주세요."])
                ) from None
        return data


class MessageInline(admin.TabularInline):
    model = Message
    fields = ["kind", "side", "text", "created_at"]
    readonly_fields = fields
    extra = 0
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False


class BriefInline(admin.TabularInline):
    model = Brief
    fields = ["version", "created_by_side", "acknowledged_at", "created_at"]
    readonly_fields = fields
    extra = 0
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(MatchOffer)
class OfferAdmin(ConfirmActionMixin, ProtectedAdmin):
    form = OfferAdminForm
    list_display = [
        "campaign_link",
        "channel_link",
        "status_display",
        "source",
        "progress_display",
        "expires_at",
    ]
    list_filter = ["status", "source", "progress", "ppl_type"]
    search_fields = [
        "campaign__title",
        "campaign__business__name",
        "channel__metadata__title",
        "channel__youtube_id",
    ]
    autocomplete_fields = ["campaign", "channel"]
    date_hierarchy = "created_at"
    fieldsets = [
        ("연결 객체", {"fields": ["campaign", "channel", "source", "status", "progress"]}),
        (
            "초기 제안",
            {
                "fields": [
                    "proposed_fee_min",
                    "proposed_fee_max",
                    "creator_fee",
                    "ppl_type",
                    "idea",
                    "available_schedule",
                    "operator_note",
                    "business_note",
                    "expires_at",
                ]
            },
        ),
        (
            "공유 동의",
            {
                "classes": ["collapse"],
                "fields": [
                    "shared_fields",
                    "share_consented_at",
                    "creator_contact_consent",
                    "business_contact_consent",
                ],
            },
        ),
        (
            "최종 조건",
            {
                "description": "운영 중재 협업의 선택된 후보만 최종 조건을 갱신할 수 있습니다.",
                "fields": [
                    "final_terms",
                    "terms_version",
                    "business_approved_version",
                    "creator_approved_version",
                    "confirmed_at",
                ],
            },
        ),
        ("기록", {"classes": ["collapse"], "fields": ["created_at", "updated_at"]}),
    ]
    readonly_fields = [
        "status",
        "business_note",
        "creator_fee",
        "ppl_type",
        "idea",
        "available_schedule",
        "shared_fields",
        "share_consented_at",
        "creator_contact_consent",
        "business_contact_consent",
        "terms_version",
        "business_approved_version",
        "creator_approved_version",
        "confirmed_at",
        "created_at",
        "updated_at",
    ]
    actions = ["send_offer", "withdraw_offer"]
    inlines = [MessageInline, BriefInline]

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .select_related("campaign__business", "channel")
        )

    @admin.display(description="매칭 요청", ordering="campaign__title")
    def campaign_link(self, obj):
        return admin_change_link(obj.campaign, obj.campaign.title)

    @admin.display(description="채널", ordering="channel__youtube_id")
    def channel_link(self, obj):
        return admin_change_link(obj.channel)

    @admin.display(description="제안 상태", ordering="status")
    def status_display(self, obj):
        tones = {
            MatchOffer.Status.CONFIRMED: "success",
            MatchOffer.Status.DECLINED: "neutral",
            MatchOffer.Status.EXPIRED: "danger",
            MatchOffer.Status.WITHDRAWN: "neutral",
            MatchOffer.Status.COUNTER: "warning",
            MatchOffer.Status.SELECTED: "primary",
            MatchOffer.Status.SENT: "primary",
            MatchOffer.Status.APPLIED: "primary",
        }
        return status_badge(obj.get_status_display(), tones.get(obj.status, "neutral"))

    @admin.display(description="협업 단계", ordering="progress")
    def progress_display(self, obj):
        tone = "success" if obj.progress == MatchOffer.Progress.SETTLED else "primary"
        return status_badge(obj.get_progress_display(), tone)

    def get_object(self, request, object_id, from_field=None):
        obj = super().get_object(request, object_id, from_field)
        if obj and request.method == "POST" and request.path.endswith("/change/"):
            Campaign.objects.select_for_update().get(pk=obj.campaign_id)
            return MatchOffer.objects.select_for_update().get(pk=obj.pk)
        return obj

    def get_readonly_fields(self, request, obj=None):
        return self.readonly_fields + (["campaign", "channel"] if obj else [])

    @admin.action(description="선택한 운영 초안을 인플루언서에게 발송")
    def send_offer(self, request, queryset):
        confirmation = self.confirm_action(
            request,
            queryset,
            action_name="send_offer",
            title="선택한 운영 초안을 인플루언서에게 발송할까요?",
            message="제안이 공개되고 대상 인플루언서에게 알림이 전달됩니다.",
            confirm_label="제안 발송",
            danger=False,
        )
        if confirmation:
            return confirmation
        for offer in queryset:
            try:
                publish_offer(offer.pk, request.user)
                self.message_user(request, "비공개 섭외 제안을 발송했습니다.")
            except ValidationError as exc:
                self.message_user(request, " ".join(exc.messages), messages.ERROR)

    @admin.action(description="선택한 제안을 종료")
    def withdraw_offer(self, request, queryset):
        confirmation = self.confirm_action(
            request,
            queryset,
            action_name="withdraw_offer",
            title="선택한 제안을 종료할까요?",
            message="확정 전 제안을 종료하고 광고주와 인플루언서에게 종료 알림을 보냅니다.",
            confirm_label="제안 종료",
        )
        if confirmation:
            return confirmation
        for candidate in queryset:
            with transaction.atomic():
                campaign = Campaign.objects.select_for_update().get(pk=candidate.campaign_id)
                offer = MatchOffer.objects.select_for_update().get(pk=candidate.pk)
                if offer.status in ["CONFIRMED", "WITHDRAWN"]:
                    self.message_user(
                        request, "확정 또는 종료된 제안은 처리하지 않았습니다.", messages.WARNING
                    )
                    continue
                if offer.status == "SELECTED":
                    campaign.status = "SOURCING"
                    campaign.save()
                offer.status = "WITHDRAWN"
                offer.save()
                log(request.user, "운영 제안 종료", campaign=campaign)
                notify(
                    offer.channel.user,
                    "creator",
                    "포투런이 매칭 제안을 종료했습니다.",
                    target=f"offer:{offer.pk}",
                )
                notify(
                    campaign.business.user,
                    "business",
                    "포투런이 후보 제안을 종료했습니다. 요청 진행 안내를 확인해 주세요.",
                    target=f"campaign:{campaign.pk}",
                )

    @transaction.atomic
    def save_model(self, request, obj, form, change):
        if "final_terms" in form.changed_data:
            obj.terms_version += 1
            obj.business_approved_version = obj.creator_approved_version = 0
            notify(
                obj.channel.user,
                "creator",
                "최종 거래 조건이 등록·변경되었습니다. 내용을 확인한 뒤 승인해 주세요.",
                target=f"offer:{obj.pk}",
            )
            notify(
                obj.campaign.business.user,
                "business",
                "최종 거래 조건이 등록·변경되었습니다. 내용을 확인한 뒤 승인해 주세요.",
                target=f"offer:{obj.pk}",
            )
        super().save_model(request, obj, form, change)
        if change and "progress" in form.changed_data:
            from .rooms import record

            record(
                obj, f"포투런이 협업 단계를 '{obj.get_progress_display()}'로 조정했습니다."
            )
        log(request.user, "섭외 제안·최종 조건 기록", campaign=obj.campaign)


class SchedulePlanAdminForm(forms.ModelForm):
    class Meta:
        model = SchedulePlan
        fields = [
            "offer", "brief_due_at", "plan_due_at", "plan_review_due_at",
            "draft_due_at", "draft_review_due_at", "publication_due_at",
            "settlement_due_at", "note",
        ]

    def clean(self):
        data = super().clean()
        offer = data.get("offer")
        if offer and offer.status not in [MatchOffer.Status.SELECTED, MatchOffer.Status.CONFIRMED]:
            raise forms.ValidationError("협의 중이거나 확정된 협업에만 일정안을 제안할 수 있습니다.")
        if offer and offer.campaign.mode == "DIRECT":
            raise forms.ValidationError("직접 거래 협업의 일정안은 양측이 직접 제안합니다.")
        if offer:
            from .rooms import validate_schedule_plan
            from .workspace import SCHEDULE_FIELDS

            try:
                validate_schedule_plan(
                    offer,
                    {name: data.get(name) for name in SCHEDULE_FIELDS},
                    data.get("note"),
                )
            except ValidationError as exc:
                raise forms.ValidationError(exc.messages) from None
        return data


@admin.register(SchedulePlan)
class SchedulePlanAdmin(ProtectedAdmin):
    form = SchedulePlanAdminForm
    list_display = ["offer_link", "version", "confirmation_badge", "business_approved_at", "creator_approved_at", "created_at"]
    search_fields = ["offer__campaign__title", "offer__channel__metadata__title"]
    autocomplete_fields = ["offer"]
    date_hierarchy = "created_at"
    readonly_fields = ["version", "proposed_by", "business_approved_at", "creator_approved_at", "created_at"]

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("offer__campaign", "offer__channel")

    @admin.display(description="협업")
    def offer_link(self, obj):
        return admin_change_link(obj.offer)

    @admin.display(description="확정")
    def confirmation_badge(self, obj):
        return status_badge("양측 확정", "success") if obj.confirmed else status_badge("확인 대기", "warning")

    def get_readonly_fields(self, request, obj=None):
        return [field.name for field in SchedulePlan._meta.fields] if obj else self.readonly_fields

    def has_change_permission(self, request, obj=None):
        return False if obj else super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        return False

    @transaction.atomic
    def save_model(self, request, obj, form, change):
        if change:
            raise ValidationError("등록된 일정안은 변경할 수 없습니다. 새 버전을 제안해 주세요.")
        MatchOffer.objects.select_for_update().get(pk=obj.offer_id)
        last = obj.offer.schedule_plans.order_by("-version").first()
        obj.version = last.version + 1 if last else 1
        obj.proposed_by = request.user
        super().save_model(request, obj, form, change)
        from .rooms import record

        record(obj.offer, f"포투런이 협업 일정안 v{obj.version}을 제안했습니다. 양측 확인 후 기한이 확정됩니다.")
        log(request.user, "협업 일정안 제안", campaign=obj.offer.campaign)


class CollaborationPriceInline(admin.TabularInline):
    model = CollaborationPrice
    fields = ["ppl_type", "amount", "updated_at"]
    readonly_fields = fields
    extra = 0
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(CollaborationProfile)
class CollaborationAdmin(ReadOnlyAdmin):
    list_display = [
        "channel",
        "discovery_status",
        "analytics_consent_version",
        "analytics_consented_at",
        "price_summary",
    ]
    list_filter = [("consented_at", admin.EmptyFieldListFilter), ("analytics_consented_at", admin.EmptyFieldListFilter), "channel__status"]
    search_fields = ["channel__metadata__title"]
    fields = ["channel", "onboarded_at", "consented_at", "analytics_consent_version", "analytics_consented_at", "updated_at"]
    readonly_fields = fields
    list_select_related = ["channel__user"]
    inlines = [CollaborationPriceInline]

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related("prices")

    @admin.display(description="광고주 탐색")
    def discovery_status(self, obj):
        if not obj.channel.user.is_active or not obj.onboarded_at:
            return "미등록·탈퇴"
        if obj.channel.status != "CONNECTED":
            return "공개 · 새 협업은 재연결 필요"
        return "공개"

    @admin.display(description="유형별 확정가")
    def price_summary(self, obj):
        prices = list(obj.prices.all())
        if not prices:
            return "미등록"
        return ", ".join(
            f"{item.get_ppl_type_display()} {item.amount:,}원" for item in prices
        )


@admin.register(CollaborationPrice)
class CollaborationPriceAdmin(ReadOnlyAdmin):
    list_display = ["profile", "ppl_type", "amount", "updated_at"]
    list_filter = ["ppl_type"]
    search_fields = ["profile__channel__metadata__title"]
    readonly_fields = [field.name for field in CollaborationPrice._meta.fields]
    list_select_related = ["profile__channel"]


@admin.register(ChannelAudienceSlice)
class ChannelAudienceSliceAdmin(ReadOnlyAdmin):
    list_display = ["channel", "age_group", "gender", "percentage", "collected_at"]
    list_filter = ["age_group", "gender", "collected_at"]
    search_fields = ["channel__metadata__title"]
    readonly_fields = [field.name for field in ChannelAudienceSlice._meta.fields]
    list_select_related = ["channel"]


@admin.register(Message)
class MessageAdmin(ProtectedAdmin):
    list_display = ["offer_link", "side", "kind", "message_preview", "created_at"]
    list_filter = ["side", "kind", "created_at"]
    search_fields = ["text", "offer__campaign__title", "offer__channel__metadata__title"]
    autocomplete_fields = ["offer", "inquiry"]
    date_hierarchy = "created_at"
    fields = ["offer", "inquiry", "kind", "text", "side", "author", "created_at"]
    readonly_fields = ["side", "author", "created_at", "kind"]

    def get_readonly_fields(self, request, obj=None):
        return self.readonly_fields + (["offer", "inquiry", "text"] if obj else [])

    def get_form(self, request, obj=None, **kwargs):
        form = super().get_form(request, obj, **kwargs)
        if not obj:
            form.base_fields.pop("kind", None)
            form.base_fields["text"].help_text = "광고주·인플루언서 모두에게 보이는 운영 안내로 기록됩니다."
        return form

    def has_delete_permission(self, request, obj=None):
        return False

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("offer__campaign", "offer__channel")

    @admin.display(description="협업")
    def offer_link(self, obj):
        return admin_change_link(obj.offer or obj.inquiry)

    @admin.display(description="내용")
    def message_preview(self, obj):
        return obj.text[:80] + ("…" if len(obj.text) > 80 else "")

    @transaction.atomic
    def save_model(self, request, obj, form, change):
        from .rooms import notify_room

        if obj.inquiry_id:
            inquiry = InquiryThread.objects.select_for_update().get(pk=obj.inquiry_id)
            if inquiry.offer_id:
                obj.offer, obj.inquiry = inquiry.offer, None
        obj.author, obj.side, obj.kind = request.user, "operator", Message.Kind.TEXT
        super().save_model(request, obj, form, change)
        notify_room(
            obj.offer or obj.inquiry, exclude=request.user, text="포투런이 협업 대화에 새 안내를 남겼습니다."
        )


@admin.register(ChatPin)
class ChatPinAdmin(ReadOnlyAdmin):
    list_display = ["user", "target_link", "created_at"]
    search_fields = ["user__username", "offer__campaign__title", "campaign__title"]
    list_select_related = ["user", "offer", "campaign"]
    date_hierarchy = "created_at"

    @admin.display(description="고정 대화")
    def target_link(self, obj):
        return admin_change_link(obj.offer or obj.campaign or obj.inquiry)


@admin.register(Report)
class ReportAdmin(ProtectedAdmin):
    list_display = ["reason", "status_display", "reporter_link", "reported_user_link", "campaign_link", "created_at"]
    list_filter = ["reason", "status"]
    search_fields = [
        "detail",
        "reporter__username",
        "reported_user__username",
        "campaign__title",
        "campaign__business__name",
    ]
    date_hierarchy = "created_at"
    readonly_fields = [
        "reporter",
        "reported_user",
        "offer",
        "inquiry",
        "campaign",
        "reason",
        "detail",
        "created_at",
    ]
    fields = [*readonly_fields, "status"]
    actions = ["mark_reviewed", "mark_actioned", "mark_dismissed"]

    def has_add_permission(self, request):
        return False

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .select_related("reporter", "reported_user", "campaign", "offer")
        )

    @admin.display(description="처리 상태", ordering="status")
    def status_display(self, obj):
        tones = {
            Report.Status.PENDING: "danger",
            Report.Status.REVIEWED: "primary",
            Report.Status.ACTIONED: "success",
            Report.Status.DISMISSED: "neutral",
        }
        return status_badge(obj.get_status_display(), tones.get(obj.status, "neutral"))

    @admin.display(description="신고자")
    def reporter_link(self, obj):
        return admin_change_link(obj.reporter)

    @admin.display(description="신고 대상")
    def reported_user_link(self, obj):
        return admin_change_link(obj.reported_user)

    @admin.display(description="캠페인")
    def campaign_link(self, obj):
        return admin_change_link(obj.campaign) if obj.campaign_id else "—"

    @transaction.atomic
    def review_reports(self, request, queryset, status):
        count = 0
        for report in queryset.select_for_update():
            if report.status == status:
                continue
            report.status = status
            report.save(update_fields=["status"])
            log(request.user, "직접 거래 신고 처리: " + status, campaign=report.campaign)
            count += 1
        return count

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if "status" in form.changed_data:
            log(
                request.user,
                "직접 거래 신고 처리: " + obj.get_status_display(),
                campaign=obj.campaign,
            )

    @admin.action(description="선택한 신고를 검토 완료로 표시")
    def mark_reviewed(self, request, queryset):
        self.review_reports(request, queryset, "REVIEWED")

    @admin.action(description="선택한 신고를 조치 완료로 표시")
    def mark_actioned(self, request, queryset):
        self.review_reports(request, queryset, "ACTIONED")

    @admin.action(description="선택한 신고를 기각으로 표시")
    def mark_dismissed(self, request, queryset):
        self.review_reports(request, queryset, "DISMISSED")


class ReviewCommentInline(admin.TabularInline):
    model = ReviewComment
    fields = ["seconds", "kind", "text", "resolved", "side", "created_at"]
    readonly_fields = fields
    extra = 0
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False


def adopt_saved_instance(target, saved):
    """도메인 서비스가 만든 객체를 Admin 저장 흐름의 현재 객체로 이어준다."""

    for field in target._meta.concrete_fields:
        setattr(target, field.attname, getattr(saved, field.attname))
    target._state.adding = False
    target._state.db = saved._state.db


class BriefAdminForm(forms.ModelForm):
    class Meta:
        model = Brief
        fields = ["offer", "key_points", "required", "forbidden", "notes"]

    def clean(self):
        data = super().clean()
        offer = data.get("offer")
        if offer and (
            offer.status != MatchOffer.Status.CONFIRMED
            or offer.campaign.status in [Campaign.Status.CLOSED, Campaign.Status.COMPLETED]
        ):
            raise forms.ValidationError("조건이 확정되어 진행 중인 협업에만 가이드를 전달할 수 있습니다.")
        if not any(str(data.get(key, "")).strip() for key in ["key_points", "required", "forbidden", "notes"]):
            raise forms.ValidationError("전달할 가이드 내용을 하나 이상 입력해 주세요.")
        return data


@admin.register(Brief)
class BriefAdmin(ProtectedAdmin):
    form = BriefAdminForm
    list_display = ["offer_link", "version", "created_by_side", "acknowledgement_badge", "created_at"]
    list_filter = ["created_by_side", ("acknowledged_at", admin.EmptyFieldListFilter), "created_at"]
    search_fields = ["offer__campaign__title", "offer__channel__metadata__title", "key_points", "required"]
    autocomplete_fields = ["offer"]
    date_hierarchy = "created_at"

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("offer__campaign", "offer__channel", "created_by", "acknowledged_by")

    def get_readonly_fields(self, request, obj=None):
        return [field.name for field in Brief._meta.fields] if obj else ["version", "created_by", "created_by_side", "acknowledged_by", "acknowledged_at", "created_at"]

    def has_change_permission(self, request, obj=None):
        return False if obj else super().has_change_permission(request, obj)

    @admin.display(description="협업")
    def offer_link(self, obj):
        return admin_change_link(obj.offer)

    @admin.display(description="확인")
    def acknowledgement_badge(self, obj):
        return status_badge("확인 완료", "success") if obj.acknowledged_at else status_badge("인플루언서 확인 대기", "warning")

    @transaction.atomic
    def save_model(self, request, obj, form, change):
        if change:
            raise ValidationError("전달된 제작 가이드는 변경하지 않고 새 버전을 등록해 주세요.")
        from .rooms import share_brief

        MatchOffer.objects.select_for_update().get(pk=obj.offer_id)
        saved = share_brief(
            obj.offer,
            request.user,
            "operator",
            {key: form.cleaned_data.get(key, "") for key in ["key_points", "required", "forbidden", "notes"]},
        )
        adopt_saved_instance(obj, saved)
        log(request.user, f"제작 가이드 v{saved.version} 전달", campaign=saved.offer.campaign)


class SubmissionOperationForm(forms.ModelForm):
    decision = forms.ChoiceField(
        label="운영 검수 결정",
        choices=[("", "선택해 주세요"), ("approve", "승인"), ("changes", "수정 요청")],
        required=False,
    )
    operator_note = forms.CharField(
        label="운영 검수 의견",
        required=False,
        max_length=3000,
        widget=forms.Textarea(attrs={"rows": 5}),
        help_text="수정 요청에는 구체적인 의견이 필요합니다. 저장 시 양측 협업방에 기록됩니다.",
    )

    class Meta:
        model = Submission
        fields = []

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk and self.instance.status != Submission.Status.SUBMITTED:
            self.fields["decision"].disabled = True
            self.fields["operator_note"].disabled = True
            self.fields["operator_note"].initial = self.instance.review_note

    def clean(self):
        data = super().clean()
        if self.instance.status == Submission.Status.SUBMITTED:
            if not data.get("decision"):
                raise forms.ValidationError("승인 또는 수정 요청을 선택해 주세요.")
            if data.get("decision") == "changes" and not str(data.get("operator_note", "")).strip():
                raise forms.ValidationError("수정 요청에는 검수 의견이 필요합니다.")
        return data


@admin.register(Submission)
class SubmissionAdmin(ProtectedAdmin):
    form = SubmissionOperationForm
    list_display = ["offer_link", "kind", "version", "status_display", "reviewed_by_link", "created_at"]
    list_filter = ["kind", "status", "created_at"]
    search_fields = ["offer__campaign__title", "offer__channel__metadata__title", "url", "note", "review_note"]
    date_hierarchy = "created_at"
    fields = [
        "offer_link",
        "kind",
        "version",
        "url",
        "note",
        "submitted_by_link",
        "status_display",
        "decision",
        "operator_note",
        "reviewed_by_link",
        "reviewed_at",
        "created_at",
    ]
    readonly_fields = [
        "offer_link",
        "kind",
        "version",
        "url",
        "note",
        "submitted_by_link",
        "status_display",
        "reviewed_by_link",
        "reviewed_at",
        "created_at",
    ]
    inlines = [ReviewCommentInline]

    def has_add_permission(self, request):
        return False

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .select_related("offer__campaign", "offer__channel", "submitted_by", "reviewed_by")
        )

    @admin.display(description="협업")
    def offer_link(self, obj):
        return admin_change_link(obj.offer)

    @admin.display(description="제출자")
    def submitted_by_link(self, obj):
        return admin_change_link(obj.submitted_by)

    @admin.display(description="검수자")
    def reviewed_by_link(self, obj):
        return admin_change_link(obj.reviewed_by)

    @admin.display(description="검수 상태", ordering="status")
    def status_display(self, obj):
        tones = {
            Submission.Status.SUBMITTED: "warning",
            Submission.Status.APPROVED: "success",
            Submission.Status.CHANGES_REQUESTED: "danger",
        }
        return status_badge(obj.get_status_display(), tones.get(obj.status, "neutral"))

    @transaction.atomic
    def save_model(self, request, obj, form, change):
        if obj.status != Submission.Status.SUBMITTED:
            return
        from .rooms import review_submission

        MatchOffer.objects.select_for_update().get(pk=obj.offer_id)
        saved = review_submission(
            obj.offer,
            request.user,
            "operator",
            {
                "submission_id": obj.pk,
                "decision": form.cleaned_data["decision"],
                "note": form.cleaned_data.get("operator_note", ""),
            },
        )
        adopt_saved_instance(obj, saved)
        log(request.user, f"제출물 운영 검수: {saved.status}", campaign=saved.offer.campaign)


class PublicationReviewForm(forms.ModelForm):
    check_paid_promotion = forms.BooleanField(label="유료 광고 포함 표기", required=False)
    check_description_tag = forms.BooleanField(label="설명란 광고·브랜드 태그", required=False)
    check_pinned_comment = forms.BooleanField(label="고정 댓글 확인", required=False)
    check_link_works = forms.BooleanField(label="링크 정상 동작", required=False)

    class Meta:
        model = Publication
        fields = []

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        checks = self.instance.checks or {}
        mapping = {
            "check_paid_promotion": "paid_promotion",
            "check_description_tag": "description_tag",
            "check_pinned_comment": "pinned_comment",
            "check_link_works": "link_works",
        }
        for field, key in mapping.items():
            self.fields[field].initial = checks.get(key, False)
            self.fields[field].disabled = bool(self.instance.confirmed_at)

    def clean(self):
        data = super().clean()
        if not self.instance.confirmed_at and not any(
            data.get(field)
            for field in [
                "check_paid_promotion",
                "check_description_tag",
                "check_pinned_comment",
                "check_link_works",
            ]
        ):
            raise forms.ValidationError("실제로 확인한 공개 항목을 하나 이상 선택해 주세요.")
        return data


@admin.register(Publication)
class PublicationAdmin(ProtectedAdmin):
    form = PublicationReviewForm
    list_display = ["offer_link", "url", "confirmation_badge", "published_at", "metrics_at"]
    list_filter = [("confirmed_at", admin.EmptyFieldListFilter), "published_at", "metrics_at"]
    search_fields = ["offer__campaign__title", "offer__channel__metadata__title", "url", "video_id"]
    date_hierarchy = "created_at"
    fields = [
        "offer_link",
        "url",
        "video_id",
        "published_at",
        "reported_by_link",
        "check_paid_promotion",
        "check_description_tag",
        "check_pinned_comment",
        "check_link_works",
        "confirmation_badge",
        "confirmed_by_link",
        "confirmed_at",
        "metrics_pretty",
        "metrics_at",
        "created_at",
    ]
    readonly_fields = [
        "offer_link",
        "url",
        "video_id",
        "published_at",
        "reported_by_link",
        "confirmation_badge",
        "confirmed_by_link",
        "confirmed_at",
        "metrics_pretty",
        "metrics_at",
        "created_at",
    ]

    def has_add_permission(self, request):
        return False

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .select_related("offer__campaign", "offer__channel", "reported_by", "confirmed_by")
        )

    @admin.display(description="협업")
    def offer_link(self, obj):
        return admin_change_link(obj.offer)

    @admin.display(description="등록자")
    def reported_by_link(self, obj):
        return admin_change_link(obj.reported_by)

    @admin.display(description="확인자")
    def confirmed_by_link(self, obj):
        return admin_change_link(obj.confirmed_by)

    @admin.display(description="공개 확인", ordering="confirmed_at")
    def confirmation_badge(self, obj):
        return status_badge("확인 완료", "success") if obj.confirmed_at else status_badge("운영 확인 가능", "warning")

    @admin.display(description="성과 지표")
    def metrics_pretty(self, obj):
        import json

        return format_html("<pre class='ops-json'>{}</pre>", json.dumps(obj.metrics, ensure_ascii=False, indent=2))

    @transaction.atomic
    def save_model(self, request, obj, form, change):
        if obj.confirmed_at:
            return
        from .rooms import verify_live

        MatchOffer.objects.select_for_update().get(pk=obj.offer_id)
        checks = {
            "paid_promotion": form.cleaned_data.get("check_paid_promotion") is True,
            "description_tag": form.cleaned_data.get("check_description_tag") is True,
            "pinned_comment": form.cleaned_data.get("check_pinned_comment") is True,
            "link_works": form.cleaned_data.get("check_link_works") is True,
        }
        saved = verify_live(obj.offer, request.user, "operator", {"checks": checks})
        adopt_saved_instance(obj, saved)
        log(request.user, "공개 콘텐츠 운영 확인", campaign=saved.offer.campaign)


class SettlementOperationForm(forms.ModelForm):
    operation = forms.ChoiceField(label="운영 처리", required=True)
    operator_amount = forms.IntegerField(
        label="지급액(원)", required=False, min_value=1, max_value=100_000_000_000
    )
    operator_note = forms.CharField(
        label="지급 메모", required=False, max_length=1000, widget=forms.Textarea(attrs={"rows": 4})
    )

    class Meta:
        model = Settlement
        fields = ["offer"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "offer" in self.fields:
            self.fields["offer"].queryset = MatchOffer.objects.filter(
                status=MatchOffer.Status.CONFIRMED,
                progress=MatchOffer.Progress.LIVE,
                publication__confirmed_at__isnull=False,
            ).select_related("campaign", "channel")
        if self.instance.pk:
            self.fields["operator_amount"].initial = self.instance.amount
            self.fields["operator_note"].initial = self.instance.note
            if self.instance.status == Settlement.Status.PENDING:
                self.fields["operation"].choices = [("report", "지급 완료 보고")]
            elif self.instance.status == Settlement.Status.PAID:
                self.fields["operation"].choices = [("confirm", "수령 확인을 운영 처리")]
            else:
                self.fields["operation"].choices = [("none", "이미 완료됨")]
                self.fields["operation"].initial = "none"
                self.fields["operation"].disabled = True
                self.fields["operator_amount"].disabled = True
                self.fields["operator_note"].disabled = True
        else:
            self.fields["operation"].choices = [("report", "지급 완료 보고")]

    def clean(self):
        data = super().clean()
        operation = data.get("operation")
        if self.instance.pk and self.instance.status == Settlement.Status.PAID and operation != "confirm":
            raise forms.ValidationError("지급 보고가 끝난 정산은 수령 확인만 처리할 수 있습니다.")
        if operation == "report":
            offer = self.instance.offer if self.instance.pk else data.get("offer")
            publication = getattr(offer, "publication", None) if offer else None
            if not offer or offer.progress != MatchOffer.Progress.LIVE or not publication or not publication.confirmed_at:
                raise forms.ValidationError("공개 확인이 완료된 협업만 지급 완료를 보고할 수 있습니다.")
        return data


@admin.register(Settlement)
class SettlementAdmin(ProtectedAdmin):
    form = SettlementOperationForm
    list_display = ["offer_link", "status_display", "amount_display", "reported_at", "confirmed_at"]
    list_filter = ["status", "reported_at", "confirmed_at"]
    search_fields = ["offer__campaign__title", "offer__channel__metadata__title", "note"]
    date_hierarchy = "created_at"
    autocomplete_fields = ["offer"]
    readonly_fields = [
        "offer_link",
        "status_display",
        "reported_by_link",
        "reported_at",
        "confirmed_by_link",
        "confirmed_at",
        "created_at",
    ]

    def get_fieldsets(self, request, obj=None):
        if obj:
            return [
                ("협업·현재 상태", {"fields": ["offer_link", "status_display", "reported_by_link", "reported_at", "confirmed_by_link", "confirmed_at"]}),
                ("운영 처리", {"fields": ["operation", "operator_amount", "operator_note"]}),
                ("기록", {"classes": ["collapse"], "fields": ["created_at"]}),
            ]
        return [("지급 완료 보고", {"fields": ["offer", "operation", "operator_amount", "operator_note"]})]

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .select_related("offer__campaign", "offer__channel", "reported_by", "confirmed_by")
        )

    @admin.display(description="협업")
    def offer_link(self, obj):
        return admin_change_link(obj.offer)

    @admin.display(description="정산 상태", ordering="status")
    def status_display(self, obj):
        tones = {
            Settlement.Status.PENDING: "warning",
            Settlement.Status.PAID: "primary",
            Settlement.Status.CONFIRMED: "success",
        }
        return status_badge(obj.get_status_display(), tones.get(obj.status, "neutral"))

    @admin.display(description="지급액", ordering="amount")
    def amount_display(self, obj):
        return f"{obj.amount:,}원" if obj.amount else "—"

    @admin.display(description="지급 보고자")
    def reported_by_link(self, obj):
        return admin_change_link(obj.reported_by)

    @admin.display(description="수령 확인자")
    def confirmed_by_link(self, obj):
        return admin_change_link(obj.confirmed_by)

    @transaction.atomic
    def save_model(self, request, obj, form, change):
        from .rooms import confirm_settlement, report_settlement

        offer = obj.offer
        MatchOffer.objects.select_for_update().get(pk=offer.pk)
        operation = form.cleaned_data["operation"]
        if operation == "report":
            saved = report_settlement(
                offer,
                request.user,
                "operator",
                {
                    "amount": form.cleaned_data.get("operator_amount"),
                    "note": form.cleaned_data.get("operator_note", ""),
                },
            )
            action = "정산 지급 완료 운영 보고"
        elif operation == "confirm":
            saved = confirm_settlement(offer, request.user, "operator", {})
            action = "정산 수령 운영 확인"
        else:
            return
        adopt_saved_instance(obj, saved)
        log(request.user, action, campaign=saved.offer.campaign)


@admin.register(CampaignMessage)
class CampaignMessageAdmin(ReadOnlyAdmin):
    list_display = ["campaign_link", "side", "message_preview", "author_link", "created_at"]
    list_filter = ["side", "created_at"]
    search_fields = ["text", "campaign__title", "campaign__business__name", "author__username"]
    date_hierarchy = "created_at"
    list_select_related = ["campaign", "author"]

    @admin.display(description="매칭 요청")
    def campaign_link(self, obj):
        return admin_change_link(obj.campaign)

    @admin.display(description="작성자")
    def author_link(self, obj):
        return admin_change_link(obj.author)

    @admin.display(description="내용")
    def message_preview(self, obj):
        return obj.text[:100] + ("…" if len(obj.text) > 100 else "")


@admin.register(CampaignReadCursor)
class CampaignReadCursorAdmin(ReadOnlyAdmin):
    list_display = ["campaign_link", "user_link", "last_read_id", "updated_at"]
    search_fields = ["campaign__title", "campaign__business__name", "user__username"]
    list_select_related = ["campaign", "user"]

    @admin.display(description="매칭 요청")
    def campaign_link(self, obj):
        return admin_change_link(obj.campaign)

    @admin.display(description="회원")
    def user_link(self, obj):
        return admin_change_link(obj.user)


@admin.register(RoomReadCursor)
class RoomReadCursorAdmin(ReadOnlyAdmin):
    list_display = ["offer_link", "user_link", "last_read_id", "updated_at"]
    search_fields = ["offer__campaign__title", "offer__channel__metadata__title", "user__username"]
    list_select_related = ["offer", "user"]

    @admin.display(description="협업")
    def offer_link(self, obj):
        return admin_change_link(obj.offer or obj.inquiry)

    @admin.display(description="회원")
    def user_link(self, obj):
        return admin_change_link(obj.user)


@admin.register(ReviewComment)
class ReviewCommentAdmin(ProtectedAdmin):
    list_display = ["submission_link", "kind", "side", "resolved", "comment_preview", "created_at"]
    list_filter = ["kind", "side", "resolved", "created_at"]
    search_fields = ["text", "submission__offer__campaign__title", "author__username"]
    date_hierarchy = "created_at"
    fields = ["submission_link", "author_link", "side", "seconds", "kind", "text", "resolved", "created_at"]
    readonly_fields = ["submission_link", "author_link", "side", "seconds", "kind", "text", "created_at"]

    def has_add_permission(self, request):
        return False

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("submission__offer__campaign", "author")

    @admin.display(description="제출물")
    def submission_link(self, obj):
        return admin_change_link(obj.submission)

    @admin.display(description="작성자")
    def author_link(self, obj):
        return admin_change_link(obj.author)

    @admin.display(description="의견")
    def comment_preview(self, obj):
        return obj.text[:90] + ("…" if len(obj.text) > 90 else "")

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if "resolved" in form.changed_data:
            from .rooms import notify_room

            notify_room(obj.submission.offer, text="포투런이 검수 의견의 반영 상태를 조정했습니다.")
            log(request.user, "검수 의견 반영 상태 조정", campaign=obj.submission.offer.campaign)


@admin.register(RoomFile)
class RoomFileAdmin(ReadOnlyAdmin):
    list_display = ["offer_link", "filename", "content_type", "size_display", "download_link", "created_at"]
    search_fields = ["filename", "offer__campaign__title", "offer__channel__metadata__title"]
    list_filter = ["content_type", "created_at"]
    date_hierarchy = "created_at"
    fields = ["id", "offer_link", "uploader_link", "message_link", "filename", "content_type", "size_display", "download_link", "created_at"]
    readonly_fields = fields

    def get_urls(self):
        return [
            path(
                "<uuid:object_id>/download/",
                self.admin_site.admin_view(self.download_view),
                name="matching_roomfile_download",
            )
        ] + super().get_urls()

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("offer", "uploader", "message").defer("content")

    @admin.display(description="협업")
    def offer_link(self, obj):
        return admin_change_link(obj.offer or obj.inquiry)

    @admin.display(description="업로더")
    def uploader_link(self, obj):
        return admin_change_link(obj.uploader)

    @admin.display(description="메시지")
    def message_link(self, obj):
        return admin_change_link(obj.message)

    @admin.display(description="크기", ordering="size")
    def size_display(self, obj):
        return f"{obj.size / 1024:.1f} KB" if obj.size < 1024 * 1024 else f"{obj.size / 1024 / 1024:.1f} MB"

    @admin.display(description="파일")
    def download_link(self, obj):
        if not obj.pk:
            return "—"
        url = reverse("admin:matching_roomfile_download", args=[obj.pk])
        return format_html('<a class="button" href="{}">안전하게 내려받기</a>', url)

    def download_view(self, request, object_id):
        if not self.has_view_permission(request):
            raise PermissionDenied
        item = get_object_or_404(RoomFile.objects.only("content", "content_type", "filename"), pk=object_id)
        response = FileResponse(BytesIO(bytes(item.content)), content_type=item.content_type)
        response.headers["Content-Disposition"] = content_disposition_header(True, item.filename)
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response


@admin.register(QuickPhrase)
class QuickPhraseAdmin(ReadOnlyAdmin):
    list_display = ["user_link", "surface", "text", "created_at"]
    list_filter = ["surface", "created_at"]
    search_fields = ["user__username", "text"]
    date_hierarchy = "created_at"
    list_select_related = ["user"]

    @admin.display(description="회원")
    def user_link(self, obj):
        return admin_change_link(obj.user)


@admin.register(OperationLog)
class LogAdmin(ReadOnlyAdmin):
    list_display = ["action", "actor_link", "campaign_link", "business_link", "directory_entry_link", "created_at"]
    list_filter = ["created_at"]
    search_fields = ["action", "actor__username", "campaign__title", "business__name", "directory_entry__name"]
    date_hierarchy = "created_at"
    list_select_related = ["actor", "campaign", "business", "directory_entry"]

    @admin.display(description="미가입 기업")
    def directory_entry_link(self, obj):
        return admin_change_link(obj.directory_entry)

    @admin.display(description="운영자")
    def actor_link(self, obj):
        return admin_change_link(obj.actor)

    @admin.display(description="캠페인")
    def campaign_link(self, obj):
        return admin_change_link(obj.campaign)

    @admin.display(description="광고주")
    def business_link(self, obj):
        return admin_change_link(obj.business)


@admin.register(Notification)
class NotificationAdmin(ProtectedAdmin):
    list_display = ["surface", "user_link", "text_preview", "email_status_display", "read_at", "created_at"]
    list_filter = ["surface", "email_status", ("read_at", admin.EmptyFieldListFilter), "created_at"]
    search_fields = ["text", "user__username", "target"]
    date_hierarchy = "created_at"
    readonly_fields = [field.name for field in Notification._meta.fields]
    actions = ["retry_failed_email"]

    def has_add_permission(self, request):
        return False

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("user")

    @admin.display(description="회원")
    def user_link(self, obj):
        return admin_change_link(obj.user)

    @admin.display(description="알림")
    def text_preview(self, obj):
        return obj.text[:90] + ("…" if len(obj.text) > 90 else "")

    @admin.display(description="이메일", ordering="email_status")
    def email_status_display(self, obj):
        tones = {"SENT": "success", "PENDING": "primary", "FAILED": "danger", "SKIPPED": "neutral"}
        labels = {"SENT": "발송 완료", "PENDING": "발송 대기", "FAILED": "발송 실패", "SKIPPED": "미발송"}
        return status_badge(
            labels.get(obj.email_status, obj.email_status),
            tones.get(obj.email_status, "warning"),
        )

    @admin.action(description="선택한 실패 이메일 알림을 다시 대기열에 등록")
    def retry_failed_email(self, request, queryset):
        count = queryset.filter(email_status="FAILED").update(
            email_status="PENDING", email_attempts=0, next_email_at=timezone.now()
        )
        if count:
            log(request.user, f"실패 이메일 알림 {count}건 재시도")
        self.message_user(request, f"{count}건을 이메일 재시도 대기열에 등록했습니다.")


@admin.register(OperatorAlert)
class OperatorAlertAdmin(ProtectedAdmin):
    list_display = [
        "kind",
        "business_link",
        "status_display",
        "attempts",
        "last_error_code",
        "sent_at",
        "created_at",
    ]
    list_filter = ["kind", "status", "created_at"]
    search_fields = ["event_key", "thread_key", "last_error_code", "business__name"]
    date_hierarchy = "created_at"
    readonly_fields = [field.name for field in OperatorAlert._meta.fields]
    actions = ["retry_failed"]

    def has_add_permission(self, request):
        return False

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("business")

    @admin.display(description="광고주")
    def business_link(self, obj):
        return admin_change_link(obj.business)

    @admin.display(description="발송", ordering="status")
    def status_display(self, obj):
        tones = {
            OperatorAlert.Status.SENT: "success",
            OperatorAlert.Status.PENDING: "primary",
            OperatorAlert.Status.FAILED: "danger",
        }
        return status_badge(obj.get_status_display(), tones.get(obj.status, "neutral"))

    @admin.action(description="선택한 실패 Slack 알림을 다시 대기열에 등록")
    def retry_failed(self, request, queryset):
        count = queryset.filter(status=OperatorAlert.Status.FAILED).update(
            status=OperatorAlert.Status.PENDING,
            attempts=0,
            next_attempt_at=timezone.now(),
            last_error_code="",
        )
        if count:
            log(request.user, f"실패 Slack 운영 알림 {count}건 재시도")
        self.message_user(request, f"{count}건을 Slack 재시도 대기열에 등록했습니다.")


@admin.register(ContactPreference)
class ContactPreferenceAdmin(ReadOnlyAdmin):
    list_display = ["user_link", "email_verified", "email_enabled", "phone_source"]
    search_fields = ["user__username", "email", "phone"]
    fields = ["user_link", "email", "email_verified", "email_enabled", "phone", "phone_source"]
    readonly_fields = fields
    list_select_related = ["user"]

    @admin.display(description="회원")
    def user_link(self, obj):
        return admin_change_link(obj.user)

    def get_object(self, request, object_id, from_field=None):
        obj = super().get_object(request, object_id, from_field)
        if obj and self.has_view_permission(request, obj):
            log(request.user, f"서비스 연락처 열람: 회원 #{obj.user_id}")
        return obj


@admin.register(BusinessAuthAttempt)
class BusinessAuthAttemptAdmin(ReadOnlyAdmin):
    list_display = ["id", "masked_email", "kind", "success", "created_at"]
    list_filter = ["kind", "success", "created_at"]
    date_hierarchy = "created_at"
    fields = ["id", "masked_email", "kind", "success", "created_at"]
    readonly_fields = fields

    @admin.display(description="이메일 해시")
    def masked_email(self, obj):
        return obj.email_hash[:12] + "…"


@admin.register(InquiryThread)
class InquiryThreadAdmin(ProtectedAdmin):
    list_display = ["business", "channel", "campaign", "status", "replied_at", "expires_at"]
    list_filter = ["status"]
    search_fields = ["business__name", "channel__metadata__title", "campaign__title"]
    readonly_fields = [field.name for field in InquiryThread._meta.fields]
    actions = ["close_inquiries"]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.action(description="선택한 문의 종료", permissions=["change"])
    @transaction.atomic
    def close_inquiries(self, request, queryset):
        for inquiry in queryset.select_for_update().filter(status="OPEN"):
            inquiry.status = "CLOSED"
            inquiry.save(update_fields=["status", "updated_at"])
            log(request.user, "운영 문의 종료", business=inquiry.business, campaign=inquiry.campaign)


@admin.register(BusinessLogo)
class BusinessLogoAdmin(ProtectedAdmin):
    list_display = ["business", "updated_at"]
    fields = ["business", "preview", "updated_at"]
    readonly_fields = ["business", "preview", "updated_at"]
    actions = ["remove_logos"]

    def has_add_permission(self, request):
        return False

    @admin.action(description="선택한 기업 로고 삭제", permissions=["change"])
    def remove_logos(self, request, queryset):
        for logo in queryset.select_related("business"):
            log(request.user, "운영 광고주 로고 삭제", business=logo.business)
            logo.delete()

    @admin.display(description="로고 미리보기")
    def preview(self, obj):
        import base64

        return format_html('<img src="data:image/webp;base64,{}" width="128" height="128" style="object-fit:contain" alt="기업 로고">', base64.b64encode(bytes(obj.content)).decode())


from . import directory_admin  # noqa: E402, F401
