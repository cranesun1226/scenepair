import base64
import hashlib
from dataclasses import dataclass, field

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

    def cancel_full(self, payment_key, reason, idempotency_key, *, amount):
        digest = hashlib.sha256(f"{payment_key}:{idempotency_key}".encode()).hexdigest()[:32]
        return CancelResult(f"fake_cancel_{digest}", amount, timezone.now())


class TossProvider:
    api_origin = "https://api.tosspayments.com"

    def _headers(self, idempotency_key=None):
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
        if response.status_code >= 400:
            code = str(response.json().get("code", "PROVIDER_REJECTED"))[:64]
            raise ProviderError(code, uncertain=False, retryable=False)
        return response.json()

    def _normalize(self, payload):
        raw_method = str(payload.get("method", ""))
        method = {"카드": "CARD"}.get(raw_method, raw_method)
        cancels = tuple(
            CancelResult(
                str(item.get("transactionKey", "")),
                int(item.get("cancelAmount", 0)),
                parse_datetime(str(item.get("canceledAt", ""))),
            )
            for item in payload.get("cancels") or []
            if item.get("transactionKey") and item.get("canceledAt")
        )
        return PaymentResult(
            str(payload.get("status", "")), str(payload.get("paymentKey", "")),
            str(payload.get("orderId", "")), int(payload.get("totalAmount", 0)),
            str(payload.get("currency", "")), method,
            str(payload.get("mId", "")), payload.get("approvedAt"), cancels,
        )

    def confirm(self, payment_key, provider_order_id, amount, idempotency_key):
        payload = self._request("POST", "/v1/payments/confirm", json={"paymentKey": payment_key, "orderId": provider_order_id, "amount": amount}, idempotency_key=idempotency_key)
        return self._normalize(payload)

    def lookup_by_order(self, provider_order_id, **kwargs):
        return self._normalize(self._request("GET", f"/v1/payments/orders/{provider_order_id}"))

    def lookup_by_payment(self, payment_key, **kwargs):
        return self._normalize(self._request("GET", f"/v1/payments/{payment_key}"))

    def cancel_full(self, payment_key, reason, idempotency_key, *, amount):
        payload = self._request("POST", f"/v1/payments/{payment_key}/cancel", json={"cancelReason": reason, "cancelAmount": amount}, idempotency_key=idempotency_key)
        result = self._normalize(payload)
        if not result.cancels:
            raise ProviderError("CANCEL_NOT_CONFIRMED", uncertain=True, retryable=True)
        return result.cancels[-1]


def get_provider(provider=None):
    selected = provider or settings.BILLING_PROVIDER
    if selected == "fake":
        return FakeProvider()
    if selected == "toss":
        return TossProvider()
    raise ProviderError("UNSUPPORTED_PROVIDER")
