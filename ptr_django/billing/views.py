import hashlib
import json

from django.conf import settings
from django.core.exceptions import ValidationError
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_GET, require_POST

from matching.api import surface_api
from matching.models import BusinessAccount
from matching.views import body, require_verified_business

from .access import wallet_for
from .models import PaymentOrder, Refund, WebhookNotice
from .services import confirm_order, create_order, process_refund, recover_order, reserve_refund
from .unlocks import confirm_quote, filters_query, make_quote


def order_data(order):
    return {
        "id": str(order.pk),
        "quantity": order.quantity,
        "amount": order.amount,
        "currency": "KRW",
        "status": order.status,
        "remaining": order.remaining,
        "reserved": order.reserved,
        "refunded_amount": order.refunded_amount,
        "created_at": order.created_at,
        "paid_at": order.paid_at,
        "receipt_url": order.receipt_url,
        "purchase_version": order.purchase_version,
    }


def refund_data(refund):
    return {
        "id": str(refund.pk),
        "order_id": str(refund.order_id),
        "quantity": refund.quantity,
        "amount": refund.amount,
        "status": refund.status,
        "created_at": refund.created_at,
        "completed_at": refund.completed_at,
    }


def billing_owner(user):
    # 광고주 승인은 신규 구매·해제의 조건이다. 승인 상태가 바뀌어도
    # 로그인한 소유자는 기존 충전금 조회·승인 복구·환불을 할 수 있다.
    return BusinessAccount.objects.get(user=user)


@surface_api("business")
@require_GET
def wallet_view(request):
    business = billing_owner(request.user)
    from compliance.services import business_verified, legal_state, readiness_issues

    ready = settings.TOSS_MODE != "live" or not readiness_issues()
    can_purchase = (
        settings.PAYMENTS_WRITE_ENABLED
        and ready
        and business_verified(business)
        and not legal_state(request.user)["required"]
    )
    wallet = wallet_for(business)
    from matching.discovery import parse_optional_int

    offset = parse_optional_int(request.GET.get("offset"), "내역 시작 위치") or 0
    if offset > 1000000000:
        raise ValidationError("내역 시작 위치를 확인해 주세요.")
    orders = list(wallet.orders.order_by("-created_at", "-pk")[offset : offset + 101])
    refunds = list(
        Refund.objects.filter(order__wallet=wallet).order_by("-created_at", "-pk")[
            offset : offset + 101
        ]
    )
    entries = list(wallet.entries.all()[offset : offset + 101])
    return JsonResponse(
        {
            "balance": wallet.balance,
            "reserved": wallet.reserved,
            "customer_key": str(wallet.pk),
            "review_required": wallet.review_required,
            "enabled": settings.ADVERTISER_MONETIZATION_ENABLED,
            "writes_enabled": can_purchase,
            "payment_mode": settings.TOSS_MODE,
            "client_key": settings.TOSS_CLIENT_KEY if can_purchase else None,
            "credit_price": 1000,
            "access_hours": 168,
            "next_offset": offset + 100
            if max(len(orders), len(refunds), len(entries)) > 100
            else None,
            "orders": [order_data(o) for o in orders[:100]],
            "refunds": [refund_data(r) for r in refunds[:100]],
            "entries": [
                {
                    "id": str(e.pk),
                    "kind": e.kind,
                    "delta": e.delta,
                    "reserved_delta": e.reserved_delta,
                    "balance_after": e.balance_after,
                    "created_at": e.created_at,
                }
                for e in entries[:100]
            ],
        }
    )


@surface_api("business")
@require_POST
def order_view(request):
    return JsonResponse(
        {"order": order_data(create_order(require_verified_business(request.user), body(request)))},
        status=201,
    )


@surface_api("business")
@require_POST
@sensitive_post_parameters()
def confirm_view(request, order_id):
    data = body(request)
    order = confirm_order(
        billing_owner(request.user), order_id, data.get("payment_key"), data.get("amount")
    )
    return JsonResponse({"order": order_data(order)})


@surface_api("business")
@require_GET
def order_status_view(request, order_id):
    order = PaymentOrder.objects.get(pk=order_id, wallet__business=billing_owner(request.user))
    # GET은 상태만 반환한다. 제공자 복구는 워커와 CSRF 보호 POST가 수행한다.
    return JsonResponse({"order": order_data(order)})


@surface_api("business")
@require_POST
def order_recover_view(request, order_id):
    order = PaymentOrder.objects.get(pk=order_id, wallet__business=billing_owner(request.user))
    return JsonResponse({"order": order_data(recover_order(order.pk))})


@surface_api("business")
@require_POST
def quote_view(request):
    from .limits import check_search_limit

    data = body(request)
    check_search_limit(request, filters_query(data.get("filters", {})))
    quote = make_quote(require_verified_business(request.user), request.user, data)
    return JsonResponse(
        {
            "quote": {
                "id": str(quote.pk),
                "expires_at": quote.expires_at,
                "required_credits": quote.required_credits,
                "unlock_amount": quote.required_credits * 1000,
                "advertising_total": quote.advertising_total,
                "excluded_count": sum(not r["eligible"] for r in quote.selection),
                "channels": [
                    {k: v for k, v in r.items() if k != "price_id"} for r in quote.selection
                ],
            }
        },
        status=201,
    )


@surface_api("business")
@require_POST
def unlock_view(request, quote_id):
    return JsonResponse(
        confirm_quote(
            require_verified_business(request.user), request.user, quote_id, body(request)
        )
    )


@surface_api("business")
@require_POST
def refund_view(request, order_id):
    refund = reserve_refund(billing_owner(request.user), order_id, body(request))
    return JsonResponse({"refund": refund_data(process_refund(refund.pk))})


@csrf_exempt
@require_POST
@sensitive_post_parameters()
def webhook(request):
    # 웹훅은 권한 증명이 아니다. 알려진 주문의 복구만 예약하고 서버 GET으로 검증한다.
    if len(request.body) > 16384:
        return JsonResponse({"error": "INVALID_REQUEST"}, status=400)
    try:
        payload = json.loads(request.body)
        data = payload.get("data", {})
        order = PaymentOrder.objects.get(pk=data.get("orderId"))
    except (ValueError, TypeError, AttributeError, PaymentOrder.DoesNotExist, ValidationError):
        return JsonResponse({"accepted": True})
    if payload.get("eventType") != "PAYMENT_STATUS_CHANGED":
        return JsonResponse({"accepted": True})
    event_key = hashlib.sha256(request.body).hexdigest()
    _, created = WebhookNotice.objects.get_or_create(event_key=event_key, defaults={"order": order})
    if created:
        PaymentOrder.objects.filter(pk=order.pk).update(next_check_at=timezone.now())
    return JsonResponse({"accepted": True})
