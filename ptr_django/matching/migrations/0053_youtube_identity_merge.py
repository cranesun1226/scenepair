"""Join source identity expansion and the explicitly requested legacy contract."""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("matching", "0050_retire_categories"),
        ("matching", "0052_canonical_evidence_video"),
    ]
    operations = []
