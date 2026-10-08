from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("advertiser_research", "0007_automatic_decision_audit")]
    operations = [
        migrations.AlterField(
            model_name="collectorstate",
            name="automatic_ready",
            field=models.BooleanField(default=False, db_default=False),
        )
    ]
