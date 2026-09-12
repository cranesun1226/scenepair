from django import forms


class BillingActionForm(forms.Form):
    action = forms.ChoiceField(label="운영 조작", choices=[
        ("refresh", "PG 상태 재조회"), ("cancel", "주문 전체 취소"),
        ("refund_remaining", "확인된 잔여액 전체 환급"),
    ])
    expected_version = forms.IntegerField(widget=forms.HiddenInput())
    expected_remaining = forms.IntegerField(required=False, widget=forms.HiddenInput())
    reason = forms.CharField(label="처리 사유", min_length=10, max_length=500,
                            widget=forms.Textarea(attrs={"rows": 3}),
                            help_text="개인정보와 결제 키를 입력하지 마세요.")
