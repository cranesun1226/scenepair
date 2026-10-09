"""Join additive signup handoff and the explicit legacy physical contract."""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("matching", "0053_youtube_identity_merge"),
        ("matching", "0054_reviewed_youtube_signup_handoff"),
    ]
    operations = []
