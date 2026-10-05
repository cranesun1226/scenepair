"""Additive columns available before legacy account fixtures/writers migrate."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("matching", "0038_advertiser_expansion")]
    operations = [
        migrations.AddField(
            model_name="businesslogo",
            name="validation_seal",
            field=models.CharField(max_length=64, default="", db_default="", editable=False),
        ),
        migrations.AddField(
            model_name="companydirectorylogo",
            name="validation_seal",
            field=models.CharField(max_length=64, default="", db_default="", editable=False),
        ),
        migrations.AddField(
            model_name="businessaccount",
            name="logo_registration_completed",
            field=models.BooleanField(default=False, db_default=False, editable=False),
        ),
        migrations.AddField(
            model_name="companydirectoryentry",
            name="logo_registration_completed",
            field=models.BooleanField(default=False, db_default=False, editable=False),
        ),
        migrations.AddField(
            model_name="businessaccount",
            name="logo_required",
            field=models.BooleanField(default=True, db_default=True, editable=False),
        ),
        migrations.AddField(
            model_name="companydirectoryentry",
            name="logo_required",
            field=models.BooleanField(default=True, db_default=True, editable=False),
        ),
        migrations.AddField(
            model_name="businesslogo",
            name="content_sha256",
            field=models.CharField(max_length=64, default="", db_default="", editable=False),
        ),
        migrations.AddField(
            model_name="companydirectorylogo",
            name="content_sha256",
            field=models.CharField(max_length=64, default="", db_default="", editable=False),
        ),
    ]
