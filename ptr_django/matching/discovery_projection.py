"""Aggregate numeric snapshots from one materialized public relation set.

Eligibility still comes from the live policy query. Only IDs, category IDs and
channel IDs enter the projection; cards and access decisions are never cached.
"""

from django.db import connection
from django.db.models import BooleanField, Case, CharField, F, Value, When
from django.db.models.expressions import RawSQL

from automation.ppl_categories import CLASSIFICATION_VERSION


def summary_projection(scopes):
    from .advertisers import public_advertiser_ids
    from .home import feed_evidence
    from .home_market import current_channel_q
    from .models import CompanyDirectoryEntry
    from .ppl import canonical_evidence

    eligible = public_advertiser_ids()
    entries = CompanyDirectoryEntry.objects.filter(
        pk__in=RawSQL("SELECT entry_id FROM eligible", ())
    )
    relations = (
        canonical_evidence(feed_evidence(entries))
        .filter(_video_id__isnull=False)
        .order_by()
        .values(
            entry_key=F("entry_id"),
            video_key=F("_video_id"),
            channel_key=Case(
                When(current_channel_q(), then=F("candidate__research_snapshot__channel_id")),
                default=None,
                output_field=CharField(),
            ),
            category_channel=F("candidate__research_snapshot__channel_id"),
            automatic_key=F("automatic_context__pk"),
            classified=Case(
                When(
                    metadata_current=True,
                    automatic_context__category_version=CLASSIFICATION_VERSION,
                    then=Value(True),
                ),
                default=Value(False),
                output_field=BooleanField(),
            ),
        )
    )
    eligible_sql, eligible_params = eligible.query.get_compiler(using=eligible.db).as_sql()
    relation_sql, relation_params = relations.query.get_compiler(using=relations.db).as_sql()
    scope_sql = ", ".join("(%s, %s::uuid[])" for _ in scopes)
    scope_params = tuple(value for key, excluded in scopes.items() for value in (key, excluded))
    # All scopes share the expensive public-policy joins. Counts remain distinct
    # across advertisers, including when an excluded business shares a video.
    sql = f"""
        WITH eligible(entry_id) AS MATERIALIZED ({eligible_sql}),
        evidence AS MATERIALIZED ({relation_sql}),
        scopes(scope, excluded) AS (VALUES {scope_sql}),
        relations AS MATERIALIZED (
            SELECT scopes.scope, evidence.* FROM scopes CROSS JOIN evidence
            WHERE NOT (evidence.entry_key = ANY(scopes.excluded))
        )
        SELECT scopes.scope, 'market', NULL,
            count(DISTINCT video_key), count(DISTINCT channel_key),
            count(DISTINCT entry_key)
        FROM scopes LEFT JOIN relations USING (scope) GROUP BY scopes.scope
        UNION ALL
        SELECT scopes.scope, 'directory', NULL, count(eligible.entry_id), 0, 0
        FROM scopes LEFT JOIN eligible ON NOT (eligible.entry_id = ANY(scopes.excluded))
        GROUP BY scopes.scope
        UNION ALL
        SELECT relations.scope, 'category', category.category,
            count(DISTINCT video_key),
            count(DISTINCT NULLIF(category_channel, '')), 0
        FROM relations JOIN advertiser_research_automaticevidencecategory category
            ON category.evidence_id = relations.automatic_key
        WHERE classified GROUP BY relations.scope, category.category
    """
    result = {key: {"categories": {}} for key in scopes}
    with connection.cursor() as cursor:
        cursor.execute(sql, (*eligible_params, *relation_params, *scope_params))
        for key, section, category, videos, channels, advertisers in cursor.fetchall():
            if section == "market":
                result[key]["market"] = {
                    "videos": videos,
                    "channels": channels,
                    "advertisers": advertisers,
                }
            elif section == "directory":
                result[key]["directory_advertisers"] = videos
            else:
                result[key]["categories"][category] = {"videos": videos, "channels": channels}
    return result
