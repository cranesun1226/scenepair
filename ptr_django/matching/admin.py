"""운영자의 인증 검수·섭외·최종 조건 변경을 감사 이력과 함께 처리한다."""

from django import forms
from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F, Max
from django.http import HttpResponse, HttpResponseForbidden
from django.urls import path, reverse
from django.utils import timezone
from django.utils.html import format_html

from config.analytics import capture_event, current_analytics_id

from .models import (
    Block,
    Brief,
    BusinessAccount,
    Campaign,
    CampaignMessage,
    CollaborationProfile,
    ContactPreference,
    MatchOffer,
    Message,
    Notification,
    OperationLog,
    Publication,
    QuickPhrase,
    Report,
    ReviewComment,
    RoomFile,
    SchedulePlan,
    Settlement,
    Submission,
    VerificationDocument,
)
from .services import ACTIVE_CAMPAIGNS, ensure_sourceable, log, notify, publish_offer


class DocumentInline(admin.TabularInline):
    model = VerificationDocument
    fields = ["download", "uploaded_at"]
    readonly_fields = fields
    extra = 0
    can_delete = False

    def get_queryset(self, request):
        return super().get_queryset(request).defer("content")

    def has_add_permission(self, request, obj=None):
        return False

    @admin.display(description="제출 자료")
    def download(self, obj):
        return format_html(
            '<a href="{}">인증자료 다운로드</a>', reverse("admin:matching_document", args=[obj.pk])
        )


class BusinessReviewForm(forms.ModelForm):
    class Meta:
        model = BusinessAccount
        fields = ["status", "review_note"]

    def clean(self):
        data = super().clean()
        original = BusinessAccount.objects.get(pk=self.instance.pk) if self.instance.pk else None
        if original and data.get("status") != original.status:
            if data.get("status") == "EMAIL_CONFIRMED":
                raise forms.ValidationError("회사 이메일 확인은 사용자 인증 절차로만 처리합니다.")
            if data.get("status") == "REVIEW_APPROVED" and not original.documents.exists():
                raise forms.ValidationError("제출 자료가 있어야 검수를 완료할 수 있습니다.")
            if not data.get("review_note"):
                raise forms.ValidationError(
                    "기업에 전달할 검수 결과 또는 보완 내용을 입력해 주세요."
                )
        return data


@admin.register(BusinessAccount)
class BusinessAdmin(admin.ModelAdmin):
    form = BusinessReviewForm
    list_display = ["name", "representative", "status", "updated_at"]
    list_filter = ["status"]
    search_fields = ["name", "representative", "login_email"]
    fields = [
        "name",
        "website",
        "representative",
        "login_email",
        "corporate_email",
        "status",
        "review_note",
        "reviewed_by",
        "reviewed_at",
    ]
    readonly_fields = [
        "name",
        "website",
        "representative",
        "login_email",
        "corporate_email",
        "reviewed_by",
        "reviewed_at",
    ]
    inlines = [DocumentInline]

    def has_add_permission(self, request):
        return False

    def get_object(self, request, object_id, from_field=None):
        obj = super().get_object(request, object_id, from_field)
        if obj and request.method == "POST" and request.path.endswith("/change/"):
            return BusinessAccount.objects.select_for_update().get(pk=obj.pk)
        return obj

    def get_urls(self):
        return [
            path(
                "document/<uuid:document_id>/",
                self.admin_site.admin_view(self.document),
                name="matching_document",
            )
        ] + super().get_urls()

    def document(self, request, document_id):
        if not self.has_view_permission(request):
            return HttpResponseForbidden()
        from django.shortcuts import get_object_or_404

        document = get_object_or_404(VerificationDocument, pk=document_id)
        log(request.user, "비공개 인증자료 열람", business=document.business)
        response = HttpResponse(bytes(document.content), content_type=document.content_type)
        response["Content-Disposition"] = (
            'attachment; filename="verification.' + document.filename.rsplit(".", 1)[1] + '"'
        )
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        response["Content-Security-Policy"] = "sandbox"
        return response

    @transaction.atomic
    def save_model(self, request, obj, form, change):
        if "status" in form.changed_data:
            obj.reviewed_by, obj.reviewed_at = request.user, timezone.now()
            log(request.user, "기업 검수: " + obj.status, business=obj)
            notify(
                obj.user,
                "business",
                "기업 인증 검수 결과가 도착했습니다. 기업 정보에서 확인해 주세요.",
                target="profile",
            )
            if obj.status == "VERIFIED":
                # 운영자 행위라 브라우저 동의를 물을 수 없어 계정 기록으로만 남긴다.
                capture_event(
                    request,
                    "business_verified",
                    distinct_id=current_analytics_id(obj.user),
                    require_consent=False,
                    surface="advertiser",
                    role="business",
                )
        super().save_model(request, obj, form, change)


class CampaignAdminForm(forms.ModelForm):
    reply_text = forms.CharField(
        label="상담 답장", required=False, max_length=3000,
        widget=forms.Textarea(attrs={"rows": 3}),
        help_text="저장하면 기업의 의뢰 상담방에 메시지로 전달됩니다.",
    )

    class Meta:
        model = Campaign
        fields = "__all__"

    def clean(self):
        data = super().clean()
        status = data.get("status")
        original = Campaign.objects.get(pk=self.instance.pk)
        if status == "AGREED" and original.status != "AGREED":
            raise forms.ValidationError("조건 확정은 기업·유튜버 양쪽 승인으로만 처리합니다.")
        if status == "COMPLETED" and original.status not in ["AGREED", "COMPLETED"]:
            raise forms.ValidationError("조건 확정 후 실제 완료를 확인해야 합니다.")
        if original.status in ["AGREED", "COMPLETED", "CLOSED"] and status not in [
            original.status,
            "COMPLETED",
            "CLOSED",
        ]:
            raise forms.ValidationError("확정 또는 종료된 요청을 다시 접수할 수 없습니다.")
        mode = data.get("mode") or original.mode
        if (
            status in ACTIVE_CAMPAIGNS
            and mode == "OPERATOR"
            and (not data.get("public_note") or not data.get("next_update_at"))
        ):
            raise forms.ValidationError("진행 안내와 다음 안내 시점을 입력해 주세요.")
        if data.get("reply_text") and mode == "DIRECT":
            raise forms.ValidationError("직접 거래 캠페인은 상담 답장을 사용하지 않습니다.")
        if status not in ["DRAFT", "CLOSED"] and not original.business.verified:
            raise forms.ValidationError("기업 인증이 필요합니다.")
        if data.get("reply_text") and status in ["DRAFT", "CLOSED", "COMPLETED"]:
            raise forms.ValidationError("접수된 진행 중 의뢰에만 상담 답장을 보낼 수 있습니다.")
        return data


class CampaignMessageInline(admin.TabularInline):
    model = CampaignMessage
    fields = ["side", "text", "created_at"]
    readonly_fields = fields
    extra = 0
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Campaign)
class CampaignAdmin(admin.ModelAdmin):
    form = CampaignAdminForm
    list_display = ["title", "business", "status", "mode", "operator", "next_update_at", "latest_consultation"]
    list_filter = ["status", "mode", "category"]
    search_fields = ["title", "business__name", "brand"]
    readonly_fields = [
        "business",
        "title",
        "brand",
        "product_url",
        "category",
        "objective",
        "audience",
        "budget_min",
        "budget_max",
        "format",
        "schedule",
        "deliverables",
        "rights",
        "revisions",
        "created_at",
        "updated_at",
    ]
    inlines = [CampaignMessageInline]

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(
            latest_consultation_at=Max("consultation_messages__created_at")
        ).order_by(F("latest_consultation_at").desc(nulls_last=True), "-updated_at")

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
                for key in ["proposed_fee", "operator_note", "expires_at", "final_terms"]
            ):
                raise forms.ValidationError(
                    "확정 조건은 수정할 수 없습니다. 별도 협의 기록을 남겨주세요."
                )
            if "final_terms" in self.changed_data and original.status != "SELECTED":
                raise forms.ValidationError(
                    "기업이 협의를 요청한 후보의 최종 조건만 작성할 수 있습니다."
                )
            if original.status != "DRAFT" and "proposed_fee" in self.changed_data:
                raise forms.ValidationError(
                    "발송한 제안 금액은 수정하지 않고 최종 조건에 변경 합의를 기록합니다."
                )
        else:
            if data.get("campaign") and data["campaign"].mode == "DIRECT":
                raise forms.ValidationError(
                    "직접 거래 캠페인은 운영 섭외 대신 크리에이터 지원을 사용합니다."
                )
            try:
                candidate = MatchOffer(
                    **{
                        key: data[key]
                        for key in ["campaign", "channel", "expires_at", "proposed_fee"]
                        if key in data
                    }
                )
                ensure_sourceable(candidate)
            except (ValidationError, AttributeError) as exc:
                raise forms.ValidationError(
                    getattr(exc, "messages", ["기업·채널과 제안 조건을 확인해 주세요."])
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
class OfferAdmin(admin.ModelAdmin):
    form = OfferAdminForm
    list_display = ["campaign", "channel", "status", "source", "progress", "expires_at"]
    list_filter = ["status", "source", "progress"]
    readonly_fields = [
        "status",
        "business_note",
        "creator_fee",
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

    def get_object(self, request, object_id, from_field=None):
        obj = super().get_object(request, object_id, from_field)
        if obj and request.method == "POST" and request.path.endswith("/change/"):
            Campaign.objects.select_for_update().get(pk=obj.campaign_id)
            return MatchOffer.objects.select_for_update().get(pk=obj.pk)
        return obj

    def get_readonly_fields(self, request, obj=None):
        return self.readonly_fields + (["campaign", "channel"] if obj else [])

    @admin.action(description="선택한 운영 초안을 유튜버에게 발송")
    def send_offer(self, request, queryset):
        for offer in queryset:
            try:
                publish_offer(offer.pk, request.user)
                self.message_user(request, "비공개 섭외 제안을 발송했습니다.")
            except ValidationError as exc:
                self.message_user(request, " ".join(exc.messages), messages.ERROR)

    @admin.action(description="선택한 제안을 종료")
    def withdraw_offer(self, request, queryset):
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
class SchedulePlanAdmin(admin.ModelAdmin):
    form = SchedulePlanAdminForm
    list_display = ["offer", "version", "business_approved_at", "creator_approved_at", "created_at"]
    readonly_fields = ["version", "proposed_by", "business_approved_at", "creator_approved_at", "created_at"]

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


@admin.register(CollaborationProfile)
class CollaborationAdmin(admin.ModelAdmin):
    list_display = [
        "channel",
        "available",
        "categories",
        "minimum_fee",
        "maximum_fee",
        "formats",
        "availability",
    ]
    list_filter = ["available"]
    search_fields = ["categories", "channel__metadata__title"]
    readonly_fields = [field.name for field in CollaborationProfile._meta.fields]

    def has_add_permission(self, request):
        return False


@admin.register(Message)
class MessageAdmin(admin.ModelAdmin):
    list_display = ["offer", "side", "kind", "created_at"]
    fields = ["offer", "kind", "text", "side", "author", "created_at"]
    readonly_fields = ["side", "author", "created_at", "kind"]

    def get_readonly_fields(self, request, obj=None):
        return self.readonly_fields + (["offer", "text"] if obj else [])

    def get_form(self, request, obj=None, **kwargs):
        form = super().get_form(request, obj, **kwargs)
        if not obj:
            form.base_fields.pop("kind", None)
            form.base_fields["text"].help_text = "기업·유튜버 모두에게 보이는 운영 안내로 기록됩니다."
        return form

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        from .rooms import notify_room

        obj.author, obj.side, obj.kind = request.user, "operator", Message.Kind.TEXT
        super().save_model(request, obj, form, change)
        notify_room(
            obj.offer, exclude=request.user, text="포투런이 협업 대화에 새 안내를 남겼습니다."
        )


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Block)
class BlockAdmin(ReadOnlyAdmin):
    list_display = ["user", "blocked_user", "created_at"]


@admin.register(Report)
class ReportAdmin(admin.ModelAdmin):
    list_display = ["reason", "status", "reporter", "reported_user", "campaign", "created_at"]
    list_filter = ["reason", "status"]
    readonly_fields = [
        "reporter",
        "reported_user",
        "offer",
        "campaign",
        "reason",
        "detail",
        "created_at",
    ]
    fields = [*readonly_fields, "status"]
    actions = ["mark_reviewed", "mark_actioned", "mark_dismissed"]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def review_reports(self, request, queryset, status):
        for report in queryset.select_related("campaign"):
            report.status = status
            report.save(update_fields=["status"])
            log(request.user, "직접 거래 신고 처리: " + status, campaign=report.campaign)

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


@admin.register(Brief)
class BriefAdmin(ReadOnlyAdmin):
    list_display = ["offer", "version", "created_by_side", "acknowledged_at", "created_at"]


@admin.register(Submission)
class SubmissionAdmin(ReadOnlyAdmin):
    list_display = ["offer", "kind", "version", "status", "created_at"]
    list_filter = ["kind", "status"]
    inlines = [ReviewCommentInline]


@admin.register(Publication)
class PublicationAdmin(ReadOnlyAdmin):
    list_display = ["offer", "url", "published_at", "confirmed_at", "metrics_at"]


@admin.register(Settlement)
class SettlementAdmin(ReadOnlyAdmin):
    list_display = ["offer", "status", "amount", "reported_at", "confirmed_at"]


@admin.register(RoomFile)
class RoomFileAdmin(ReadOnlyAdmin):
    list_display = ["offer", "filename", "content_type", "size", "created_at"]

    def get_queryset(self, request):
        return super().get_queryset(request).defer("content")


@admin.register(QuickPhrase)
class QuickPhraseAdmin(ReadOnlyAdmin):
    list_display = ["user", "surface", "text", "created_at"]


@admin.register(OperationLog)
class LogAdmin(ReadOnlyAdmin):
    list_display = ["action", "actor", "campaign", "business", "created_at"]


@admin.register(Notification)
class NotificationAdmin(ReadOnlyAdmin):
    list_display = [
        "surface",
        "text",
        "email_status",
        "created_at",
    ]


@admin.register(ContactPreference)
class ContactPreferenceAdmin(ReadOnlyAdmin):
    list_display = ["user", "email_verified", "email_enabled", "phone_source"]
    fields = [
        "user",
        "email",
        "email_verified",
        "email_enabled",
        "phone",
        "phone_source",
    ]

    def get_object(self, request, object_id, from_field=None):
        obj = super().get_object(request, object_id, from_field)
        if obj and self.has_view_permission(request, obj):
            log(request.user, "서비스 연락처 열람")
        return obj


admin.site.site_header = "포투런 운영 관리"
admin.site.site_title = "포투런 운영"
