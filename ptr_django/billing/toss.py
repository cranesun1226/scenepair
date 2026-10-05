"""토스 응답을 서버에서 검증한다. HTTP 오류 본문과 결제 키는 밖으로 전달하지 않는다."""

import base64
import hashlib
import re
from urllib.parse import urlsplit

import requests
from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.views.decorators.debug import sensitive_variables

from .errors import BillingError

BASE = "https://api.tosspayments.com/v1/payments"


def safe_receipt_url(data):
    value = (data.get("receipt") or {}).get("url") if isinstance(data.get("receipt"), dict) else ""
    if not value and isinstance(data.get("cashReceipt"), dict):
        value = data["cashReceipt"].get("receiptUrl")
    if not isinstance(value, str) or len(value) > 1000:
        return ""
    try:
        parsed = urlsplit(value)
        if (
            parsed.scheme == "https"
            and not parsed.username
            and not parsed.password
            and parsed.port in (None, 443)
            and (
                parsed.hostname == "tosspayments.com"
                or (parsed.hostname or "").endswith(".tosspayments.com")
            )
        ):
            return value
    except ValueError:
        pass
    return ""


# 명시적인 취소 거절만 예약 해제 후보로 삼는다. 중복 처리 중·미확인
# 제공자 오류는 HTTP 4xx여도 기존 취소가 실행 중일 수 있다.
REFUND_REJECTIONS = frozenset(
    {
        "NOT_ALLOWED_PARTIAL_REFUND",
        "NOT_CANCELABLE_PAYMENT",
        "EXCEED_MAX_REFUND_DUE",
        "EXCEED_CANCEL_AMOUNT_DISCOUNT_AMOUNT",
        "NOT_CANCELABLE_PAYMENT_FOR_DORMANT_USER",
    }
)


class ProviderFailure(Exception):
    def __init__(self, code, uncertain=False):
        self.code, self.uncertain = code, uncertain
        super().__init__(code)


@sensitive_variables()
def encrypt(key):
    return Fernet(settings.PAYMENT_TOKEN_ENCRYPTION_KEY.encode()).encrypt(key.encode()).decode()


@sensitive_variables()
def decrypt(key):
    try:
        value = (
            Fernet(settings.PAYMENT_TOKEN_ENCRYPTION_KEY.encode()).decrypt(key.encode()).decode()
        )
        if not valid_key(value):
            raise ValueError
        return value
    except (ValueError, InvalidToken):
        raise ProviderFailure("PAYMENT_KEY_UNAVAILABLE", True) from None


def key_hash(key):
    return hashlib.sha256(key.encode()).hexdigest()


def valid_key(key):
    # 키가 경로·쿼리·프래그먼트 또는 인코딩된 경로 구분자로 해석되지 않게 한다.
    return (
        isinstance(key, str) and re.fullmatch(r"(?!\.\.?$)[A-Za-z0-9._~-]{1,300}", key) is not None
    )


@sensitive_variables()
def call(method, path="", *, payload=None, idempotency=None):
    if settings.TOSS_MODE == "off" or not settings.TOSS_SECRET_KEY:
        raise BillingError("PAYMENT_UNAVAILABLE", "결제 연결을 준비 중입니다.", 503)
    headers = {
        "Authorization": "Basic "
        + base64.b64encode((settings.TOSS_SECRET_KEY + ":").encode()).decode()
    }
    if idempotency:
        headers["Idempotency-Key"] = str(idempotency)
    try:
        response = requests.request(
            method, BASE + path, headers=headers, json=payload, timeout=(5, 20)
        )
        data = response.json()
    except (requests.RequestException, ValueError):
        raise ProviderFailure("PROVIDER_TIMEOUT", True) from None
    if not isinstance(data, dict):
        raise ProviderFailure("INVALID_PROVIDER_RESPONSE", True)
    if response.status_code >= 400:
        code = str(data.get("code", "PROVIDER_ERROR"))
        code = code if re.fullmatch(r"[A-Z_]{1,64}", code) else "PROVIDER_ERROR"
        raise ProviderFailure(
            code,
            response.status_code >= 500
            or response.status_code in {408, 409, 429}
            or code == "FORBIDDEN_CONSECUTIVE_REQUEST",
        )
    return data


def lookup(order):
    path = (
        "/" + decrypt(order.payment_key_encrypted)
        if order.payment_key_encrypted
        else "/orders/" + str(order.pk)
    )
    return call("GET", path)


def confirm(order, key):
    return call(
        "POST",
        "/confirm",
        payload={"paymentKey": key, "orderId": str(order.pk), "amount": order.amount},
        idempotency="confirm-" + str(order.pk),
    )


def cancel(order, refund):
    return call(
        "POST",
        "/" + decrypt(order.payment_key_encrypted) + "/cancel",
        payload={"cancelReason": "미사용 크레딧 환불", "cancelAmount": refund.amount},
        idempotency="refund-" + str(refund.pk),
    )


def validate(order, data):
    if not isinstance(data, dict):
        raise ProviderFailure("PAYMENT_MISMATCH", True)
    key = data.get("paymentKey")
    if not valid_key(key):
        raise ProviderFailure("PAYMENT_MISMATCH", True)
    state, method = data.get("status"), data.get("method")
    if not isinstance(state, str) or state not in {
        "READY",
        "IN_PROGRESS",
        "WAITING_FOR_DEPOSIT",
        "DONE",
        "CANCELED",
        "PARTIAL_CANCELED",
        "ABORTED",
        "EXPIRED",
    }:
        raise ProviderFailure("PAYMENT_MISMATCH", True)
    if (
        data.get("orderId") != str(order.pk)
        or type(data.get("totalAmount")) is not int
        or data["totalAmount"] != order.amount
        or data.get("currency") != "KRW"
        or (
            method not in ("카드", "간편결제")
            and not (method is None and state in {"READY", "IN_PROGRESS", "ABORTED", "EXPIRED"})
        )
        or (order.payment_key_hash and key_hash(key) != order.payment_key_hash)
    ):
        raise ProviderFailure("PAYMENT_MISMATCH", True)
    cancels = data.get("cancels")
    cancels = [] if cancels is None else cancels
    if not isinstance(cancels, list) or any(
        not isinstance(c, dict) or type(c.get("cancelAmount")) is not int or c["cancelAmount"] <= 0
        for c in cancels
    ):
        raise ProviderFailure("PAYMENT_MISMATCH", True)
    if any(c.get("cancelStatus") != "DONE" for c in cancels):
        raise ProviderFailure("CANCEL_UNCONFIRMED", True)
    canceled = sum(c["cancelAmount"] for c in cancels)
    if (
        canceled > order.amount
        or data.get("status") == "CANCELED"
        and canceled != order.amount
        or data.get("status") == "PARTIAL_CANCELED"
        and not 0 < canceled < order.amount
        or data.get("status") == "DONE"
        and canceled
    ):
        raise ProviderFailure("PAYMENT_MISMATCH", True)
    return key, canceled
