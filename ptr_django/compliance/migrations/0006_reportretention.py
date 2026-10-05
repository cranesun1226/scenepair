from datetime import timedelta

import django.db.models.deletion
from django.db import migrations, models
from django.utils import timezone


def preserve_existing_reports(apps, schema_editor):
    Report = apps.get_model("matching", "Report")
    Retention = apps.get_model("compliance", "ReportRetention")
    # 과거 실제 처리 시각을 추정하지 않는다. 이관 시점부터 보수적으로 보존한다.
    now = timezone.now()
    rows = []
    for pk in (
        Report.objects.exclude(status="PENDING")
        .values_list("pk", flat=True)
        .iterator(chunk_size=500)
    ):
        rows.append(
            Retention(report_id=pk, resolved_at=now, retain_until=now + timedelta(days=365 * 3 + 1))
        )
        if len(rows) == 500:
            Retention.objects.bulk_create(rows)
            rows = []
    Retention.objects.bulk_create(rows)


class Migration(migrations.Migration):
    dependencies = [("compliance", "0005_releaseapproval_decision")]
    operations = [
        migrations.CreateModel(
            name="ReportRetention",
            fields=[
                (
                    "report",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        primary_key=True,
                        related_name="legal_retention",
                        serialize=False,
                        to="matching.report",
                    ),
                ),
                ("resolved_at", models.DateTimeField(blank=True, null=True)),
                ("retain_until", models.DateTimeField(blank=True, db_index=True, null=True)),
            ],
            options={
                "verbose_name": "직접 거래 신고 보존",
                "verbose_name_plural": "직접 거래 신고 보존",
                "default_permissions": ("view",),
            },
        ),
        migrations.RunPython(preserve_existing_reports, migrations.RunPython.noop),
    ]
