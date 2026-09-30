"""Join compatible logo candidate expansion and the deferred legacy contract."""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("matching", "0042_operator_alert_merge"),
        ("matching", "0043_company_logo_candidates"),
    ]
    operations = []
