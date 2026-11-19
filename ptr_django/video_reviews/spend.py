"""Cost records for follow-up AI calls. Monitoring only: user limits are counts (quotas.py)."""

import math
from contextlib import contextmanager
from decimal import Decimal

from django.conf import settings
from django.db.models import Sum
from django.db.models.functions import Coalesce
from django.utils import timezone

from . import provider
from .errors import ReviewError
from .models import ReviewSpend

# Official per-1M-token prices (https://developers.openai.com/api/docs/models/gpt-6-luna),
# verified 2026-10-18. Unknown models are recorded without a price rather than guessed.
PRICES = {
    "gpt-6-luna": {
        "input": Decimal("0.10"),
        "cached": Decimal("0.01"),
        "write": Decimal("0.125"),
        "output": Decimal("0.50"),
    }
}
LONG_CONTEXT_TOKENS = 272000
# Upper bound for one high-detail 1280x720 image; reservations must not undershoot.
IMAGE_TOKENS = 1600
INSTRUCTION_TOKENS = 2000
# The provider rejected these before doing billable work.
NOT_BILLED = {"AI_CONFIGURATION_ERROR", "AI_RATE_LIMIT", "AI_QUOTA_EXCEEDED"}
MICRO = Decimal("0.000001")


def rates(model):
    for name, table in PRICES.items():
        if model == name or model.startswith(name + "-"):
            return table
    return None


def tokens_cost(model, *, ordinary, cached=0, written=0, output=0):
    table = rates(model)
    if table is None:
        return None
    long = ordinary + cached + written > LONG_CONTEXT_TOKENS
    input_factor, output_factor = (Decimal(2), Decimal("1.5")) if long else (1, 1)
    total = (
        table["input"] * ordinary * input_factor
        + table["cached"] * cached * input_factor
        + table["write"] * written * input_factor
        + table["output"] * output * output_factor
    ) / Decimal(1000000)
    return total.quantize(MICRO)


def estimate(model, *, text_chars, images, max_output):
    # One token per character over-counts JSON and Korean text; all input is priced as a cache write.
    written = math.ceil(text_chars * 1.1) + images * IMAGE_TOKENS + INSTRUCTION_TOKENS
    return tokens_cost(model, ordinary=0, written=written, output=max_output)


def usage_cost(model, usage):
    try:
        details = usage.get("input_tokens_details") or {}
        cached = int(details.get("cached_tokens") or 0)
        written = int(details.get("cache_write_tokens") or 0)
        ordinary = int(usage["input_tokens"]) - cached - written
        output = int(usage["output_tokens"])
    except (AttributeError, KeyError, TypeError, ValueError):
        return None
    if min(ordinary, cached, written, output) < 0:
        return None
    return tokens_cost(model, ordinary=ordinary, cached=cached, written=written, output=output)


def spent(rows):
    return rows.exclude(status=ReviewSpend.Status.RELEASED).aggregate(
        total=Coalesce(Sum(Coalesce("actual_usd", "reserved_usd")), Decimal(0))
    )["total"]


def reserve(review, feature, model, amount, scope=""):
    return ReviewSpend.objects.create(
        review_id=review.pk,
        owner_id=review.owner_id,
        guest_key=review.guest_key,
        feature=feature,
        scope=scope,
        model=model,
        reserved_usd=None if amount is None else Decimal(amount).quantize(MICRO),
    )


def settle(row, actual=None, request_id=""):
    actual = row.reserved_usd if actual is None else Decimal(actual).quantize(MICRO)
    ReviewSpend.objects.filter(pk=row.pk, status=ReviewSpend.Status.RESERVED).update(
        status=ReviewSpend.Status.SETTLED,
        actual_usd=actual,
        request_id=request_id[:128],
        settled_at=timezone.now(),
    )


def release(row):
    ReviewSpend.objects.filter(pk=row.pk, status=ReviewSpend.Status.RESERVED).update(
        status=ReviewSpend.Status.RELEASED, settled_at=timezone.now()
    )


@contextmanager
def charge(review, feature, model, amount, scope=""):
    """Unsettled calls are recorded at the estimate: a response may have been billed."""
    row = reserve(review, feature, model, amount, scope)
    try:
        yield row
    except ReviewError as exc:
        (release if exc.code in NOT_BILLED else settle)(row)
        raise
    except BaseException:
        settle(row)
        raise
    settle(row)


def structured(review, feature, prompt, payload, schema, *, frames=(), scope="", max_output=8000):
    model = settings.VIDEO_REVIEW_MODEL
    chars = len(prompt) + len(str(payload)) + len(str(schema))
    amount = estimate(model, text_chars=chars, images=len(frames), max_output=max_output)
    with charge(review, feature, model, amount, scope) as row:
        value, record = provider.structured(
            prompt,
            payload,
            schema,
            review=review if frames else None,
            frames=list(frames) or None,
            max_output_tokens=max_output,
        )
        actual = usage_cost(record.get("model") or model, record.get("usage", {}))
        settle(row, actual, record.get("request_id", ""))
    usd = actual if actual is not None else row.reserved_usd
    return value, {**record, "spend_id": str(row.pk), "usd": None if usd is None else str(usd)}
