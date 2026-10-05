"""사용자 입력의 범위와 협업 조건을 검증한다."""

from django import forms
from django.core.exceptions import ValidationError

from .constants import PPL_TYPES
from .models import BusinessAccount
from .validation import clean_amount


class BusinessForm(forms.ModelForm):
    registration_number = forms.CharField(label="사업자등록번호", max_length=12)
    registered_representative = forms.CharField(label="등록상 대표자", max_length=80)

    class Meta:
        model = BusinessAccount
        fields = ["name", "website", "representative", "contact_phone", "contact_email"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.required = True

    def clean_registration_number(self):
        from compliance.services import registration_number

        return registration_number(self.cleaned_data.get("registration_number"))

    def save(self, commit=True):
        business = super().save(commit=False)
        business._legal_identity = {
            "registration_number": self.cleaned_data["registration_number"],
            "registered_representative": self.cleaned_data["registered_representative"],
        }
        if commit:
            business.save()
        return business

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


def clean_ppl_prices(raw):
    """유형별 단일 확정가를 검증한다. 제공하는 유형만 담되 최소 1개는 필수다."""
    if not isinstance(raw, dict) or not raw:
        raise ValidationError("제공하는 PPL 유형의 확정가를 1개 이상 입력해 주세요.")
    prices = {}
    for code, value in raw.items():
        if code not in PPL_TYPES:
            raise ValidationError("PPL 유형을 확인해 주세요.")
        prices[code] = clean_amount(value, f"{PPL_TYPES[code]['label']} 확정가")
    return prices


def form_instance(form):
    if not form.is_valid():
        raise ValidationError(
            {
                field: [str(message) for message in messages]
                for field, messages in form.errors.items()
            }
        )
    return form.save(commit=False)
