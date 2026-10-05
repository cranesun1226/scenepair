from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import QueryDict
from django.utils import timezone

from creators.models import Channel
from matching.paid_discovery import candidate_page, metric_status

from .access import access_data, access_map, locked_wallet_for, require_writes
from .errors import BillingError
from .models import ChannelAccess, CreditAllocation, CreditEntry, PaymentOrder, UnlockQuote
from .services import available, entry, request_key


def filters_query(filters):
    if not isinstance(filters, dict):
        raise ValidationError("검색 조건을 확인해 주세요.")
    query = QueryDict(mutable=True)
    for key, value in filters.items():
        if (
            not isinstance(value, (str, list))
            or isinstance(value, list)
            and any(not isinstance(item, str) for item in value)
        ):
            raise ValidationError("검색 조건을 확인해 주세요.")
        query.setlist(key, value if isinstance(value, list) else [value])
    return query


def selection(user, filters, mode, ids=None):
    query = filters_query(filters)
    if mode not in {"selected", "single", "top10", "top100", "all"}:
        raise ValidationError("채널 선택 방식을 확인해 주세요.")
    wanted = None
    if mode in {"single", "selected"}:
        if not isinstance(ids, list) or not ids or len(ids) > 10000:
            raise ValidationError("선택한 채널을 확인해 주세요.")
        wanted = list(dict.fromkeys(request_key(value) for value in ids))
        if mode == "single" and len(wanted) != 1:
            raise ValidationError("개별 해제는 채널 하나만 선택해 주세요.")
    limit = 10 if mode == "top10" else 100 if mode == "top100" else None
    prices, _, target = candidate_page(user, query, limit=limit, channel_ids=wanted)
    rows = []
    for price in prices:
        state = metric_status(price, target)
        rows.append(
            {
                "channel_id": str(price.profile.channel_id),
                "price_id": price.pk,
                "ppl_type": price.ppl_type,
                "price": price.amount or 0,
                "title": price.profile.channel.metadata.get("title", "채널"),
                "eligible": state == "AVAILABLE" or mode == "single",
                "reason": state if state != "AVAILABLE" else None,
                "connected": price.profile.channel.status == "CONNECTED",
            }
        )
    if wanted and {row["channel_id"] for row in rows} != {str(value) for value in wanted}:
        # 개별 문의용 해제는 가격 미등록 채널도 허용한다.
        missing = set(wanted) - {request_key(row["channel_id"]) for row in rows}
        if mode != "single":
            raise BillingError(
                "SELECTION_CHANGED",
                "검색 조건에 맞지 않는 채널이 있습니다. 목록을 다시 확인해 주세요.",
            )
        from matching.views import creator_queryset

        for channel in creator_queryset(user).filter(
            pk__in=missing, collaboration__prices__isnull=True
        ):
            rows.append(
                {
                    "channel_id": str(channel.pk),
                    "price_id": None,
                    "ppl_type": None,
                    "price": 0,
                    "title": channel.metadata.get("title", "채널"),
                    "eligible": True,
                    "reason": "CPV_UNAVAILABLE",
                    "connected": channel.status == "CONNECTED",
                }
            )
        if len(rows) != len(wanted):
            raise ValidationError("채널을 확인해 주세요.")
    for row in rows:
        if not row.pop("connected"):
            row["eligible"], row["reason"] = False, "CHANNEL_DISCONNECTED"
    return rows


@transaction.atomic
def make_quote(business, user, data):
    require_writes()
    key = request_key(data.get("client_key"))
    wallet = locked_wallet_for(business)
    available(wallet)
    filters, mode = data.get("filters", {}), data.get("mode")
    old = UnlockQuote.objects.filter(wallet=wallet, client_key=key).first()
    if old:
        same_ids = True
        if mode in {"selected", "single"}:
            ids = data.get("channel_ids")
            same_ids = isinstance(ids, list) and {request_key(value) for value in ids} == {
                request_key(row["channel_id"]) for row in old.selection
            }
        if old.filters != {"query": filters, "mode": mode} or not same_ids:
            raise ValidationError("같은 요청 키의 선택을 변경할 수 없습니다.")
        return old
    from compliance.services import require_business_legal

    require_business_legal(business)
    rows = selection(user, filters, mode, data.get("channel_ids"))
    accesses = access_map(business, [request_key(row["channel_id"]) for row in rows])
    now = timezone.now()
    for row in rows:
        row["charged"] = (
            row["eligible"]
            and access_data(request_key(row["channel_id"]), accesses, now)["state"] != "ACTIVE"
        )
    return UnlockQuote.objects.create(
        wallet=wallet,
        client_key=key,
        selection=rows,
        filters={"query": filters, "mode": mode},
        expires_at=now + timedelta(minutes=5),
        required_credits=sum(row["charged"] for row in rows),
        advertising_total=sum(row["price"] for row in rows if row["eligible"]),
    )


@transaction.atomic
def confirm_quote(business, user, quote_id, data=None):
    require_writes()
    quote = UnlockQuote.objects.get(pk=quote_id, wallet__business=business)
    wallet = locked_wallet_for(business)
    quote = UnlockQuote.objects.select_for_update().get(pk=quote.pk)
    if quote.consumed_at:
        return quote.result
    from compliance.content import DOCUMENTS
    from compliance.models import SupplyPurchase
    from compliance.services import require_business_legal, validate_purchase

    require_business_legal(business)
    validate_purchase((data or {}).get("purchase"))
    available(wallet)
    now = timezone.now()
    if quote.expires_at <= now:
        raise BillingError("QUOTE_EXPIRED", "견적이 만료되었습니다. 선택을 다시 확인해 주세요.")
    ids = [row["channel_id"] for row in quote.selection]
    # 가격 변경과 연결 해제를 막기 위해 지갑 다음 채널을 고정 순서로 잠근다.
    list(Channel.objects.select_for_update().filter(pk__in=ids).order_by("pk"))
    current = (
        selection(
            user,
            quote.filters["query"],
            "single" if quote.filters["mode"] == "single" else "selected",
            ids,
        )
        if ids
        else []
    )

    def signature(rows):
        return {row["channel_id"]: (row["ppl_type"], row["price"], row["eligible"]) for row in rows}

    if signature(current) != signature(quote.selection):
        raise BillingError(
            "QUOTE_CHANGED", "데이터·가격 또는 선택 조건이 바뀌었습니다. 새 견적을 확인해 주세요."
        )
    now = timezone.now()
    if quote.expires_at <= now:
        raise BillingError("QUOTE_EXPIRED", "견적이 만료되었습니다. 선택을 다시 확인해 주세요.")
    active = set(
        ChannelAccess.objects.filter(
            wallet=wallet, channel_id__in=ids, expires_at__gt=now
        ).values_list("channel_id", flat=True)
    )
    debit_ids = [
        request_key(row["channel_id"])
        for row in quote.selection
        if row["eligible"] and request_key(row["channel_id"]) not in active
    ]
    count = len(debit_ids)
    if count > quote.required_credits:
        raise BillingError(
            "QUOTE_CHANGED", "해제 기간이 만료되어 비용이 바뀌었습니다. 새 견적을 확인해 주세요."
        )
    if wallet.balance < count:
        raise BillingError(
            "INSUFFICIENT_CREDITS", "잔액이 부족합니다. 충전한 뒤 선택을 다시 확인해 주세요."
        )
    if count:
        lots = list(
            PaymentOrder.objects.select_for_update()
            .filter(wallet=wallet, status=PaymentOrder.Status.PAID, remaining__gt=0)
            .order_by("paid_at", "id")
        )
        if sum(lot.remaining for lot in lots) != wallet.balance:
            raise BillingError("LEDGER_MISMATCH", "충전 내역과 잔액 확인이 필요합니다.", 503)
        debit = entry(wallet, CreditEntry.Kind.UNLOCK, -count, quote=quote)
        remaining = count
        expires = now + timedelta(hours=168)
        cursor = 0
        for lot in lots:
            take = min(remaining, lot.remaining)
            if not take:
                break
            lot.remaining -= take
            lot.save(update_fields=["remaining"])
            CreditAllocation.objects.create(entry=debit, order=lot, quantity=take)
            SupplyPurchase.objects.bulk_create(
                [
                    SupplyPurchase(
                        quote=quote,
                        order=lot,
                        entry=debit,
                        channel_id=channel_id,
                        starts_at=now,
                        expires_at=expires,
                        document_version=DOCUMENTS["purchase"]["version"],
                        content_hash=DOCUMENTS["purchase"]["hash"],
                        terms_version=DOCUMENTS["terms"]["version"],
                        terms_hash=DOCUMENTS["terms"]["hash"],
                    )
                    for channel_id in debit_ids[cursor : cursor + take]
                ]
            )
            cursor += take
            remaining -= take
        ChannelAccess.objects.bulk_create(
            [
                ChannelAccess(wallet=wallet, channel_id=channel_id, expires_at=expires)
                for channel_id in debit_ids
            ],
            update_conflicts=True,
            update_fields=["expires_at", "updated_at"],
            unique_fields=["wallet", "channel"],
            batch_size=1000,
        )
    result_accesses = access_map(
        business, [request_key(row["channel_id"]) for row in quote.selection]
    )
    result = {
        "charged_credits": count,
        "balance": wallet.balance,
        "channels": [
            {
                "channel_id": row["channel_id"],
                **access_data(request_key(row["channel_id"]), result_accesses, now),
            }
            for row in quote.selection
            if row["eligible"]
        ],
    }
    # 결과도 JSON으로 저장한다. 중복 확정은 같은 결과를 돌려준다.
    for channel in result["channels"]:
        channel["expires_at"] = channel["expires_at"].isoformat() if channel["expires_at"] else None
    quote.result, quote.consumed_at = result, now
    quote.save(update_fields=["result", "consumed_at"])
    return result
