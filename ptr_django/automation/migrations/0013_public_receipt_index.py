"""Find the latest public receipt without scanning the retained call history."""

from django.contrib.postgres.operations import AddIndexConcurrently
from django.db import migrations, models


class Migration(migrations.Migration):
    atomic = False
    dependencies = [("advertiser_research", "0012_youtube_channel_candidate")]
    operations = [
        AddIndexConcurrently(
            model_name="collectionbatch",
            index=models.Index(
                fields=["-received_at"],
                condition=(
                    models.Q(counts__newly_public_videos__gt=0)
                    | models.Q(counts__updated_public_videos__gt=0)
                    | models.Q(counts__videos__gt=0)
                ),
                name="collection_public_receipt_time",
            ),
        )
    ]
