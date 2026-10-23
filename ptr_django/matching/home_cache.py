"""Share derived discovery data, never card content or viewer access decisions.

DB triggers record meaningful ORM, bulk and previous-slot writes in per-source
tokens without a collector-wide counter lock. Renewing current metadata or
confirmation timestamps keeps membership cached; ordering/content stay live.
Requests read only the small token ledger, checking source time boundaries on
misses. No raw payload is stored in the ledger or cached.
"""

import hashlib
import json
import time
import uuid
from datetime import timedelta

from django.core.cache import cache
from django.db import connection, transaction
from django.utils import timezone

from automation.ppl_categories import CLASSIFICATION_VERSION

from .discovery_lease import DiscoveryLease
from .models import CompanyDirectoryEntry

# These are derived IDs/counts only. Source changes invalidate immediately, and
# catalog_deadline bounds reuse at the exact clock transition or midnight.
CACHE_SECONDS = 3600
# A valid cold computation can exceed ten seconds on a throttled 2-vCPU host.
# Keep ownership long enough to publish it; waiters still have a bounded fallback.
LEASE_SECONDS = 60
COALESCE_SECONDS = 30.0
POLL_SECONDS = 0.05
# Clock boundaries used by public eligibility, metadata and channel counts.
# Ordinary changes are recorded by migration 0061; only misses scan these dates.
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

# The two candidate links are intentionally independent. Previous-slot/manual
# writes may leave the displayed evidence and its automatic source on different
# candidates; either one's policy/metadata changes can affect discovery.
DEPENDENCIES = """
WITH discovery_candidates AS MATERIALIZED (
    SELECT candidate_id AS id FROM matching_companyadvertisingevidence
    WHERE source = 'YOUTUBE' AND candidate_id IS NOT NULL
    UNION
    SELECT a.candidate_id AS id FROM advertiser_research_automaticevidence a
    JOIN matching_companyadvertisingevidence e ON e.id = a.evidence_id
    WHERE e.source = 'YOUTUBE'
)
"""


def catalog_revision(kind="", parameters=None):
    parameters = parameters or {}
    topic = parameters.get("topic", "")
    search = kind == "videos" and (
        bool(parameters.get("q")) or bool(topic and not topic.startswith("category:"))
    )
    column = "search" if search else "catalog"
    # Hash every visible writing transaction, including earlier transactions
    # committing late. Each owns its row; writes do not lock a shared counter.
    # Compaction rotates a generation atomically and never discards source tokens
    # used by the previous app slot. Title-only writes still affect search only.
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT (SELECT ROW(catalog, search)::text FROM matching_discoveryrevision "
            "WHERE key='transaction-generation'), "
            f"(SELECT md5(COALESCE(string_agg(id || ':' || {column}::text, "
            f"',' ORDER BY id), 'empty')) FROM matching_discoverytransactionrevision "
            f"WHERE {column} > 0)"
        )
        generation, tokens = cursor.fetchone()
        # Transaction IDs include the epoch and survive isolated test flushes.
        signature = f"transaction-v1:{generation}:{tokens}"
    now = timezone.now()
    tomorrow = timezone.localdate(now) + timedelta(days=1)
    midnight = timezone.make_aware(
        timezone.datetime.combine(tomorrow, timezone.datetime.min.time())
    )
    return signature, min(now + timedelta(seconds=CACHE_SECONDS), midnight).timestamp()


def compact_discovery_revisions(*, limit=1000):
    """Retire committed transaction markers, keeping all source/call history.

    A concurrent uncommitted writer is invisible and keeps its private row; a
    late commit therefore still changes the hash after compaction. The fresh
    generation prevents reuse of any pre-compaction key, including within a
    transaction that subsequently rolls back. Only the summary worker calls this.
    """
    from .models import DiscoveryTransactionRevision

    if DiscoveryTransactionRevision.objects.count() < limit:
        return 0
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_try_advisory_xact_lock(70414002)")
            if not cursor.fetchone()[0]:
                return 0
            cursor.execute(
                "DELETE FROM matching_discoverytransactionrevision "
                "WHERE id <> pg_current_xact_id()::text"
            )
            removed = cursor.rowcount
            if removed:
                cursor.execute(
                    "INSERT INTO matching_discoveryrevision (key, catalog, search) "
                    "VALUES ('transaction-generation', nextval('matching_discovery_revision_seq'), "
                    "nextval('matching_discovery_revision_seq')) "
                    "ON CONFLICT (key) DO UPDATE SET catalog=EXCLUDED.catalog, search=EXCLUDED.search"
                )
    return removed


def catalog_deadline():
    """Scan the next clock-only transition; callers may reuse its absolute time."""
    now = timezone.now()
    queries = []
    for table, boundaries, where in SOURCES:
        if not boundaries:
            continue
        source = table
        if table == "matching_advertisingcandidate":
            source += " JOIN discovery_candidates USING (id)"
        elif table == "advertiser_research_videosnapshot":
            source += " WHERE candidate_id IN (SELECT id FROM discovery_candidates)"
        future = [f"CASE WHEN {value} > %(now)s THEN {value} END" for value in boundaries]
        queries.append(f"SELECT MIN(LEAST({', '.join(future)})) FROM {source} {where}")
    with connection.cursor() as cursor:
        cursor.execute(DEPENDENCIES + " UNION ALL ".join(queries), {"now": now})
        deadlines = [row[0].timestamp() for row in cursor.fetchall() if row[0]]
    return min([now.timestamp() + CACHE_SECONDS, *deadlines])


def cached_catalog_deadline(revision, deadline):
    """Share only a timestamp across viewers/filters, never extend its lifetime.

    Meaningful expiry changes update the revision. Harmless renewals excluded
    by the DB triggers only extend eligibility: the original exact boundary is
    still conservative. An elapsed boundary or clock rewind must be scanned again.
    """
    key = "matching:discovery-deadline:v1:" + hashlib.sha256(revision.encode()).hexdigest()

    def compute():
        return min(deadline, catalog_deadline())

    def fill():
        until = compute()
        return until, until

    return min(deadline, _cached_value(key, compute, fill))


def shared_discovery(user, kind, parameters, compute):
    """Cache only counts, entry IDs and selected video IDs, scoped by exclusions.

    On cache failure the ordinary DB path remains available. Concurrent misses
    wait for the owner or acquire its released/expired lease. Bounded waiting
    preserves availability; an uncached fallback cannot overwrite the owner.
    """
    revision, deadline = catalog_revision(kind, parameters)
    excluded = (
        list(
            CompanyDirectoryEntry.objects.filter(linked_business__user=user)
            .order_by("pk")
            .values_list("pk", flat=True)
        )
        if user is not None
        else []
    )
    identity = json.dumps(
        [revision, CLASSIFICATION_VERSION, excluded, kind, parameters], default=str
    )
    key = "matching:discovery:v3:" + hashlib.sha256(identity.encode()).hexdigest()

    def fill():
        until = min(deadline, cached_catalog_deadline(revision, deadline))
        return compute(), until

    return _cached_value(key, compute, fill)


def _cached_value(key, compute, fill):
    """Coalesce fills returning (value, absolute expiry); bypass cache on failure."""
    lease = None

    def read():
        hit = cache.get(key)
        now = timezone.now().timestamp()
        if hit is not None and hit["at"] <= now < hit["until"]:
            return hit["data"]
        return None

    try:
        stop = time.monotonic() + COALESCE_SECONDS
        while True:
            hit = read()
            if hit is not None:
                return hit
            if lease is None:
                # Older slots released locks non-atomically; use a separate key.
                lease = DiscoveryLease(cache, key + ":loading:v2", str(uuid.uuid4()))
            acquired = lease.acquire(LEASE_SECONDS)
            # IGNORE_EXCEPTIONS returns None on outage, False for a busy lease.
            if acquired is None or acquired:
                break
            remaining = stop - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(POLL_SECONDS, remaining))
    except Exception:
        return compute()
    if not acquired:
        return compute()
    try:
        # The previous owner may have published between our read and acquisition.
        try:
            hit = read()
        except Exception:
            hit = None
        if hit is not None:
            return hit
        data, deadline = fill()
        remaining = deadline - timezone.now().timestamp()
        if remaining > 0:
            try:
                lease.publish(
                    key,
                    {"data": data, "at": timezone.now().timestamp(), "until": deadline},
                    timeout=remaining,
                )
            except Exception:
                pass
        return data
    finally:
        try:
            lease.release()
        except Exception:
            pass
