from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("matching", "0030_business_pending_website")]

    operations = [
        migrations.AddField(
            model_name="collaborationprofile",
            name="discovery_paused_at",
            field=models.DateTimeField(blank=True, null=True, verbose_name="광고주 탐색 숨김 시각"),
        ),
    ]
