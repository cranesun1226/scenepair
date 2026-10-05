from datetime import timedelta

from django.db.models.signals import post_save
from django.dispatch import receiver
from django.utils import timezone

from matching.models import BusinessAccount, Report

from .models import BusinessVerification, ReportRetention


@receiver(post_save, sender=BusinessAccount)
def save_business_identity(sender, instance, **kwargs):
    values = getattr(instance, "_legal_identity", None)
    if values is None:
        return
    row, created = BusinessVerification.objects.get_or_create(business=instance, defaults=values)
    if not created and any(getattr(row, key) != value for key, value in values.items()):
        for key, value in values.items():
            setattr(row, key, value)
        row.verified_at, row.identity_hash = None, ""
        row.save()


@receiver(post_save, sender=Report)
def track_report_resolution(sender, instance, raw=False, **kwargs):
    if raw:
        return
    row, _ = ReportRetention.objects.get_or_create(report=instance)
    if instance.status == Report.Status.PENDING:
        if row.resolved_at:
            row.resolved_at, row.retain_until = None, None
            row.save(update_fields=["resolved_at", "retain_until"])
    elif row.resolved_at is None:
        row.resolved_at = timezone.now()
        row.retain_until = row.resolved_at + timedelta(days=365 * 3 + 1)
        row.save(update_fields=["resolved_at", "retain_until"])
