"""Additive projection; old-slot writes invalidate only their changed relations."""

import django.db.models.deletion
from django.db import migrations, models

SQL = """
CREATE FUNCTION advertiser_research_category_input_changed() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    DELETE FROM advertiser_research_automaticevidencecategory WHERE evidence_id = OLD.id;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    NEW.category_version := 0;
    RETURN NEW;
END;
$$;
CREATE TRIGGER automatic_category_input_changed
BEFORE UPDATE OF product, keywords, excerpt, brand_id, promoted_names
ON advertiser_research_automaticevidence FOR EACH ROW
WHEN (ROW(OLD.product, OLD.keywords, OLD.excerpt, OLD.brand_id, OLD.promoted_names)
      IS DISTINCT FROM
      ROW(NEW.product, NEW.keywords, NEW.excerpt, NEW.brand_id, NEW.promoted_names))
EXECUTE FUNCTION advertiser_research_category_input_changed();
CREATE TRIGGER automatic_category_relation_deleted
BEFORE DELETE ON advertiser_research_automaticevidence FOR EACH ROW
EXECUTE FUNCTION advertiser_research_category_input_changed();

CREATE FUNCTION advertiser_research_category_brand_changed() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    UPDATE advertiser_research_automaticevidence SET category_version = 0 WHERE brand_id = NEW.id;
    DELETE FROM advertiser_research_automaticevidencecategory
    WHERE evidence_id IN (SELECT id FROM advertiser_research_automaticevidence WHERE brand_id = NEW.id);
    RETURN NEW;
END;
$$;
CREATE TRIGGER automatic_category_brand_changed
AFTER UPDATE OF brand ON advertiser_research_automaticbrand FOR EACH ROW
WHEN (OLD.brand IS DISTINCT FROM NEW.brand)
EXECUTE FUNCTION advertiser_research_category_brand_changed();
"""

REVERSE = """
DROP TRIGGER automatic_category_brand_changed ON advertiser_research_automaticbrand;
DROP FUNCTION advertiser_research_category_brand_changed();
DROP TRIGGER automatic_category_relation_deleted ON advertiser_research_automaticevidence;
DROP TRIGGER automatic_category_input_changed ON advertiser_research_automaticevidence;
DROP FUNCTION advertiser_research_category_input_changed();
"""


def backfill(apps, schema_editor):
    # This is a disposable projection, not a historical source/identity transformation.
    from automation.ppl_projection import refresh_categories

    refresh_categories(apps=apps, using=schema_editor.connection.alias)
    # The new table/column have no planner statistics until autovacuum runs.
    # Publish their distribution before the first topic request reaches this slot.
    schema_editor.execute("ANALYZE advertiser_research_automaticevidencecategory")
    schema_editor.execute("ANALYZE advertiser_research_automaticevidence (category_version)")


class Migration(migrations.Migration):
    atomic = False
    dependencies = [("advertiser_research", "0010_youtube_advertiser_sources")]
    operations = [
        migrations.AddField(
            model_name="automaticevidence",
            name="category_version",
            field=models.PositiveSmallIntegerField(
                db_default=0, db_index=True, default=0, editable=False
            ),
        ),
        migrations.CreateModel(
            name="AutomaticEvidenceCategory",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("category", models.CharField(max_length=32)),
                (
                    "evidence",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="category_rows",
                        to="advertiser_research.automaticevidence",
                    ),
                ),
            ],
            options={
                "default_permissions": (),
                "indexes": [
                    models.Index(fields=["category", "evidence"], name="automatic_category_lookup")
                ],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("evidence", "category"), name="automatic_evidence_category_once"
                    )
                ],
            },
        ),
        migrations.RunSQL(SQL, REVERSE),
        migrations.RunPython(backfill, migrations.RunPython.noop),
    ]
