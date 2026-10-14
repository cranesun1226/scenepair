from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("matching", "0061_discovery_revision")]
    operations = [
        migrations.CreateModel(
            name="DiscoverySummary",
            fields=[
                ("key", models.CharField(max_length=64, primary_key=True, serialize=False)),
                ("payload", models.JSONField(default=dict)),
                ("computed_at", models.DateTimeField()),
            ],
        ),
    ]
