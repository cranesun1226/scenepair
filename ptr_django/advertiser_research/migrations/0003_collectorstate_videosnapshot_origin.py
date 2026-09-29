import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("advertiser_research", "0002_brandsuggestion_company_verified_excerpt_and_more")
    ]
    operations = [
        migrations.CreateModel(
            name="CollectorState",
            fields=[
                (
                    "id",
                    models.PositiveSmallIntegerField(
                        default=1, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("policy_version", models.PositiveSmallIntegerField(default=0)),
                ("extraction_approved", models.BooleanField(default=False)),
                ("seen_at", models.DateTimeField()),
            ],
            options={"default_permissions": ()},
        ),
        migrations.AddField(
            model_name="videosnapshot",
            name="automatic_created",
            field=models.BooleanField(default=False, editable=False),
        ),
        migrations.AddField(
            model_name="videosnapshot",
            name="collection_job",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                to="advertiser_research.collectionjob",
            ),
        ),
    ]
