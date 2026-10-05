"""Join legacy contract and additive logo enforcement without reversing history."""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("matching", "0044_logo_candidate_merge"),
        ("matching", "0046_required_advertiser_logos"),
    ]
    operations = []
