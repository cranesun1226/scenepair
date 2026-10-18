"""Keep account deletion compatible with a slot that predates this app."""

from django.conf import settings
from django.db import migrations


def change_cascade(apps, schema_editor, cascade):
    if schema_editor.connection.vendor != "postgresql":
        return
    owner = apps.get_model(settings.AUTH_USER_MODEL)
    quote = schema_editor.quote_name
    for name in ("VideoReview", "ReviewUsage"):
        model = apps.get_model("video_reviews", name)
        table = model._meta.db_table
        with schema_editor.connection.cursor() as cursor:
            constraints = schema_editor.connection.introspection.get_constraints(cursor, table)
        for constraint, info in constraints.items():
            if info["foreign_key"] == (owner._meta.db_table, owner._meta.pk.column):
                schema_editor.execute(
                    f"ALTER TABLE {quote(table)} DROP CONSTRAINT {quote(constraint)}"
                )
                schema_editor.execute(
                    f"ALTER TABLE {quote(table)} ADD CONSTRAINT {quote(constraint)} "
                    f"FOREIGN KEY ({quote('owner_id')}) REFERENCES {quote(owner._meta.db_table)} "
                    f"({quote(owner._meta.pk.column)}) ON DELETE {'CASCADE' if cascade else 'NO ACTION'} "
                    "DEFERRABLE INITIALLY DEFERRED"
                )


def forwards(apps, schema_editor):
    change_cascade(apps, schema_editor, True)


def backwards(apps, schema_editor):
    change_cascade(apps, schema_editor, False)


class Migration(migrations.Migration):
    dependencies = [("video_reviews", "0001_initial")]

    operations = [migrations.RunPython(forwards, backwards)]
