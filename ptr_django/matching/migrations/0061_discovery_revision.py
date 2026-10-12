"""Track meaningful writes without locking a collector-wide counter row."""

from django.db import migrations, models

TABLES = (
    "matching_companydirectoryentry",
    "matching_companyadvertisingevidence",
    "matching_advertisingcandidate",
    "advertiser_research_automaticevidence",
    "advertiser_research_automaticbrand",
    "advertiser_research_automaticevidencecategory",
    "advertiser_research_videosnapshot",
    "advertiser_research_evidencecontext",
    "advertiser_research_brandsuggestion",
    "advertiser_research_officialsourcecandidate",
    "matching_companylogoreview",
    "matching_companylogocandidate",
    "matching_operationlog",
    "matching_businessaccount",
    "auth_user",
)

SQL = """
CREATE SEQUENCE matching_discovery_revision_seq AS bigint;
WITH seed AS (SELECT replace(gen_random_uuid()::text, '-', '') AS value)
INSERT INTO matching_discoveryrevision (key, catalog, search)
SELECT 'generation', ('x' || substr(value, 1, 16))::bit(64)::bigint,
    ('x' || substr(value, 17, 16))::bit(64)::bigint FROM seed;

CREATE FUNCTION matching_discovery_candidate_used(candidate uuid) RETURNS boolean
LANGUAGE sql STABLE AS $$
    SELECT EXISTS (SELECT 1 FROM matching_companyadvertisingevidence
        WHERE source='YOUTUBE' AND candidate_id=candidate)
    OR EXISTS (SELECT 1 FROM advertiser_research_automaticevidence a
        JOIN matching_companyadvertisingevidence e ON e.id=a.evidence_id
        WHERE e.source='YOUTUBE' AND a.candidate_id=candidate);
$$;

CREATE FUNCTION matching_discovery_expiry_changed(prior timestamptz, actual timestamptz)
RETURNS boolean LANGUAGE sql STABLE AS $$
    SELECT prior IS DISTINCT FROM actual AND NOT (
        prior > statement_timestamp() + interval '30 seconds' AND actual >= prior
    );
$$;

CREATE FUNCTION matching_discovery_changed() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    catalog_changed boolean := true;
    search_changed boolean := true;
    entity_id text;
    token bigint;
    prior_candidate uuid;
    actual_candidate uuid;
BEGIN
    IF TG_OP='DELETE' THEN entity_id := OLD.id::text;
    ELSE entity_id := NEW.id::text;
    END IF;

    IF TG_TABLE_NAME IN ('matching_advertisingcandidate', 'advertiser_research_videosnapshot') THEN
        IF TG_OP <> 'INSERT' THEN
            IF TG_TABLE_NAME='matching_advertisingcandidate' THEN prior_candidate := OLD.id;
            ELSE prior_candidate := OLD.candidate_id; END IF;
        END IF;
        IF TG_OP <> 'DELETE' THEN
            IF TG_TABLE_NAME='matching_advertisingcandidate' THEN actual_candidate := NEW.id;
            ELSE actual_candidate := NEW.candidate_id; END IF;
        END IF;
        IF NOT (matching_discovery_candidate_used(prior_candidate)
            OR matching_discovery_candidate_used(actual_candidate)) THEN
            IF TG_OP='DELETE' THEN RETURN OLD; ELSE RETURN NEW; END IF;
        END IF;
    END IF;

    IF TG_TABLE_NAME='auth_user' THEN
        IF TG_OP <> 'UPDATE' THEN
            IF TG_OP='DELETE' THEN RETURN OLD; ELSE RETURN NEW; END IF;
        END IF;
        catalog_changed := OLD.is_active IS DISTINCT FROM NEW.is_active
            AND EXISTS (SELECT 1 FROM matching_businessaccount b
                JOIN matching_companydirectoryentry e ON e.linked_business_id=b.id
                WHERE b.user_id=NEW.id);
        search_changed := catalog_changed;
    ELSIF TG_OP='UPDATE' THEN
        CASE TG_TABLE_NAME
        WHEN 'matching_companyadvertisingevidence' THEN
            catalog_changed := ROW(OLD.id, OLD.entry_id, OLD.source, OLD.url,
                OLD.video_id, OLD.candidate_id, OLD.published_on)
                IS DISTINCT FROM ROW(NEW.id, NEW.entry_id, NEW.source, NEW.url,
                NEW.video_id, NEW.candidate_id, NEW.published_on);
            search_changed := catalog_changed OR ROW(OLD.title, OLD.channel_name)
                IS DISTINCT FROM ROW(NEW.title, NEW.channel_name);
        WHEN 'advertiser_research_automaticevidence' THEN
            catalog_changed := ROW(OLD.id, OLD.evidence_id, OLD.candidate_id,
                OLD.brand_id, OLD.active, OLD.policy_version, OLD.source_field,
                OLD.product, OLD.excerpt, OLD.keywords, OLD.promoted_names, OLD.category_version)
                IS DISTINCT FROM ROW(NEW.id, NEW.evidence_id, NEW.candidate_id,
                NEW.brand_id, NEW.active, NEW.policy_version, NEW.source_field,
                NEW.product, NEW.excerpt, NEW.keywords, NEW.promoted_names, NEW.category_version)
                OR matching_discovery_expiry_changed(OLD.expires_at, NEW.expires_at);
            search_changed := catalog_changed;
        WHEN 'advertiser_research_automaticbrand' THEN
            catalog_changed := ROW(OLD.id, OLD.company_id, OLD.identity_key, OLD.brand)
                IS DISTINCT FROM ROW(NEW.id, NEW.company_id, NEW.identity_key, NEW.brand)
                OR matching_discovery_expiry_changed(OLD.expires_at, NEW.expires_at);
            search_changed := catalog_changed;
        WHEN 'matching_advertisingcandidate' THEN
            catalog_changed := OLD.id IS DISTINCT FROM NEW.id
                OR (OLD.status='IGNORED') IS DISTINCT FROM (NEW.status='IGNORED')
                OR (OLD.collected_at IS DISTINCT FROM NEW.collected_at AND NOT COALESCE(
                    OLD.collected_at + interval '30 days' > statement_timestamp() + interval '30 seconds'
                    AND NEW.collected_at >= OLD.collected_at, false));
            search_changed := catalog_changed;
        WHEN 'advertiser_research_videosnapshot' THEN
            catalog_changed := ROW(OLD.id, OLD.candidate_id, OLD.channel_id,
                OLD.available, OLD.paid_promotion) IS DISTINCT FROM
                ROW(NEW.id, NEW.candidate_id, NEW.channel_id, NEW.available, NEW.paid_promotion)
                OR matching_discovery_expiry_changed(OLD.expires_at, NEW.expires_at)
                OR (OLD.fetched_at IS DISTINCT FROM NEW.fetched_at AND NOT (
                    OLD.fetched_at + interval '30 days' > statement_timestamp() + interval '30 seconds'
                    AND NEW.fetched_at >= OLD.fetched_at
                    AND NEW.fetched_at <= statement_timestamp() + interval '4 minutes 30 seconds'));
            search_changed := catalog_changed;
        ELSE
            catalog_changed := OLD IS DISTINCT FROM NEW;
            IF TG_TABLE_NAME='matching_operationlog' THEN
                catalog_changed := catalog_changed AND
                    (OLD.directory_entry_id IS NOT NULL OR NEW.directory_entry_id IS NOT NULL);
            END IF;
            search_changed := catalog_changed;
        END CASE;
    ELSIF TG_TABLE_NAME='matching_operationlog' THEN
        IF TG_OP='INSERT' THEN catalog_changed := NEW.directory_entry_id IS NOT NULL;
        ELSE catalog_changed := OLD.directory_entry_id IS NOT NULL; END IF;
        search_changed := catalog_changed;
    END IF;

    IF catalog_changed OR search_changed THEN
        token := nextval('matching_discovery_revision_seq');
        INSERT INTO matching_discoveryrevision (key, catalog, search)
        VALUES (encode(sha256(convert_to(TG_TABLE_NAME || ':' || entity_id, 'UTF8')), 'hex'),
            CASE WHEN catalog_changed THEN token ELSE 0 END,
            CASE WHEN search_changed THEN token ELSE 0 END)
        ON CONFLICT (key) DO UPDATE SET
            catalog=GREATEST(matching_discoveryrevision.catalog, EXCLUDED.catalog),
            search=GREATEST(matching_discoveryrevision.search, EXCLUDED.search);
    END IF;
    IF TG_OP='DELETE' THEN RETURN OLD; ELSE RETURN NEW; END IF;
END;
$$;
""" + "\n".join(
    f"CREATE TRIGGER discovery_revision_changed AFTER INSERT OR UPDATE OR DELETE ON {table} "
    "FOR EACH ROW EXECUTE FUNCTION matching_discovery_changed();"
    for table in TABLES
)

REVERSE = (
    "\n".join(f"DROP TRIGGER discovery_revision_changed ON {table};" for table in TABLES)
    + """
DROP FUNCTION matching_discovery_changed();
DROP FUNCTION matching_discovery_expiry_changed(timestamptz, timestamptz);
DROP FUNCTION matching_discovery_candidate_used(uuid);
DROP SEQUENCE matching_discovery_revision_seq;
"""
)


class Migration(migrations.Migration):
    dependencies = [
        ("matching", "0059_ppl_identity_current"),
        ("advertiser_research", "0011_ppl_category_projection"),
    ]
    operations = [
        migrations.CreateModel(
            name="DiscoveryRevision",
            fields=[
                (
                    "key",
                    models.CharField(
                        editable=False, max_length=64, primary_key=True, serialize=False
                    ),
                ),
                ("catalog", models.BigIntegerField(default=0, editable=False)),
                ("search", models.BigIntegerField(default=0, editable=False)),
            ],
            options={
                "default_permissions": (),
                "indexes": [
                    models.Index(
                        fields=["catalog"],
                        condition=models.Q(catalog__gt=0) & ~models.Q(key="generation"),
                        name="discovery_catalog_revision",
                    ),
                    models.Index(
                        fields=["search"],
                        condition=models.Q(search__gt=0) & ~models.Q(key="generation"),
                        name="discovery_search_revision",
                    ),
                ],
            },
        ),
        migrations.RunSQL(SQL, REVERSE),
    ]
