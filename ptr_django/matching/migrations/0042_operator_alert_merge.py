"""Join the independent compatible alert expansion and legacy schema contract."""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("matching", "0040_advertiser_contract"),
        ("matching", "0041_unlinked_pitch_alerts"),
    ]
    operations = []
