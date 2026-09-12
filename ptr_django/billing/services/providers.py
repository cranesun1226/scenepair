import base64
import hashlib
from dataclasses import dataclass, field
from urllib.parse import quote

import httpx
from django.conf import settings
from django.utils import timezone
from django.utils.dateparse import parse_datetime


class ProviderError(Exception):
    def __init__(self, code, *, uncertain=False, retryable=False):
        super().__init__(code)
        self.code = code
        self.uncertain = uncertain
        self.retryable = retryable


@dataclass(frozen=True)
class PaymentResult:
    status: str
    payment_key: str
    order_id: str
    total_amount: int
    currency: str
    method: str
    mid: str
    approved_at: object = None
    cancels: tuple = field(default_factory=tuple)
    balance_amount: int | None = None


@dataclass(frozen=True)
class CancelResult:
    transaction_id: str
    amount: int
    canceled_at: object


class FakeProvider:
    def _result(self, payment_key, order_id, amount):
        if "timeout" in payment_key:
            raise ProviderError("PROVIDER_TIMEOUT", uncertain=True, retryable=True)
        if "failed" in payment_key:
            return PaymentResult("ABORTED", payment_key, order_id, amount, "KRW", "CARD", "test_fake")
        return PaymentResult("DONE", payment_key, order_id, amount, "KRW", "CARD", "test_fake", timezone.now())

    def confirm(self, payment_key, provider_order_id, amount, idempotency_key):
        return self._result(payment_key, provider_order_id, amount)

    def lookup_by_order(self, provider_order_id, *, payment_key="", amount=0):
        if not payment_key:
            raise ProviderError("PAYMENT_NOT_FOUND", retryable=True)
        return self._result(payment_key, provider_order_id, amount)

    def lookup_by_payment(self, payment_key, *, provider_order_id="", amount=0):
        return self._result(payment_key, provider_order_id, amount)

    def cancel_full(self, payment_key, reason, idempotency_key, *, amount, provider_order_id="", total_amount=None):
        digest = hashlib.sha256(f"{payment_key}:{idempotency_key}".encode()).hexdigest()[:32]
        return PaymentResult(
            "CANCELED", payment_key, provider_order_id, total_amount or amount,
            "KRW", "CARD", "test_fake", timezone.now(),
            (CancelResult(f"fake_cancel_{digest}", amount, timezone.now()),), 0,
        )


class TossProvider:
    api_origin = "https://api.tosspayments.com"

    def _headers(self, idempotency_key=None):
        if not settings.TOSS_TEST_SECRET_KEY.startswith(("test_sk_", "test_gsk_")):
            raise ProviderError("TEST_PROVIDER_NOT_CONFIGURED")
        token = base64.b64encode(f"{settings.TOSS_TEST_SECRET_KEY}:".encode()).decode()
        headers = {"Authorization": f"Basic {token}", "Content-Type": "application/json"}
        if idempotency_key:
            headers["Idempotency-Key"] = str(idempotency_key)
        return headers

    def _request(self, method, path, *, json=None, idempotency_key=None):
        try:
            response = httpx.request(method, f"{self.api_origin}{path}", json=json, headers=self._headers(idempotency_key), timeout=10)
        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            raise ProviderError("PROVIDER_NETWORK", uncertain=method != "GET", retryable=True) from exc
        if response.status_code >= 500:
            raise ProviderError("PROVIDER_5XX", uncertain=method != "GET", retryable=True)
        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderError("PROVIDER_INVALID_RESPONSE", uncertain=method != "GET", retryable=True) from exc
        if not isinstance(payload, dict):
            raise ProviderError("PROVIDER_INVALID_RESPONSE", uncertain=method != "GET", retryable=True)
        if response.status_code >= 400:
            code = str(payload.get("code", "PROVIDER_REJECTED"))[:64]
            retryable = response.status_code == 429 or code in {
                "NOT_FOUND_PAYMENT", "PAYMENT_NOT_FOUND", "ALREADY_PROCESSED_PAYMENT",
                "ALREADY_CANCELED_PAYMENT", "DUPLICATED_REQUEST",
            }
            raise ProviderError(code, uncertain=method != "GET", retryable=retryable)
        return payload

    def _normalize(self, payload):
        def amount(value):
            if type(value) is not int or value < 0:
                raise ProviderError("PROVIDER_INVALID_AMOUNT")
            return value

        def timestamp(value):
            try:
                parsed = parse_datetime(str(value))
            except ValueError:
                parsed = None
            if not parsed or timezone.is_naive(parsed):
                raise ProviderError("PROVIDER_INVALID_TIMESTAMP")
            return parsed

        raw_method = str(payload.get("method", ""))
        method = {"카드": "CARD"}.get(raw_method, raw_method)
        cancels = tuple(
            CancelResult(
                str(item.get("transactionKey", "")),
                amount(item.get("cancelAmount")),
                timestamp(item.get("canceledAt")),
            )
            for item in payload.get("cancels") or []
            if item.get("cancelStatus") == "DONE" and item.get("transactionKey")
        )
        return PaymentResult(
            str(payload.get("status", "")), str(payload.get("paymentKey", "")),
            str(payload.get("orderId", "")), amount(payload.get("totalAmount")),
            str(payload.get("currency", "")), method,
            str(payload.get("mId", "")), timestamp(payload["approvedAt"]) if payload.get("approvedAt") else None,
            cancels, amount(payload["balanceAmount"]) if "balanceAmount" in payload else None,
        )

    def confirm(self, payment_key, provider_order_id, amount, idempotency_key):
        payload = self._request("POST", "/v1/payments/confirm", json={"paymentKey": payment_key, "orderId": provider_order_id, "amount": amount}, idempotency_key=idempotency_key)
        return self._normalize(payload)

    def lookup_by_order(self, provider_order_id, **kwargs):
        return self._normalize(self._request("GET", f"/v1/payments/orders/{quote(provider_order_id, safe='')}"))

    def lookup_by_payment(self, payment_key, **kwargs):
        return self._normalize(self._request("GET", f"/v1/payments/{quote(payment_key, safe='')}"))

    def cancel_full(self, payment_key, reason, idempotency_key, *, amount, **kwargs):
        payload = self._request("POST", f"/v1/payments/{quote(payment_key, safe='')}/cancel", json={"cancelReason": reason, "cancelAmount": amount}, idempotency_key=idempotency_key)
        return self._normalize(payload)


def get_provider(provider=None):
    selected = provider or settings.BILLING_PROVIDER
    if selected == "fake":
        if not settings.DEBUG:
            raise ProviderError("FAKE_PROVIDER_FORBIDDEN")
        return FakeProvider()
    if selected == "toss":
        return TossProvider()
    raise ProviderError("UNSUPPORTED_PROVIDER")
