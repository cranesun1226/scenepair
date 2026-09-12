import io
import json
import uuid
from datetime import timedelta

from django.conf import settings
from django.core import signing
from django.core.cache import cache
from django.db import transaction
from django.db.models import Q
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from rest_framework.decorators import api_view, authentication_classes, throttle_classes
from rest_framework.response import Response

from accounts.authentication import AdvertiserSessionAuthentication
from accounts.models import IdempotencyRecord
from accounts.views import api_error, csrf_failure, no_store
from billing.models import (
    BillingOperation,
    BillingWebhookInbox,
    LedgerAccount,
    LedgerTransaction,
    PaymentAttempt,
)
from billing.services.crypto import payment_key_hash
from billing.services.intents import confirm_intent, enqueue_refresh
from billing.services.locking import lock_order
from creative_agent.services.common import canonical_json, content_hash
from creative_agent.services.storage import read_bytes
from growth.views import active_advertiser

from .models import ContractAsset, Enrollment, Order
from .serializers import (
    CancelOrderSerializer,
    ConfirmPaymentSerializer,
    EmptySerializer,
    OrderCreateSerializer,
    QuoteSerializer,
)
from .services import EnrollmentError, create_order, create_quote, request_cancellation
from .services.orders import enqueue

ERRORS = {
    "INVALID_REQUEST": ("입력 내용을 확인해주세요.", 400),
    "AMOUNT_MISMATCH": ("주문 금액이 일치하지 않아 결제를 진행하지 않았어요.", 400),
    "BILLING_DISABLED": ("테스트 참가 신청이 아직 이 계정에 열리지 않았어요.", 403),
    "NOT_FOUND": ("주문을 찾을 수 없어요.", 404),
    "VERSION_CONFLICT": ("다른 곳에서 주문 상태가 변경됐어요.", 409),
    "QUOTE_EXPIRED": ("견적 시간이 지나 새 견적이 필요해요.", 409),
    "QUOTE_STALE": ("준비 내용이 바뀌어 새 견적이 필요해요.", 409),
    "NOTICE_STALE": ("최신 참가 안내를 다시 확인해주세요.", 409),
    "ACTIVE_ENROLLMENT": ("기존 참가 주문을 먼저 확인하거나 취소해주세요.", 409),
    "PAYMENT_KEY_CONFLICT": ("결제 인증 정보가 기존 주문과 일치하지 않아요.", 409),
    "ASSET_INVALID": ("승인 소재 파일을 확인할 수 없어 참가 신청을 중단했어요.", 409),
    "COHORT_VERSION_CHANGED": ("경쟁군 기준이 변경되어 제품 재검토가 필요해요.", 409),
    "PREPARATION_NOT_READY": ("Seed 준비 상태를 다시 확인해주세요.", 409),
    "INVALID_STATE": ("현재 주문 상태에서는 이 작업을 할 수 없어요.", 409),
    "LIMIT_REACHED": ("진행 중인 주문은 계정당 최대 5개예요.", 409),
    "IDEMPOTENCY_CONFLICT": ("같은 요청 키의 내용이 달라요.", 409),
    "REQUEST_IN_PROGRESS": ("이 요청을 처리하고 있어요.", 409),
    "PRECONDITION_REQUIRED": ("최신 주문 상태를 다시 불러와주세요.", 428),
    "RATE_LIMITED": ("잠시 후 상태를 다시 확인해주세요.", 429),
}


def enrollment_error(code, details=None):
    message, status = ERRORS.get(code, ("테스트 참가 요청을 처리하지 못했어요.", 400))
    return no_store(api_error(code, message, status, details))


def parse_key(request):
    try:
        return uuid.UUID(request.headers.get("Idempotency-Key", ""))
    except ValueError:
        return None


def parse_match(request):
    try:
        return int(request.headers.get("If-Match", "").strip().strip('"'))
    except ValueError:
        return None


def context(request, *, mutate=False):
    if mutate and (rejected := csrf_failure(request)):
        return None, rejected
    advertiser, error = active_advertiser(request)
    return advertiser, no_store(error) if error else None


def mutate(request, operation, body, callback, *, order=None):
    key = parse_key(request)
    if not key:
        return enrollment_error("INVALID_REQUEST", {"Idempotency-Key": "요청 키가 필요합니다."})
    match = parse_match(request) if order else None
    if order and match is None:
        return enrollment_error("PRECONDITION_REQUIRED")
    digest = content_hash({"method": request.method, "path": request.path.rstrip("/"), "if_match": match, "body": body})
    try:
        with transaction.atomic():
            record, created = IdempotencyRecord.objects.get_or_create(
                user=request.user,
                operation=operation[:40],
                key=key,
                defaults={"request_hash": digest, "response_status": 0, "response_body": {}, "expires_at": timezone.now() + timedelta(hours=24)},
            )
            record = IdempotencyRecord.objects.select_for_update().get(pk=record.pk)
            if not created:
                if record.request_hash != digest:
                    return enrollment_error("IDEMPOTENCY_CONFLICT")
                if record.response_status:
                    return response(record.response_body, record.response_status)
                return enrollment_error("REQUEST_IN_PROGRESS")
            if order:
                order = lock_order(order.pk)
                if match != order.version:
                    raise EnrollmentError("VERSION_CONFLICT", {"version": order.version})
            status, payload = callback()
            payload = json.loads(canonical_json(payload))
            record.response_status = status
            record.response_body = payload
            record.save(update_fields=["response_status", "response_body"])
        return response(payload, status)
    except EnrollmentError as exc:
        return enrollment_error(exc.code, exc.details)


def response(body, status=200, *, version=None):
    result = no_store(Response(body, status=status))
    if version:
        result["ETag"] = f'"{version}"'
    return result


def quote_data(quote):
    return {"quote_id": str(quote.id), "hash": quote.hash, "expires_at": quote.expires_at, "preparation_version": quote.preparation_version, "snapshot": quote.snapshot}


def order_data(order, *, detailed=True):
    attempt = order.payment_attempt
    enrollments = list(order.enrollments.select_related("reserved_account").order_by("slot"))
    reserved = sum(getattr(item, "reserved_account", None).balance for item in enrollments if getattr(item, "reserved_account", None))
    lot = getattr(attempt, "fund_lot", None)
    pending = 0
    if lot:
        pending = sum(entry.delta for entry in lot.entries.filter(account__kind=LedgerAccount.Kind.REFUND_PENDING))
    allowed = []
    if order.status in {"awaiting_payment", "confirming", "payment_unknown", "queued"}:
        allowed.append("cancel")
    if order.status not in {"refunded", "payment_failed", "cancelled", "expired"}:
        allowed.append("refresh_payment")
    body = {
        "id": str(order.id), "version": order.version, "status": order.status,
        "status_label": order.get_status_display(), "mode": order.mode,
        "product_name": order.contract.snapshot.get("product", {}).get("name", "Seed 테스트 참가"),
        "item_count": int(order.contract.snapshot.get("item_count", 0)),
        "preparation_id": str(order.preparation_id), "contract_id": str(order.contract_id),
        "contract_hash": order.contract.hash, "currency": order.currency,
        "total_amount": order.total_amount, "reserved_amount": reserved,
        "expires_at": order.expires_at,
        "success_url": f"{settings.BILLING_RETURN_ORIGIN}/advertiser/seed/orders/{order.id}/payment-return",
        "fail_url": f"{settings.BILLING_RETURN_ORIGIN}/advertiser/seed/orders/{order.id}/payment-fail",
        "refund_pending_amount": max(pending, 0), "refunded_amount": attempt.refunded_amount,
        "spent_amount": 0, "created_at": order.created_at, "queued_at": order.queued_at,
        "waiting_expires_at": order.queued_at + timedelta(seconds=604_800) if order.queued_at else None,
        "payment": {"status": attempt.status, "provider": attempt.provider, "provider_order_id": attempt.provider_order_id, "last_checked_at": order.last_checked_at},
        "enrollments": [
            {"id": str(item.id), "slot": item.slot, "amount": item.amount, "status": item.status, "asset_url": f"/api/seed-orders/{order.id}/assets/{item.slot}/"}
            for item in enrollments
        ],
        "allowed_actions": allowed,
    }
    if detailed:
        body["contract"] = None if order.content_purged_at else {"snapshot": order.contract.snapshot, "notice_version": order.contract.notice_version, "accepted_at": order.contract.accepted_at}
        body["refund"] = {"status": order.refund.status, "requested_amount": order.refund.requested_amount, "settled_amount": order.refund.settled_amount} if hasattr(order, "refund") else None
        body["events"] = [{"type": event.type, "reason_code": event.reason_code, "summary": event.safe_summary, "occurred_at": event.occurred_at} for event in order.events.all()[:50]]
    return body


@never_cache
@api_view(["GET"])
@authentication_classes([AdvertiserSessionAuthentication])
def billing_config(request):
    advertiser, error = context(request)
    if error:
        return error
    enabled = settings.BILLING_MODE == "test" and advertiser.seed_billing_enabled
    return response({
        "mode": settings.BILLING_MODE, "provider": settings.BILLING_PROVIDER, "enabled": enabled,
        "client_key": settings.TOSS_TEST_CLIENT_KEY if enabled and settings.BILLING_PROVIDER == "toss" else "",
        "variant_key": settings.TOSS_TEST_VARIANT_KEY if enabled and settings.BILLING_PROVIDER == "toss" else "",
        "customer_key": str(advertiser.billing_customer_key) if enabled else "", "methods": ["CARD"],
        "notice_version": "seed-enrollment-test-2026-09.v1",
    })


@never_cache
@api_view(["POST"])
@authentication_classes([AdvertiserSessionAuthentication])
def quotes(request):
    advertiser, error = context(request, mutate=True)
    if error:
        return error
    serializer = QuoteSerializer(data=request.data)
    if not serializer.is_valid():
        return enrollment_error("INVALID_REQUEST", serializer.errors)

    def perform():
        quote, created = create_quote(advertiser, **serializer.validated_data)
        return (201 if created else 200), quote_data(quote)

    return mutate(request, "seed_enrollment_quote", serializer.validated_data, perform)


@never_cache
@api_view(["GET", "POST"])
@authentication_classes([AdvertiserSessionAuthentication])
def orders(request):
    advertiser, error = context(request, mutate=request.method == "POST")
    if error:
        return error
    if request.method == "GET":
        queryset = Order.objects.filter(advertiser=advertiser).select_related("contract", "payment_attempt").order_by("-created_at", "-id")
        status_filter = request.query_params.get("status")
        if status_filter:
            queryset = queryset.filter(status=status_filter)
        cursor = request.query_params.get("cursor")
        if cursor:
            try:
                created_at, identifier = signing.loads(cursor, salt="seed-orders", max_age=86400 * 30)
                queryset = queryset.filter(
                    Q(created_at__lt=created_at)
                    | Q(created_at=created_at, id__lt=identifier)
                )
            except signing.BadSignature:
                return enrollment_error("INVALID_REQUEST")
        items = list(queryset[:21])
        next_cursor = signing.dumps([items[19].created_at.isoformat(), str(items[19].id)], salt="seed-orders") if len(items) > 20 else None
        return response({"items": [order_data(item, detailed=False) for item in items[:20]], "next_cursor": next_cursor})
    serializer = OrderCreateSerializer(data=request.data)
    if not serializer.is_valid():
        return enrollment_error("INVALID_REQUEST", serializer.errors)

    def perform():
        order, created = create_order(advertiser, request.user, serializer.validated_data)
        return (201 if created else 200), order_data(order)

    return mutate(request, "seed_order_create", serializer.validated_data, perform)


@never_cache
@api_view(["GET"])
@authentication_classes([AdvertiserSessionAuthentication])
def enrollments(request):
    advertiser, error = context(request)
    if error:
        return error
    queryset = Enrollment.objects.filter(order__advertiser=advertiser).select_related(
        "order__contract",
    ).order_by("-queued_at", "-id")
    status_filter = request.query_params.get("status")
    if status_filter:
        queryset = queryset.filter(status=status_filter)
    cursor = request.query_params.get("cursor")
    if cursor:
        try:
            queued_at, identifier = signing.loads(
                cursor,
                salt="seed-enrollments",
                max_age=86400 * 30,
            )
            queryset = queryset.filter(
                Q(queued_at__lt=queued_at)
                | Q(queued_at=queued_at, id__lt=identifier)
            )
        except signing.BadSignature:
            return enrollment_error("INVALID_REQUEST")
    items = list(queryset[:21])
    next_cursor = (
        signing.dumps(
            [items[19].queued_at.isoformat(), str(items[19].id)],
            salt="seed-enrollments",
        )
        if len(items) > 20
        else None
    )
    return response(
        {
            "items": [
                {
                    "id": str(item.id),
                    "status": item.status,
                    "status_label": item.get_status_display(),
                    "slot": item.slot,
                    "amount": item.amount,
                    "queued_at": item.queued_at,
                    "expires_at": item.expires_at,
                    "order": {
                        "id": str(item.order_id),
                        "status": item.order.status,
                        "product_name": item.order.contract.snapshot.get("product", {}).get(
                            "name",
                            "Seed 테스트 참가",
                        ),
                    },
                }
                for item in items[:20]
            ],
            "next_cursor": next_cursor,
        }
    )


def owned_order(advertiser, order_id):
    return get_object_or_404(Order.objects.select_related("contract", "payment_attempt"), pk=order_id, advertiser=advertiser)


@never_cache
@api_view(["GET"])
@authentication_classes([AdvertiserSessionAuthentication])
def order_detail(request, order_id):
    advertiser, error = context(request)
    if error:
        return error
    order = owned_order(advertiser, order_id)
    return response(order_data(order), version=order.version)


@never_cache
@api_view(["POST"])
@authentication_classes([AdvertiserSessionAuthentication])
def order_confirm(request, order_id):
    advertiser, error = context(request, mutate=True)
    if error:
        return error
    order = owned_order(advertiser, order_id)
    serializer = ConfirmPaymentSerializer(data=request.data)
    if not serializer.is_valid():
        return enrollment_error("INVALID_REQUEST", serializer.errors)

    def perform():
        operation, _created = confirm_intent(order, serializer.validated_data)
        current = Order.objects.get(pk=order.id)
        return 202, {"operation_id": str(operation.id), "order": order_data(current)}

    return mutate(request, "seed_order_confirm", serializer.validated_data, perform, order=order)


@never_cache
@api_view(["POST"])
@authentication_classes([AdvertiserSessionAuthentication])
def order_refresh(request, order_id):
    advertiser, error = context(request, mutate=True)
    if error:
        return error
    order = owned_order(advertiser, order_id)
    serializer = EmptySerializer(data=request.data)
    if not serializer.is_valid():
        return enrollment_error("INVALID_REQUEST", serializer.errors)

    def perform():
        operation, _created = enqueue_refresh(order)
        return 202, {"operation_id": str(operation.id)}

    return mutate(request, "seed_order_refresh", {}, perform, order=order)


@never_cache
@api_view(["POST"])
@authentication_classes([AdvertiserSessionAuthentication])
def order_cancel(request, order_id):
    advertiser, error = context(request, mutate=True)
    if error:
        return error
    order = owned_order(advertiser, order_id)
    serializer = CancelOrderSerializer(data=request.data)
    if not serializer.is_valid():
        return enrollment_error("INVALID_REQUEST", serializer.errors)

    def perform():
        current, changed = request_cancellation(order, actor=request.user, reason=serializer.validated_data["reason"], note=serializer.validated_data.get("note", ""))
        return (202 if changed and current.status not in {"cancelled", "refunded"} else 200), order_data(current)

    return mutate(request, "seed_order_cancel", serializer.validated_data, perform, order=order)


@never_cache
@api_view(["GET"])
@authentication_classes([AdvertiserSessionAuthentication])
def order_asset(request, order_id, slot):
    advertiser, error = context(request)
    if error:
        return error
    asset = get_object_or_404(ContractAsset, contract__order__id=order_id, contract__order__content_purged_at__isnull=True, contract__advertiser=advertiser, slot=slot)
    file_response = FileResponse(io.BytesIO(read_bytes(asset.private_storage_key)), content_type=asset.mime_type, filename=f"seed-contract-{slot}.png")
    file_response["Cache-Control"] = "private, no-store"
    file_response["X-Content-Type-Options"] = "nosniff"
    return file_response


@never_cache
@api_view(["GET"])
@authentication_classes([AdvertiserSessionAuthentication])
def balance(request):
    advertiser, error = context(request)
    if error:
        return error
    accounts = LedgerAccount.objects.filter(advertiser=advertiser)
    attempts = PaymentAttempt.objects.filter(order__advertiser=advertiser)
    return response({
        "mode": "test", "currency": "KRW",
        "available": sum(item.balance for item in accounts.filter(kind="available")),
        "reserved": sum(item.balance for item in accounts.filter(kind="reserved")),
        "refund_pending": sum(item.balance for item in accounts.filter(kind="refund_pending")),
        "total_paid": sum(item.confirmed_amount for item in attempts),
        "total_refunded": sum(item.refunded_amount for item in attempts),
        "as_of": timezone.now(),
    })


@never_cache
@api_view(["GET"])
@authentication_classes([AdvertiserSessionAuthentication])
def transactions(request):
    advertiser, error = context(request)
    if error:
        return error
    queryset = LedgerTransaction.objects.filter(order__advertiser=advertiser).prefetch_related("entries__account").order_by("-posted_at", "-id")
    order_id = request.query_params.get("order_id")
    if order_id:
        queryset = queryset.filter(order_id=order_id)
    cursor = request.query_params.get("cursor")
    if cursor:
        try:
            posted_at, identifier = signing.loads(
                cursor,
                salt="billing-transactions",
                max_age=86400 * 30,
            )
            queryset = queryset.filter(
                Q(posted_at__lt=posted_at)
                | Q(posted_at=posted_at, id__lt=identifier)
            )
        except signing.BadSignature:
            return enrollment_error("INVALID_REQUEST")
    items = []
    rows = list(queryset[:21])
    for item in rows[:20]:
        user_entries = [entry for entry in item.entries.all() if entry.account.kind != "pg_clearing"]
        amount = max((abs(entry.delta) for entry in user_entries), default=0)
        enrollment_ids = sorted(
            {
                str(entry.account.enrollment_id)
                for entry in user_entries
                if entry.account.enrollment_id
            }
        )
        items.append(
            {
                "id": str(item.id),
                "type": item.kind,
                "order_id": str(item.order_id),
                "enrollment_ids": enrollment_ids,
                "amount": amount,
                "occurred_at": item.posted_at,
            }
        )
    next_cursor = (
        signing.dumps(
            [rows[19].posted_at.isoformat(), str(rows[19].id)],
            salt="billing-transactions",
        )
        if len(rows) > 20
        else None
    )
    return response({"items": items, "next_cursor": next_cursor})


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@throttle_classes([])
def toss_webhook(request):
    raw = request.body
    if len(raw) > 65_536:
        return Response(status=413)
    try:
        payload = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return Response(status=400)
    if not isinstance(payload, dict) or not isinstance(payload.get("data", {}), dict):
        return Response(status=400)
    bucket = content_hash({"ip": request.META.get("REMOTE_ADDR", ""), "minute": int(timezone.now().timestamp()) // 60})
    counter_key = f"billing-webhook:{bucket}"
    cache.add(counter_key, 0, timeout=120)
    if cache.incr(counter_key) > 60:
        return Response(status=429, headers={"Retry-After": "60"})
    event_type = str(payload.get("eventType", ""))[:64]
    data = payload.get("data") or {}
    if event_type not in {"PAYMENT_STATUS_CHANGED", "CANCEL_STATUS_CHANGED"}:
        return Response(status=200)
    provider_order_id = str(data.get("orderId", ""))[:64]
    payment_key = str(data.get("paymentKey", ""))[:200]
    attempt = PaymentAttempt.objects.filter(provider_order_id=provider_order_id, provider="toss").first()
    if (
        not attempt
        or (attempt.payment_key_hash and payment_key_hash(payment_key) != attempt.payment_key_hash)
    ):
        return Response(status=200)
    safe = {"event_type": event_type, "order_id": provider_order_id, "payment_key_hash": payment_key_hash(payment_key), "status": str(data.get("status", ""))[:32], "transaction_key": str(data.get("transactionKey", ""))[:200]}
    dedupe = content_hash({"mode": "test", **safe})
    with transaction.atomic():
        lock_order(attempt.order_id)
        inbox, created = BillingWebhookInbox.objects.get_or_create(
            dedupe_hash=dedupe,
            defaults={
                "provider": "toss",
                "event_type": event_type,
                "payment_key_hash": safe["payment_key_hash"],
                "order_id": provider_order_id,
                "provider_status": safe["status"],
                "transaction_key": safe["transaction_key"],
                "body_hash": content_hash(payload),
            },
        )
        if created:
            active = attempt.operations.filter(state__in=["queued", "running", "retry"]).first()
            operation = active or enqueue(attempt, BillingOperation.Kind.RECONCILE)
            inbox.operation = operation
            inbox.save(update_fields=["operation"])
    return Response(status=200)
