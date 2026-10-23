from importlib import import_module

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("video_reviews", "0002_owner_database_cascade")]
    operations = [
        migrations.AlterField(
            model_name="videoreview",
            name="owner",
            field=models.ForeignKey(
                null=True, on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL
            ),
        ),
        migrations.AddField(
            model_name="videoreview",
            name="guest_key",
            field=models.UUIDField(null=True, db_index=True),
        ),
        migrations.AddConstraint(
            model_name="videoreview",
            constraint=models.UniqueConstraint(
                fields=("guest_key", "side", "client_key"), name="video_review_guest_idempotency"
            ),
        ),
        migrations.RunPython(
            import_module("video_reviews.migrations.0002_owner_database_cascade").forwards,
            migrations.RunPython.noop,
        ),
    ]
