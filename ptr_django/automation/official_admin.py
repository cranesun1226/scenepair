from django import forms
from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.http import HttpResponseRedirect
from django.utils.html import format_html

from config.admin_mixins import ProtectedAdmin, ReadOnlyAdmin, admin_change_link

from .models import OfficialSourceCandidate, OfficialSourceReview
from .official_sources import (
    duplicate_holds,
    hold_reasons,
    register_draft,
    review_candidate,
    save_candidate,
    text_only,
    validate_payload,
)


class OfficialForm(forms.ModelForm):
    expected_revision = forms.IntegerField(widget=forms.HiddenInput, required=True, initial=0)
    logo_file = forms.FileField(label="원본 출처에서 확보한 로고 파일", required=False)
    decision = forms.ChoiceField(
        label="이번 처리",
        choices=[
            ("SAVE", "후보 저장"),
            ("HOLD", "보류 기록"),
            ("APPROVE", "내용 검수 승인"),
            ("REGISTER", "승인된 후보를 비공개 초안으로 인계·갱신"),
        ],
    )
    reason = forms.CharField(label="확인 내용·보류 사유", max_length=2000, widget=forms.Textarea)

    class Meta:
        model = OfficialSourceCandidate
        fields = ["payload"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["expected_revision"].initial = self.instance.revision
        if "payload" in self.fields:
            self.fields[
                "payload"
            ].help_text = "공식자료 JSON 형식은 개발 안내의 공식자료 후보 절차를 따릅니다. 미확인 값은 null로 남깁니다. 사실형 WITH_LOGO에는 source_basis·FACTUAL_DIRECTORY_IDENTIFICATION use_context·PERMISSION_EVIDENCE 또는 CONTEXTUAL_ASSESSMENT use_review가 필요합니다. 출처 발견은 허락 확인이 아니며 적용·공개는 별도 검수합니다."

    def clean(self):
        data = super().clean()
        payload = data.get("payload")
        if payload is not None:
            validate_payload(payload)
            if not self.instance._state.adding and str(self.instance.pk) != payload["candidate_id"]:
                raise ValidationError("기존 후보 ID를 바꿀 수 없습니다.")
        return data


@admin.register(OfficialSourceCandidate)
class OfficialCandidateAdmin(ProtectedAdmin):
    form = OfficialForm
    list_display = ["brand", "status", "readiness", "revision", "company_link", "updated_at"]
    list_filter = ["status"]
    search_fields = ["brand"]
    readonly_fields = [
        "brand",
        "status",
        "revision",
        "readiness",
        "company_link",
        "review_link",
        "logo_preview",
    ]
    fields = [
        "brand",
        "status",
        "readiness",
        "revision",
        "company_link",
        "review_link",
        "payload",
        "logo_preview",
        "logo_file",
        "decision",
        "reason",
        "expected_revision",
    ]
    actions = None

    def get_fields(self, request, obj=None):
        if obj and not self.has_change_permission(request, obj):
            return [
                "brand",
                "status",
                "readiness",
                "revision",
                "company_link",
                "review_link",
                "payload",
                "logo_preview",
            ]
        return super().get_fields(request, obj)

    def get_readonly_fields(self, request, obj=None):
        fields = list(super().get_readonly_fields(request, obj))
        if obj and not self.has_change_permission(request, obj):
            fields.append("payload")
        return fields

    def readiness(self, obj):
        if obj.deleted_company_id:
            return "삭제 기록에 보존 · 재등록 금지"
        if not obj.payload:
            return "독립 공식 자료를 입력해 주세요."
        holds = hold_reasons(obj.payload, logo=obj.logo) + duplicate_holds(obj.payload, obj.pk)
        if obj.company_id:
            holds = [reason for reason in holds if reason != "identity.existing_directory_brand"]
        return ", ".join(holds) or "보류 항목 없음 · 운영 검수 필요"

    def company_link(self, obj):
        return admin_change_link(obj.company or obj.deleted_company)

    def review_link(self, obj):
        return admin_change_link(obj.approved_review)

    def logo_preview(self, obj):
        # Inline data avoids server-side fetches or a new unprotected asset route.
        import base64

        if not obj.logo:
            if obj.payload and text_only(obj.payload):
                return "로고 생략 · 텍스트 전용 공개"
            return "파일 미확인 · 원본 출처와 사용 범위를 별도로 확인해 주세요."
        return format_html(
            '<img src="data:image/webp;base64,{}" style="max-width:180px;max-height:100px" alt="공식 자료 후보 로고">',
            base64.b64encode(bytes(obj.logo)).decode(),
        )

    def has_change_permission(self, request, obj=None):
        return super().has_change_permission(request, obj) and (
            obj is None or not obj.deleted_company_id
        )

    def save_model(self, request, obj, form, change):
        data = form.cleaned_data
        saved, _ = save_candidate(
            request.user,
            data["payload"],
            expected_revision=data["expected_revision"],
            upload=data.get("logo_file"),
            reason=data["reason"],
        )
        if data["decision"] in {"APPROVE", "HOLD"}:
            saved = review_candidate(
                request.user,
                saved.pk,
                expected_revision=saved.revision,
                approve=data["decision"] == "APPROVE",
                reason=data["reason"],
            )
        elif data["decision"] == "REGISTER":
            register_draft(request.user, saved.pk, expected_revision=saved.revision)
            saved.refresh_from_db()
        for field in obj._meta.concrete_fields:
            setattr(obj, field.attname, getattr(saved, field.attname))
        obj._state.adding = False

    def changeform_view(self, request, object_id=None, form_url="", extra_context=None):
        try:
            return super().changeform_view(request, object_id, form_url, extra_context)
        except ValidationError as exc:
            self.message_user(request, "; ".join(exc.messages), messages.ERROR)
            return HttpResponseRedirect(request.path)


@admin.register(OfficialSourceReview)
class OfficialReviewAdmin(ReadOnlyAdmin):
    list_display = ["candidate", "revision", "action", "actor", "created_at"]
    list_filter = ["action"]
    readonly_fields = [field.name for field in OfficialSourceReview._meta.fields]
