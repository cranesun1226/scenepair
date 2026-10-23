"""Bound revision reads while retaining the previous slot's per-source protocol."""

from django.db import migrations, models

SQL = """
INSERT INTO matching_discoveryrevision (key, catalog, search)
VALUES ('transaction-generation', nextval('matching_discovery_revision_seq'),
    nextval('matching_discovery_revision_seq'));

CREATE FUNCTION matching_discovery_transaction_changed() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    catalog_token bigint := 0;
    search_token bigint := 0;
BEGIN
    IF NEW.key IN ('generation', 'transaction-generation') THEN RETURN NEW; END IF;
    IF TG_OP='INSERT' THEN
        catalog_token := NEW.catalog;
        search_token := NEW.search;
    ELSE
        IF OLD.catalog IS DISTINCT FROM NEW.catalog THEN catalog_token := NEW.catalog; END IF;
        IF OLD.search IS DISTINCT FROM NEW.search THEN search_token := NEW.search; END IF;
    END IF;
    IF catalog_token > 0 OR search_token > 0 THEN
        INSERT INTO matching_discoverytransactionrevision (id, catalog, search)
        VALUES (pg_current_xact_id()::text, catalog_token, search_token)
        ON CONFLICT (id) DO UPDATE SET
            catalog=CASE WHEN EXCLUDED.catalog > 0 THEN EXCLUDED.catalog
                ELSE matching_discoverytransactionrevision.catalog END,
            search=CASE WHEN EXCLUDED.search > 0 THEN EXCLUDED.search
                ELSE matching_discoverytransactionrevision.search END;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER discovery_transaction_changed AFTER INSERT OR UPDATE
ON matching_discoveryrevision FOR EACH ROW
EXECUTE FUNCTION matching_discovery_transaction_changed();
"""

REVERSE = """
DROP TRIGGER discovery_transaction_changed ON matching_discoveryrevision;
DROP FUNCTION matching_discovery_transaction_changed();
DELETE FROM matching_discoveryrevision WHERE key='transaction-generation';
"""


class Migration(migrations.Migration):
    dependencies = [("matching", "0066_link_existing_chat_sessions")]
    operations = [
        migrations.CreateModel(
            name="DiscoveryTransactionRevision",
            fields=[
                (
                    "id",
                    models.CharField(
                        max_length=20, primary_key=True, editable=False, serialize=False
                    ),
                ),
                ("catalog", models.BigIntegerField(default=0, editable=False)),
                ("search", models.BigIntegerField(default=0, editable=False)),
            ],
            options={"default_permissions": ()},
        ),
        migrations.RunSQL(SQL, REVERSE),
    ]
