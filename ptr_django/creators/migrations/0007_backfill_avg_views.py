"""스키마 변경과 집계를 분리해 잠금 시간을 줄이고 실패 시 재실행을 허용한다."""

from django.db import migrations, transaction
from django.utils import timezone


def backfill_avg_views(apps, schema_editor):
    Channel = apps.get_model("creators", "Channel")
    Video = apps.get_model("creators", "Video")
    alias = schema_editor.connection.alias
    ids = (
        Channel.objects.using(alias).filter(avg_views_at__isnull=True).values_list("pk", flat=True)
    )
    for channel_id in ids.iterator():
        with transaction.atomic(using=alias):
            channel = (
                Channel.objects.using(alias)
                .select_for_update()
                .filter(
                    pk=channel_id,
                    status="CONNECTED",
                    avg_views_at__isnull=True,
                )
                .first()
            )
            if channel is None:
                continue
            counts = []
            for metadata in (
                Video.objects.using(alias)
                .filter(channel_id=channel_id)
                .values_list("metadata", flat=True)
            ):
                try:
                    count = int(metadata.get("view_count")) if isinstance(metadata, dict) else -1
                except (TypeError, ValueError, OverflowError):
                    continue
                if 0 <= count <= 2**63 - 1:
                    counts.append(count)
            channel.avg_views = sum(counts) // len(counts) if counts else None
            channel.avg_views_at = timezone.now()
            channel.save(using=alias, update_fields=["avg_views", "avg_views_at"])


class Migration(migrations.Migration):
    atomic = False
    dependencies = [("creators", "0006_channel_avg_views_channel_avg_views_at")]
    operations = [migrations.RunPython(backfill_avg_views, migrations.RunPython.noop)]
