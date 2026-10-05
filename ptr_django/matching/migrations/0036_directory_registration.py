from django.db import migrations, models
from django.utils import timezone


def backfill(apps, schema_editor):
    Business = apps.get_model("matching", "BusinessAccount")
    Log = apps.get_model("matching", "OperationLog")
    Profile = apps.get_model("matching", "CollaborationProfile")
    Campaign = apps.get_model("matching", "Campaign")
    now = timezone.now()
    approved_ids = Log.objects.filter(action="광고주 검수: REVIEW_APPROVED").values("business_id")
    for business in Business.objects.filter(
        models.Q(status="REVIEW_APPROVED") | models.Q(pk__in=approved_ids)
    ).iterator():
        Business.objects.filter(pk=business.pk).update(
            directory_registered_at=business.reviewed_at or business.consented_at or now
        )
    # 구 숨김 플래그는 판정에서 폐기한다. 등록 기록과 실제 등록 조건으로만 복구한다.
    Profile.objects.filter(
        onboarded_at__isnull=True, consented_at__isnull=False, prices__isnull=False
    ).update(onboarded_at=now)
    Profile.objects.exclude(onboarded_at=None).update(discovery_paused_at=None, available=True)
    Campaign.objects.filter(
        mode="DIRECT",
        origin="BUSINESS",
        status__in=["RECEIVED", "SOURCING", "PROPOSED", "NEGOTIATING"],
        published_at=None,
    ).update(published_at=now)


class Migration(migrations.Migration):
    dependencies = [("matching", "0035_remove_report_report_needs_context_and_more")]
    operations = [
        migrations.AddField(
            model_name="businessaccount",
            name="directory_registered_at",
            field=models.DateTimeField(
                "최초 광고주 승인 시각", null=True, blank=True, editable=False, db_index=True
            ),
        ),
        migrations.RunPython(backfill, migrations.RunPython.noop),
    ]
