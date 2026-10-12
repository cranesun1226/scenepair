"""Add a planner-visible identity marker without changing any source URL/ID."""

from django.contrib.postgres.operations import AddIndexConcurrently
from django.db import migrations, models
from django.db.models.functions import Concat


class Migration(migrations.Migration):
    atomic = False
    dependencies = [("matching", "0057_chatarchive")]
    operations = [
        migrations.AddField(
            model_name="companyadvertisingevidence",
            name="video_identity_current",
            field=models.GeneratedField(
                db_persist=True,
                expression=models.Case(
                    models.When(
                        url=Concat(
                            models.Value("https://www.youtube.com/watch?v="), models.F("video_id")
                        ),
                        video_id__regex=r"^[A-Za-z0-9_-]{11}$",
                        then=models.Value(True),
                    ),
                    default=models.Value(False),
                    output_field=models.BooleanField(),
                ),
                output_field=models.BooleanField(),
            ),
        ),
        AddIndexConcurrently(
            model_name="companyadvertisingevidence",
            index=models.Index(
                fields=["id"],
                condition=models.Q(source="YOUTUBE", video_identity_current=False),
                name="ppl_identity_exceptions",
            ),
        ),
        migrations.RunSQL(
            "ANALYZE matching_companyadvertisingevidence (video_identity_current)",
            migrations.RunSQL.noop,
        ),
    ]
