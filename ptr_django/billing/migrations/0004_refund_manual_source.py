import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("billing", "0003_paymentorder_manual_refunded_amount_and_more")]
    operations = [
        migrations.AddField(
            model_name="refund",
            name="manual_source",
            field=models.OneToOneField(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="manual_replacement",
                to="billing.refund",
            ),
        )
    ]
