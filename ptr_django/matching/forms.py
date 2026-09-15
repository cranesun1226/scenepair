"""사용자 입력의 범위와 캠페인 조건을 검증한다."""

from django import forms

from .models import BusinessAccount, Campaign, CollaborationProfile


class BusinessForm(forms.ModelForm):
    class Meta:
        model = BusinessAccount
        fields = ["name", "website", "representative"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.required = True


class CampaignForm(forms.ModelForm):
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
        widgets = {"deliverables": forms.Textarea, "rights": forms.Textarea}

    def clean(self):
        data = super().clean()
        if data.get("budget_min", 0) <= 0 or data.get("budget_max", 0) < data.get("budget_min", 0):
            raise forms.ValidationError(
                "총예산은 양수이며 최대 예산이 최소 예산 이상이어야 합니다."
            )
        if data.get("revisions", 0) > 20:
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
            "formats",
            "availability",
            "notes",
        ]

    def clean(self):
        data = super().clean()
        if data.get("available") and not all(
            data.get(key) for key in ["categories", "formats", "availability"]
        ):
            raise forms.ValidationError("매칭 참여 시 가능 업종·콘텐츠 형식·일정을 입력해 주세요.")
        return data
