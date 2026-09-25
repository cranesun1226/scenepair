from django.db import migrations


def clear_discovery_pause(apps, schema_editor):
    profiles = apps.get_model("matching", "CollaborationProfile")
    profiles.objects.filter(discovery_paused_at__isnull=False).update(discovery_paused_at=None)


class Migration(migrations.Migration):
    dependencies = [("matching", "0033_audience_discovery")]

    operations = [migrations.RunPython(clear_discovery_pause, migrations.RunPython.noop)]
