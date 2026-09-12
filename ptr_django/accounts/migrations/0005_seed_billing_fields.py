import uuid

from django.db import migrations, models


def populate_customer_keys(apps, schema_editor):
    advertiser = apps.get_model("accounts", "AdvertiserAccount")
    for account in advertiser.objects.filter(billing_customer_key__isnull=True).iterator():
        account.billing_customer_key = uuid.uuid4()
        account.save(update_fields=["billing_customer_key"])


class Migration(migrations.Migration):
    dependencies = [("accounts", "0004_advertiseraccount_seed_preparation_enabled")]

    operations = [
        migrations.AddField(
            model_name="advertiseraccount",
            name="seed_billing_enabled",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="advertiseraccount",
            name="billing_customer_key",
            field=models.UUIDField(editable=False, null=True),
        ),
        migrations.RunPython(populate_customer_keys, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="advertiseraccount",
            name="billing_customer_key",
            field=models.UUIDField(default=uuid.uuid4, editable=False, unique=True),
        ),
    ]
