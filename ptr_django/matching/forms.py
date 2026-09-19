"""사용자 입력의 범위와 캠페인 조건을 검증한다."""

from django import forms

from .constants import (
    CAMPAIGN_DELIVERABLES_MAX_LENGTH,
    CAMPAIGN_OBJECTIVES,
    CAMPAIGN_RIGHTS_MAX_LENGTH,
    CATEGORIES,
    CONTENT_FORMATS,
    join_list,
    split_list,
    valid_availability,
    valid_schedule,
)
from .models import BusinessAccount, Campaign, CollaborationProfile


class BusinessForm(forms.ModelForm):
    class Meta:
        model = BusinessAccount
        fields = ["name", "website", "representative", "contact_phone", "contact_email"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.required = True

    def clean_contact_phone(self):
        """구분자를 제거하고 국가번호를 국내 형식으로 통일해 저장한다."""
        raw = str(self.cleaned_data.get("contact_phone") or "").strip()
        digits = "".join(ch for ch in raw if ch.isdigit())
        if raw.replace(" ", "").replace("-", "").startswith("+82"):
            digits = "0" + digits[2:] if digits.startswith("82") else digits
        if not digits.startswith("0") or not 9 <= len(digits) <= 11:
            raise forms.ValidationError("담당자 전화번호를 확인해 주세요.")
        return digits

    def clean_contact_email(self):
        return str(self.cleaned_data.get("contact_email") or "").strip().lower()


class CampaignForm(forms.ModelForm):
    deliverables = forms.CharField(
        max_length=CAMPAIGN_DELIVERABLES_MAX_LENGTH, widget=forms.Textarea
    )
    rights = forms.CharField(max_length=CAMPAIGN_RIGHTS_MAX_LENGTH, widget=forms.Textarea)

    class Meta:
        model = Campaign
        fields = [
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
        ]

    def __init__(self, *args, require_complete=True, **kwargs):
        super().__init__(*args, **kwargs)
        self.require_complete = require_complete
        if not require_complete:
            for field in self.fields.values():
                field.required = False

    def clean_title(self):
        """제목은 비워 두면 브랜드와 콘텐츠 형식으로 자동 생성한다."""
        title = str(self.cleaned_data.get("title") or "").strip()
        if title:
            return title
        brand = str(self.data.get("brand") or "").strip()
        format_ = split_list(self.data.get("format") or "")[0:1]
        generated = " · ".join(part for part in [brand, *format_] if part)
        return (generated or "매칭 요청")[:120]

    def clean(self):
        data = super().clean()
        budget_min, budget_max = data.get("budget_min"), data.get("budget_max")
        if self.require_complete:
            if not budget_min or not budget_max or budget_max < budget_min:
                raise forms.ValidationError(
                    "총예산은 양수이며 최대 예산이 최소 예산 이상이어야 합니다."
                )
            if data.get("category") not in CATEGORIES:
                raise forms.ValidationError("업종을 목록에서 선택해 주세요.")
            if data.get("objective") not in CAMPAIGN_OBJECTIVES:
                raise forms.ValidationError("캠페인 목표를 목록에서 선택해 주세요.")
            if data.get("format") not in CONTENT_FORMATS:
                raise forms.ValidationError("콘텐츠 형식을 목록에서 선택해 주세요.")
            if not valid_schedule(data.get("schedule")):
                raise forms.ValidationError("희망 일정을 선택하거나 협의로 지정해 주세요.")
        elif budget_min is not None and budget_max is not None and budget_max < budget_min:
            raise forms.ValidationError("최대 예산은 최소 예산 이상으로 입력해 주세요.")
        revisions = data.get("revisions")
        if revisions is not None and revisions > 20:
            raise forms.ValidationError("수정 횟수는 20회 이하로 입력해 주세요.")
        return data


class CollaborationForm(forms.ModelForm):
    class Meta:
        model = CollaborationProfile
        fields = [
            "available",
            "categories",
            "excluded_categories",
            "minimum_fee",
            "maximum_fee",
            "formats",
            "availability",
            "notes",
        ]

    def _clean_list(self, data, key, allowed):
        items = split_list(data.get(key))
        if any(item not in allowed for item in items):
            raise forms.ValidationError("목록에 없는 값입니다. 선택지에서 골라 주세요.")
        data[key] = join_list(items)

    def clean(self):
        data = super().clean()
        for key in ["categories", "excluded_categories"]:
            self._clean_list(data, key, CATEGORIES)
        self._clean_list(data, "formats", CONTENT_FORMATS)
        if not data.get("available"):
            return data
        if not data.get("formats"):
            raise forms.ValidationError("가능한 콘텐츠 형식을 선택해 주세요.")
        minimum_fee = data.get("minimum_fee")
        maximum_fee = data.get("maximum_fee")
        if minimum_fee is None or not maximum_fee or maximum_fee < minimum_fee:
            raise forms.ValidationError(
                "희망 보수 범위를 입력해 주세요. 최대 보수는 최소 보수 이상이어야 합니다."
            )
        if not valid_availability(data.get("availability")):
            raise forms.ValidationError("가능 일정을 선택하거나 협의로 지정해 주세요.")
        return data
