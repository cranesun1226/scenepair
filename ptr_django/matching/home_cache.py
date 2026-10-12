"""Share derived discovery data, never card content or viewer access decisions.

PostgreSQL row versions cover ORM, bulk and previous-slot writes without write
triggers or a collector-wide lock. The revision scan reads IDs/xmin only, not
evidence payloads or the expensive public-policy joins. xmin plus ctid also
distinguish multiple edits inside one transaction. Wall-clock policy
transitions bound each cached result as well as ordinary writes.
"""

import hashlib
import json
import time
import uuid
from datetime import timedelta

from django.core.cache import cache
from django.db import connection
from django.utils import timezone

from automation.ppl_categories import CLASSIFICATION_VERSION

from .models import CompanyDirectoryEntry

CACHE_SECONDS = 30
COALESCE_SECONDS = 1.0

# These are the input tables read by visible_advertisers, visible_ppl_q,
# title_visible_q, canonical identity, classification and ranking. User login
# timestamps are deliberately excluded: only linked advertisers' active state
# can change the public catalog. IDs and row versions never leave the server.
SOURCES = (
    ("matching_companydirectoryentry", (), ""),
    ("matching_companyadvertisingevidence", (), ""),
    ("matching_advertisingcandidate", ("collected_at + interval '30 days'",), ""),
    ("advertiser_research_automaticevidence", ("expires_at",), ""),
    ("advertiser_research_automaticbrand", ("expires_at",), ""),
    ("advertiser_research_automaticevidencecategory", (), ""),
    (
        "advertiser_research_videosnapshot",
        ("expires_at", "fetched_at + interval '30 days'", "fetched_at - interval '5 minutes'"),
        "",
    ),
    ("advertiser_research_evidencecontext", ("api_metadata_expires_at",), ""),
    ("advertiser_research_brandsuggestion", (), ""),
    ("advertiser_research_officialsourcecandidate", (), ""),
    ("matching_companylogoreview", (), ""),
    ("matching_companylogocandidate", (), ""),
    ("matching_operationlog", (), "WHERE directory_entry_id IS NOT NULL"),
    ("matching_businessaccount", (), ""),
)


def catalog_revision():
    now = timezone.now()
    queries = []
    for table, boundaries, where in SOURCES:
        future = [f"CASE WHEN {value} > %(now)s THEN {value} END" for value in boundaries]
        deadline = f"MIN(LEAST({', '.join(future)}))" if future else "NULL::timestamptz"
        queries.append(
            f"SELECT '{table}', md5(COALESCE(string_agg(id::text || ':' || xmin::text || ':' || ctid::text, "
            f"',' ORDER BY id), 'empty')), {deadline} FROM {table} {where}"
        )
    queries.append(
        "SELECT 'linked_users', md5(COALESCE(string_agg(u.id::text || ':' || u.is_active::text, "
        "',' ORDER BY u.id), 'empty')), NULL::timestamptz FROM auth_user u "
        "WHERE EXISTS (SELECT 1 FROM matching_businessaccount b "
        "JOIN matching_companydirectoryentry e ON e.linked_business_id=b.id WHERE b.user_id=u.id)"
    )
    with connection.cursor() as cursor:
        cursor.execute(" UNION ALL ".join(queries), {"now": now})
        rows = sorted(cursor.fetchall())
    signature = hashlib.sha256(json.dumps([(row[0], row[1]) for row in rows]).encode()).hexdigest()
    # A published-date order/legacy daily count can change at local midnight.
    tomorrow = timezone.localdate(now) + timedelta(days=1)
    midnight = timezone.make_aware(
        timezone.datetime.combine(tomorrow, timezone.datetime.min.time())
    )
    deadline = min(
        [now + timedelta(seconds=CACHE_SECONDS), midnight, *[r[2] for r in rows if r[2]]]
    )
    return signature, deadline.timestamp()


def shared_discovery(user, kind, parameters, compute):
    """Cache only counts, entry IDs and selected video IDs, scoped by exclusions.

    On cache failure the ordinary DB path remains available. Concurrent misses
    wait briefly for the first computation, then fall back rather than depending
    on Redis availability or an abandoned lock.
    """
    revision, deadline = catalog_revision()
    excluded = list(
        CompanyDirectoryEntry.objects.filter(linked_business__user=user)
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    identity = json.dumps(
        [revision, CLASSIFICATION_VERSION, excluded, kind, parameters], default=str
    )
    key = "matching:discovery:v1:" + hashlib.sha256(identity.encode()).hexdigest()
    lock_key = key + ":loading"
    owner = str(uuid.uuid4())

    def read():
        hit = cache.get(key)
        now = timezone.now().timestamp()
        if hit is not None and hit["at"] <= now < hit["until"]:
            return hit["data"]
        return None

    acquired = False
    try:
        hit = read()
        if hit is not None:
            return hit
        acquired = cache.add(lock_key, owner, timeout=5)
        # django-redis IGNORE_EXCEPTIONS returns None on an outage, while an
        # occupied lock returns False. Do not repeat failed Redis operations.
        if acquired is not None and not acquired:
            stop = time.monotonic() + COALESCE_SECONDS
            while time.monotonic() < stop:
                time.sleep(0.025)
                hit = read()
                if hit is not None:
                    return hit
                if cache.get(lock_key) is None:
                    break
    except Exception:
        return compute()
    if acquired is None:
        return compute()
    try:
        data = compute()
        remaining = deadline - timezone.now().timestamp()
        if remaining > 0:
            try:
                cache.set(
                    key,
                    {"data": data, "at": timezone.now().timestamp(), "until": deadline},
                    timeout=max(1, int(remaining)),
                )
            except Exception:
                pass
        return data
    finally:
        if acquired:
            try:
                if cache.get(lock_key) == owner:
                    cache.delete(lock_key)
            except Exception:
                pass
