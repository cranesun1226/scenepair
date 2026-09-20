"""DB 정수 범위와 브라우저의 원 단위 정밀도를 함께 지키는 입력 검증."""

from django.core.exceptions import ValidationError

MAX_EXACT_AMOUNT = 2**53 - 1


def clean_amount(raw, label, *, allow_zero=False):
    if isinstance(raw, bool) or not isinstance(raw, (int, float, str)):
        raise ValidationError(f"{label}을(를) 정수로 입력해 주세요.")
    if isinstance(raw, float) and not raw.is_integer():
        raise ValidationError(f"{label}을(를) 정수로 입력해 주세요.")
    try:
        amount = int(raw)
    except (ValueError, OverflowError):
        raise ValidationError(f"{label}을(를) 정수로 입력해 주세요.") from None
    minimum = 0 if allow_zero else 1
    if not minimum <= amount <= MAX_EXACT_AMOUNT:
        raise ValidationError(f"{label}은(는) {minimum}~{MAX_EXACT_AMOUNT:,}원 범위로 입력해 주세요.")
    return amount


def clean_fee_range(data, prefix, label):
    fee_min = clean_amount(data.get(f"{prefix}_min"), f"{label} 최소 금액", allow_zero=True)
    raw_max = data.get(f"{prefix}_max")
    fee_max = None if raw_max in (None, "") else clean_amount(raw_max, f"{label} 최대 금액", allow_zero=True)
    if fee_max is not None and fee_max < fee_min:
        raise ValidationError(f"{label} 최대 금액은 최소 금액 이상으로 입력해 주세요.")
    if fee_min == 0 and fee_max in (None, 0):
        raise ValidationError(f"{label}을 입력해 주세요.")
    return fee_min, fee_max
