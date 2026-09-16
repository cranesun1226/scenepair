"""운영자의 인증 검수·섭외·최종 조건 변경을 감사 이력과 함께 처리한다."""

from django import forms
from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import HttpResponse, HttpResponseForbidden
from django.urls import path, reverse
from django.utils import timezone
from django.utils.html import format_html

from .models import (
    Brief,
    BusinessAccount,
    Campaign,
    CollaborationProfile,
    ContactPreference,
    MatchOffer,
    Message,
    Notification,
    OperationLog,
    Publication,
    QuickPhrase,
    ReviewComment,
    RoomFile,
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
        super().save_model(request, obj, form, change)


class CampaignAdminForm(forms.ModelForm):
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
        if status in ACTIVE_CAMPAIGNS and (
            not data.get("public_note") or not data.get("next_update_at")
        ):
            raise forms.ValidationError("진행 안내와 다음 안내 시점을 입력해 주세요.")
        if status not in ["DRAFT", "CLOSED"] and not original.business.verified:
            raise forms.ValidationError("기업 인증이 필요합니다.")
        return data


@admin.register(Campaign)
class CampaignAdmin(admin.ModelAdmin):
    form = CampaignAdminForm
    list_display = ["title", "business", "status", "operator", "next_update_at"]
    list_filter = ["status", "category"]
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
        log(request.user, "운영 진행 안내: " + obj.status, campaign=obj)
        notify(
            obj.business.user,
            "business",
            "매칭 요청의 진행 안내가 업데이트되었습니다.",
            target="requests",
        )
        if obj.status == "CLOSED":
            for offer in obj.offers.exclude(status__in=["WITHDRAWN", "DECLINED", "EXPIRED"]):
                offer.status = "WITHDRAWN"
                offer.save()
                notify(
                    offer.channel.user,
                    "creator",
                    "포투런이 캠페인 종료를 안내했습니다. 협의 기록을 확인해 주세요.",
                    target="ongoing",
                )


class OfferAdminForm(forms.ModelForm):
    class Meta:
        model = MatchOffer
        fields = "__all__"

    def clean(self):
        data = super().clean()
        if self.instance.pk and MatchOffer.objects.filter(pk=self.instance.pk).exists():
            original = MatchOffer.objects.get(pk=self.instance.pk)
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
    list_display = ["campaign", "channel", "status", "progress", "expires_at"]
    list_filter = ["status", "progress"]
    readonly_fields = [
        "status",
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
                    target="ongoing",
                )
                notify(
                    campaign.business.user,
                    "business",
                    "포투런이 후보 제안을 종료했습니다. 요청 진행 안내를 확인해 주세요.",
                    target="requests",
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
                target="ongoing",
            )
            notify(
                obj.campaign.business.user,
                "business",
                "최종 거래 조건이 등록·변경되었습니다. 내용을 확인한 뒤 승인해 주세요.",
                target="offers",
            )
        super().save_model(request, obj, form, change)
        if change and "progress" in form.changed_data:
            from .rooms import record

            record(
                obj, f"포투런이 협업 단계를 '{obj.get_progress_display()}'로 조정했습니다."
            )
        log(request.user, "섭외 제안·최종 조건 기록", campaign=obj.campaign)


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
        "kakao_status",
        "created_at",
    ]


@admin.register(ContactPreference)
class ContactPreferenceAdmin(ReadOnlyAdmin):
    list_display = ["user", "email_verified", "email_enabled", "talk_enabled", "phone_source"]
    fields = [
        "user",
        "email",
        "email_verified",
        "email_enabled",
        "talk_enabled",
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
