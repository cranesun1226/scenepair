"""토스 응답을 서버에서 검증한다. HTTP 오류 본문과 결제 키는 밖으로 전달하지 않는다."""
import base64
import hashlib
import re

import requests
from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.views.decorators.debug import sensitive_variables

from .errors import BillingError

BASE = "https://api.tosspayments.com/v1/payments"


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
        return Fernet(settings.PAYMENT_TOKEN_ENCRYPTION_KEY.encode()).decrypt(key.encode()).decode()
    except (ValueError, InvalidToken):
        raise ProviderFailure("PAYMENT_KEY_UNAVAILABLE", True) from None


def key_hash(key):
    return hashlib.sha256(key.encode()).hexdigest()


@sensitive_variables()
def call(method, path="", *, payload=None, idempotency=None):
    if settings.TOSS_MODE == "off" or not settings.TOSS_SECRET_KEY:
        raise BillingError("PAYMENT_UNAVAILABLE", "결제 연결을 준비 중입니다.", 503)
    headers = {"Authorization": "Basic " + base64.b64encode((settings.TOSS_SECRET_KEY + ":").encode()).decode()}
    if idempotency:
        headers["Idempotency-Key"] = str(idempotency)
    try:
        response = requests.request(method, BASE + path, headers=headers, json=payload, timeout=(5, 20))
        data = response.json()
    except (requests.RequestException, ValueError):
        raise ProviderFailure("PROVIDER_TIMEOUT", True) from None
    if not isinstance(data, dict):
        raise ProviderFailure("INVALID_PROVIDER_RESPONSE", True)
    if response.status_code >= 400:
        code = str(data.get("code", "PROVIDER_ERROR"))
        code = code if re.fullmatch(r"[A-Z_]{1,64}", code) else "PROVIDER_ERROR"
        raise ProviderFailure(code, response.status_code >= 500 or response.status_code == 429)
    return data


def lookup(order):
    path = "/" + decrypt(order.payment_key_encrypted) if order.payment_key_encrypted else "/orders/" + str(order.pk)
    return call("GET", path)


def confirm(order, key):
    return call("POST", "/confirm", payload={"paymentKey": key, "orderId": str(order.pk), "amount": order.amount}, idempotency="confirm-" + str(order.pk))


def cancel(order, refund):
    return call("POST", "/" + decrypt(order.payment_key_encrypted) + "/cancel",
                payload={"cancelReason": "미사용 크레딧 환불", "cancelAmount": refund.amount},
                idempotency="refund-" + str(refund.pk))


def validate(order, data):
    key = data.get("paymentKey")
    if not isinstance(key, str) or not 1 <= len(key) <= 300 or "/" in key:
        raise ProviderFailure("PAYMENT_MISMATCH", True)
    if (data.get("orderId") != str(order.pk) or type(data.get("totalAmount")) is not int
            or data["totalAmount"] != order.amount or data.get("currency") != "KRW"
            or data.get("method") not in {"카드", "간편결제"}
            or (order.payment_key_hash and key_hash(key) != order.payment_key_hash)):
        raise ProviderFailure("PAYMENT_MISMATCH", True)
    cancels = data.get("cancels") or []
    if not isinstance(cancels, list) or any(not isinstance(c, dict) or type(c.get("cancelAmount")) is not int or c["cancelAmount"] <= 0 for c in cancels):
        raise ProviderFailure("PAYMENT_MISMATCH", True)
    if any(c.get("cancelStatus") != "DONE" for c in cancels):
        raise ProviderFailure("CANCEL_UNCONFIRMED", True)
    canceled = sum(c["cancelAmount"] for c in cancels)
    if (canceled > order.amount
            or data.get("status") == "CANCELED" and canceled != order.amount
            or data.get("status") == "PARTIAL_CANCELED" and not 0 < canceled < order.amount
            or data.get("status") == "DONE" and canceled):
        raise ProviderFailure("PAYMENT_MISMATCH", True)
    return key, canceled
