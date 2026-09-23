"""pg_stat_statements 확장을 켠다. PostgreSQL에서만 동작하고 롤백해도 유지한다."""

from django.db import migrations


def enable_stat_statements(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("CREATE EXTENSION IF NOT EXISTS pg_stat_statements")


class Migration(migrations.Migration):
    dependencies = [
        ("matching", "0028_perf_list_indexes"),
    ]

    operations = [
        migrations.RunPython(enable_stat_statements, migrations.RunPython.noop),
    ]
