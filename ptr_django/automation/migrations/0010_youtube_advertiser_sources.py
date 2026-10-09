import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("advertiser_research", "0009_automatic_evidence_keywords"),
        ("matching", "0051_youtube_advertiser_identity"),
    ]
    operations = [
        migrations.CreateModel(
            name="AutomaticIdentityAnchor",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("key", models.CharField(db_index=True, max_length=64)),
                (
                    "kind",
                    models.CharField(
                        choices=[
                            ("CHANNEL", "제작자 범위"),
                            ("LINK", "안내 범위"),
                            ("CHANNEL_HOST", "제작자·안내 호스트 범위"),
                        ],
                        max_length=12,
                    ),
                ),
                (
                    "company",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="youtube_identity_anchors",
                        to="matching.companydirectoryentry",
                    ),
                ),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(
                        fields=("company", "key"), name="automatic_identity_anchor_once"
                    )
                ]
            },
        ),
        migrations.AlterField(
            model_name="automaticbrand",
            name="website",
            field=models.URLField(blank=True, max_length=1000),
        ),
        migrations.AddField(
            model_name="automaticevidence",
            name="source_field",
            field=models.CharField(blank=True, db_default="", default="", max_length=32),
        ),
        migrations.AddField(
            model_name="automaticevidence",
            name="source_links",
            field=models.JSONField(
                blank=True, db_default=models.Value([], models.JSONField()), default=list
            ),
        ),
        migrations.AddField(
            model_name="automaticevidence",
            name="promoted_names",
            field=models.JSONField(
                blank=True, db_default=models.Value([], models.JSONField()), default=list
            ),
        ),
    ]
