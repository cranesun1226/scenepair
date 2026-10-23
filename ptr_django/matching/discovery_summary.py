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
    from .discovery_projection import summary_projection
    from .home import feed_evidence
    from .home_cache import compact_discovery_revisions
    from .home_market import category_counts
    from .ppl import canonical_evidence

    with connection.cursor() as cursor:
        if force:
            cursor.execute("SELECT pg_advisory_lock(70414001)")
        else:
            cursor.execute("SELECT pg_try_advisory_lock(70414001)")
            if not cursor.fetchone()[0]:
                return 0
    try:
        compact_discovery_revisions()
        scopes = defaultdict(list)
        for entry_id, user_id in CompanyDirectoryEntry.objects.filter(
            linked_business__isnull=False
        ).values_list("pk", "linked_business__user_id"):
            scopes[user_id].append(entry_id)
        due = {}
        for excluded in [[], *scopes.values()]:
            key = summary_key(excluded)
            previous = DiscoverySummary.objects.filter(key=key).first()
            now = timezone.now()
            # A hard 30-second refresh also covers time-only eligibility changes.
            if not force and previous and previous.computed_at > now - timedelta(seconds=30):
                continue
            due[key] = excluded
        if not due:
            return 0
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            projected = summary_projection(due)
            eligible = public_advertiser_ids()
            for key, excluded in due.items():
                # Keep the existing small fallback for old-slot/unclassified
                # relations, including video/channel overlap across categories.
                entries = CompanyDirectoryEntry.objects.filter(pk__in=eligible).exclude(
                    pk__in=excluded
                )
                evidence = canonical_evidence(feed_evidence(entries)).filter(
                    _video_id__isnull=False
                )
                payload = {
                    "market": projected[key]["market"],
                    "directory_advertisers": projected[key]["directory_advertisers"],
                    "categories": category_counts(
                        evidence, ready_counts=projected[key]["categories"]
                    ),
                    "category_version": CLASSIFICATION_VERSION,
                }
                DiscoverySummary.objects.update_or_create(
                    key=key, defaults={"payload": payload, "computed_at": now}
                )
        return len(due)
    finally:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock(70414001)")


@surface_api("creator", public_beta=True)
@require_GET
def summary_view(request):
    user = discovery_user(request)
    # Missing/expired snapshots are explicit; do not substitute a misleading 0.
    return JsonResponse({"summary": read_summary(user)})
