"""Join additive chat history and the explicit legacy physical contract."""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("matching", "0055_source_handoff_merge"),
        ("matching", "0057_chatarchive"),
    ]
    operations = []
