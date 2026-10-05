"""DB 정수 범위와 브라우저의 원 단위 정밀도를 함께 지키는 입력 검증."""

from django.core.exceptions import ValidationError

from .constants import PPL_TYPES, SHARED_FIELDS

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
        raise ValidationError(
            f"{label}은(는) {minimum}~{MAX_EXACT_AMOUNT:,}원 범위로 입력해 주세요."
        )
    return amount


def clean_fee_range(data, prefix, label):
    fee_min = clean_amount(data.get(f"{prefix}_min"), f"{label} 최소 금액", allow_zero=True)
    raw_max = data.get(f"{prefix}_max")
    fee_max = (
        None
        if raw_max in (None, "")
        else clean_amount(raw_max, f"{label} 최대 금액", allow_zero=True)
    )
    if fee_max is not None and fee_max < fee_min:
        raise ValidationError(f"{label} 최대 금액은 최소 금액 이상으로 입력해 주세요.")
    if fee_min == 0 and fee_max in (None, 0):
        raise ValidationError(f"{label}을 입력해 주세요.")
    return fee_min, fee_max


def clean_exact_fee(data, label):
    return clean_amount(data.get("creator_fee"), f"{label} 확정가")


def clean_ppl_type(data):
    """지원·응답의 PPL 유형을 검증한다."""
    code = str(data.get("ppl_type", "")).strip()
    if code not in PPL_TYPES:
        raise ValidationError("PPL 유형을 선택해 주세요.") from None
    return code


def clean_application_pitch(data):
    """지원·지원 수정의 보수·유형·아이디어·일정·공유 항목을 검증한다."""
    fee = clean_exact_fee(data, "희망 보수")
    ppl_type = clean_ppl_type(data)
    idea = str(data.get("idea", "")).strip()
    schedule = str(data.get("available_schedule", "") or "").strip()
    fields = data.get("shared_fields", [])
    if (
        not idea
        or len(idea) > 5000
        or len(schedule) > 300
        or not isinstance(fields, list)
        or not set(fields).issubset(SHARED_FIELDS)
    ):
        raise ValidationError("희망 보수·유형·아이디어와 올바른 공유 항목을 입력해 주세요.")
    return fee, ppl_type, idea, schedule, fields
