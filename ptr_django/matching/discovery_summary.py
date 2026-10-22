"""Precomputed count service: requests read one row, workers own all aggregation.

Numbers are an as-of snapshot (normally refreshed every 30 seconds), never an
authorization decision. Lists/details still apply current publication policy.
Redis is not required, so eviction/outage cannot put aggregation on the request
path. Exclusion sets have separate keys, preserving the creator's own-business
exclusion without sharing private user identifiers with the browser.
"""

import hashlib
import json
from collections import defaultdict
from datetime import timedelta

from django.db import connection, transaction
from django.db.models import Count
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_GET

from automation.ppl_categories import CLASSIFICATION_VERSION

from .api import discovery_user, surface_api
from .models import CompanyDirectoryEntry, DiscoverySummary

MAX_AGE = timedelta(minutes=5)


def summary_key(excluded):
    return hashlib.sha256(json.dumps(sorted(map(str, excluded))).encode()).hexdigest()


def read_summary(user):
    excluded = (
        CompanyDirectoryEntry.objects.filter(linked_business__user=user).values_list(
            "pk", flat=True
        )
        if user is not None
        else []
    )
    now = timezone.now()
    row = DiscoverySummary.objects.filter(
        key=summary_key(excluded), computed_at__gt=now - MAX_AGE, computed_at__lte=now
    ).first()
    return {**row.payload, "computed_at": row.computed_at.isoformat()} if row else None


def refresh_summaries(*, force=False):
    """Serialize workers across slots; publish each scope atomically and consistently."""
    from .advertisers import public_advertiser_ids
    from .home import feed_evidence
    from .home_market import category_counts, current_channel_q
    from .ppl import canonical_evidence

    with connection.cursor() as cursor:
        if force:
            cursor.execute("SELECT pg_advisory_lock(70414001)")
        else:
            cursor.execute("SELECT pg_try_advisory_lock(70414001)")
            if not cursor.fetchone()[0]:
                return 0
    try:
        scopes = defaultdict(list)
        for entry_id, user_id in CompanyDirectoryEntry.objects.filter(
            linked_business__isnull=False
        ).values_list("pk", "linked_business__user_id"):
            scopes[user_id].append(entry_id)
        refreshed = 0
        for excluded in [[], *scopes.values()]:
            key = summary_key(excluded)
            previous = DiscoverySummary.objects.filter(key=key).first()
            now = timezone.now()
            # A hard 30-second refresh also covers time-only eligibility changes.
            if not force and previous and previous.computed_at > now - timedelta(seconds=30):
                continue
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
                eligible = public_advertiser_ids()
                entries = CompanyDirectoryEntry.objects.filter(pk__in=eligible).exclude(
                    pk__in=excluded
                )
                evidence = canonical_evidence(feed_evidence(entries)).filter(
                    _video_id__isnull=False
                )
                totals = evidence.aggregate(
                    videos=Count("_video_id", distinct=True),
                    advertisers=Count("entry_id", distinct=True),
                    channels=Count(
                        "candidate__research_snapshot__channel_id",
                        filter=current_channel_q(),
                        distinct=True,
                    ),
                )
                payload = {
                    "market": totals,
                    "directory_advertisers": entries.count(),
                    "categories": category_counts(evidence),
                    "category_version": CLASSIFICATION_VERSION,
                }
                DiscoverySummary.objects.update_or_create(
                    key=key, defaults={"payload": payload, "computed_at": now}
                )
            refreshed += 1
        return refreshed
    finally:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock(70414001)")


@surface_api("creator", public_beta=True)
@require_GET
def summary_view(request):
    user = discovery_user(request)
    # Missing/expired snapshots are explicit; do not substitute a misleading 0.
    return JsonResponse({"summary": read_summary(user)})
