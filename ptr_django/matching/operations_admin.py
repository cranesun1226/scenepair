"""수집 검수와 기업 연락 기록. 원본·내부 메모는 운영 권한으로만 조회한다."""

import uuid

from django import forms
from django.contrib import admin
from django.core import signing
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import HttpResponseRedirect
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils import timezone

from compliance.advertiser_policy import advertiser_write, require_advertiser_derivation
from config.admin_mixins import ProtectedAdmin

from .advertiser_services import record_outreach, validate_outreach
from .candidate_import import import_rows, preview_csv
from .directory_services import require_directory_manager
from .models import (
    AdvertisingCandidate,
    CompanyAdvertisingEvidence,
    CompanyDirectoryEntry,
    OperationLog,
    OutreachRecord,
)


class CandidateReviewForm(forms.ModelForm):
    advertiser = forms.ModelChoiceField(
        label="확인한 광고주", queryset=CompanyDirectoryEntry.objects.all(), required=False
    )
    new_name = forms.CharField(label="새 기업 초안 이름", max_length=120, required=False)
    new_website = forms.URLField(label="새 기업 공식 사이트", max_length=1000, required=False)

    class Meta:
        model = AdvertisingCandidate
        fields = ["status"]

    def clean(self):
        data = super().clean()
        if self.instance.pk and self.instance.brand_suggestions.exists():
            if (
                data.get("advertiser")
                or data.get("new_name")
                or data.get("status") != self.instance.status
            ):
                raise ValidationError(
                    "조사 묶음의 영상은 브랜드별 검수 화면에서 확정·제외해 주세요."
                )
        if data.get("advertiser") and data.get("new_name"):
            raise ValidationError("기존 기업 또는 새 기업 중 하나를 선택해 주세요.")
        if data.get("new_name"):
            entry = CompanyDirectoryEntry(
                name=data["new_name"], website=data.get("new_website", "")
            )
            entry.full_clean()
            data["new_entry"] = entry
        if data.get("status") == "REVIEWED" and not (
            data.get("advertiser") or data.get("new_name") or self.instance.evidence.exists()
        ):
            raise ValidationError("실제 광고주를 지정한 뒤 검수를 완료해 주세요.")
        return data


@admin.register(AdvertisingCandidate)
class AdvertisingCandidateAdmin(ProtectedAdmin):
    form = CandidateReviewForm
    change_list_template = "admin/candidate_list.html"
    list_display = [
        "title",
        "channel_name",
        "estimated_advertisers",
        "status",
        "published_on",
        "created_at",
        "brand_review",
    ]
    list_filter = ["status"]
    search_fields = ["video_id", "title", "estimated_advertisers", "channel_name"]
    readonly_fields = [
        field.name for field in AdvertisingCandidate._meta.fields if field.name != "status"
    ] + ["research_metadata"]
    fields = [*readonly_fields, "status", "advertiser", "new_name", "new_website"]

    @admin.display(description="최근 API 조회 정보")
    def research_metadata(self, obj):
        snapshot = getattr(obj, "research_snapshot", None)
        if not snapshot:
            return "—"
        return f"채널 {snapshot.channel_id or '미확인'} · 유료 프로모션 {snapshot.paid_promotion if snapshot.paid_promotion is not None else '미확인'} · 조회 {snapshot.fetched_at} · 만료 {snapshot.expires_at} · 원문 변경 {'있음' if snapshot.changed else '없음'}"

    @admin.display(description="브랜드별 검수")
    def brand_review(self, obj):
        from django.utils.html import format_html

        return format_html(
            '<a href="{}?candidate__id__exact={}">브랜드 조사 후보</a>',
            reverse("admin:advertiser_research_brandsuggestion_changelist"),
            obj.pk,
        )

    def has_add_permission(self, request):
        return False

    def get_urls(self):
        return [
            path(
                "import/",
                self.admin_site.admin_view(self.import_view),
                name="matching_advertisingcandidate_import",
            )
        ] + super().get_urls()

    def import_view(self, request):
        require_directory_manager(request.user)
        if not request.user.has_perm("matching.add_advertisingcandidate"):
            raise PermissionDenied
        rows, token, error = [], "", ""
        if request.method == "POST":
            try:
                if request.POST.get("confirm"):
                    rows = signing.loads(
                        request.POST.get("preview", ""), salt="advertiser-csv", max_age=3600
                    )
                    counts = import_rows(request.user, rows)
                    OperationLog.objects.create(
                        actor=request.user,
                        action=f"영상 CSV 검수 후보 가져오기: {counts['created']}건",
                    )
                    self.message_user(
                        request,
                        f"등록 {counts['created']}건 · 중복 {counts['duplicate']}건 · 오류 {counts['error']}건",
                    )
                    return HttpResponseRedirect(
                        reverse("admin:matching_advertisingcandidate_changelist")
                    )
                upload = request.FILES.get("file")
                if not upload or upload.size > 2 * 1024 * 1024:
                    raise ValidationError("2MB 이하의 CSV 파일을 선택해 주세요.")
                rows = preview_csv(upload.read())
                token = signing.dumps(rows, salt="advertiser-csv", compress=True)
            except (ValidationError, signing.BadSignature) as exc:
                error = (
                    " ".join(exc.messages)
                    if isinstance(exc, ValidationError)
                    else "미리보기가 만료되었습니다. 다시 가져와 주세요."
                )
        return TemplateResponse(
            request,
            "admin/candidate_import.html",
            {
                **self.admin_site.each_context(request),
                "title": "영상 CSV 가져오기",
                "rows": rows,
                "preview": token,
                "error": error,
                "opts": self.model._meta,
            },
        )

    @transaction.atomic
    @advertiser_write()
    def save_model(self, request, obj, form, change):
        require_directory_manager(request.user)
        require_advertiser_derivation()
        entry = form.cleaned_data.get("advertiser") or form.cleaned_data.get("new_entry")
        if entry:
            if entry._state.adding:
                entry.created_by = entry.updated_by = request.user
                entry.save()
            # 명시적으로 지정한 기업만 연결한다. 여러 광고주인 영상은 다시 지정할 수 있다.
            CompanyAdvertisingEvidence.objects.get_or_create(
                entry=entry,
                url=obj.url,
                defaults={
                    "source": "YOUTUBE",
                    "title": obj.title,
                    "channel_name": obj.channel_name,
                    "published_on": obj.published_on,
                    "candidate": obj,
                    "checked_on": timezone.localdate(),
                },
            )
            obj.status = "REVIEWED"
        super().save_model(request, obj, form, change)
        OperationLog.objects.create(
            actor=request.user, directory_entry=entry, action="수집 영상 검수"
        )


class OutreachForm(forms.ModelForm):
    request_key = forms.UUIDField(widget=forms.HiddenInput, initial=uuid.uuid4)

    class Meta:
        model = OutreachRecord
        fields = [
            "advertiser",
            "offer",
            "method",
            "contact",
            "delivered_at",
            "responded_at",
            "response",
            "next_contact_at",
        ]

    def clean(self):
        data = super().clean()
        offer = data.get("offer")
        if offer and data.get("advertiser") and offer.advertiser_id != data["advertiser"].pk:
            raise ValidationError("기업과 제안이 일치하지 않습니다.")
        validate_outreach(
            OutreachRecord(
                **{
                    field: data.get(field)
                    for field in self.Meta.fields
                    if field not in {"offer", "advertiser"}
                }
            ),
            offer,
        )
        return data


@admin.register(OutreachRecord)
class OutreachAdmin(ProtectedAdmin):
    form = OutreachForm
    list_display = [
        "advertiser",
        "offer",
        "method",
        "delivered_at",
        "responded_at",
        "next_contact_at",
        "recorded_by",
    ]
    list_filter = ["method", ("delivered_at", admin.EmptyFieldListFilter)]
    search_fields = ["advertiser__name", "offer__channel__metadata__title"]
    autocomplete_fields = ["advertiser", "offer"]

    def has_add_permission(self, request):
        return super().has_add_permission(request) and request.user.has_perm(
            "matching.change_companydirectoryentry"
        )

    def has_change_permission(self, request, obj=None):
        return False

    def get_readonly_fields(self, request, obj=None):
        return (
            [field.name for field in OutreachRecord._meta.fields]
            if obj
            else ["recorded_by", "created_at"]
        )

    def get_fields(self, request, obj=None):
        return (
            self.get_readonly_fields(request, obj)
            if obj
            else [
                *OutreachForm.Meta.fields,
                "request_key",
                "recorded_by",
                "created_at",
            ]
        )

    def save_model(self, request, obj, form, change):
        from .admin import adopt_saved_instance

        data = {
            field: form.cleaned_data[field]
            for field in OutreachForm.Meta.fields
            if field not in {"offer", "advertiser"}
        }
        saved = record_outreach(
            request.user,
            obj.offer_id,
            advertiser_id=obj.advertiser_id,
            client_key=form.cleaned_data["request_key"],
            **data,
        )
        adopt_saved_instance(obj, saved)
