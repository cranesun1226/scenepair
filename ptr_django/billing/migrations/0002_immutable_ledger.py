from django.db import migrations


def immutable(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    schema_editor.execute("""
        CREATE FUNCTION credit_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'Credit ledger is append only'; END $$;
        CREATE TRIGGER credit_entry_immutable BEFORE UPDATE OR DELETE
        ON billing_creditentry FOR EACH ROW EXECUTE FUNCTION credit_immutable();
        CREATE TRIGGER credit_allocation_immutable BEFORE UPDATE OR DELETE
        ON billing_creditallocation FOR EACH ROW EXECUTE FUNCTION credit_immutable();
    """)


def reverse(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("""
            DROP TRIGGER credit_entry_immutable ON billing_creditentry;
            DROP TRIGGER credit_allocation_immutable ON billing_creditallocation;
            DROP FUNCTION credit_immutable();
        """)


class Migration(migrations.Migration):
    dependencies = [("billing", "0001_initial")]
    operations = [migrations.RunPython(immutable, reverse)]
