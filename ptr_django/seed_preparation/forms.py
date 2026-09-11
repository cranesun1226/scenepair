import json

from django import forms

from .models import SeedCohort


class ReviewDecisionForm(forms.Form):
    expected_lock_version = forms.IntegerField(min_value=1)
    subject_hash = forms.CharField(min_length=64, max_length=64)
    decision = forms.ChoiceField(choices=[
        ("approve", "승인"), ("request_changes", "보완 요청"), ("reject", "거절")
    ])
    checklist = forms.CharField(widget=forms.Textarea, help_text="제품: pass 항목 JSON, 소재: revision별 항목 JSON")
    cohort = forms.ModelChoiceField(queryset=SeedCohort.objects.all(), required=False)
    cohort_version = forms.IntegerField(min_value=1, required=False)
    public_reason = forms.CharField(min_length=10, max_length=1500, widget=forms.Textarea)
    internal_note = forms.CharField(max_length=3000, required=False, widget=forms.Textarea)
    requested_fields = forms.CharField(required=False, help_text="쉼표로 구분")
    return_to = forms.ChoiceField(choices=[("", "-"), ("creative", "소재"), ("product", "제품")], required=False)
    problem_revision_ids = forms.CharField(required=False, help_text="쉼표로 구분")
    reason_code = forms.CharField(max_length=64, required=False)

    def clean_checklist(self):
        try:
            value = json.loads(self.cleaned_data["checklist"])
        except json.JSONDecodeError as exc:
            raise forms.ValidationError("올바른 JSON을 입력해주세요.") from exc
        if not isinstance(value, dict):
            raise forms.ValidationError("체크리스트는 JSON 객체여야 합니다.")
        return value

    def clean_requested_fields(self):
        return [item.strip() for item in self.cleaned_data.get("requested_fields", "").split(",") if item.strip()]

    def clean_problem_revision_ids(self):
        return [item.strip() for item in self.cleaned_data.get("problem_revision_ids", "").split(",") if item.strip()]
