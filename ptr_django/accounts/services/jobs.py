from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from accounts.models import (
    AccountJob,
    AccountProfile,
    ConsentAcceptance,
    IdempotencyRecord,
    OAuthAttempt,
    OAuthBrowser,
    ReauthProof,
    SocialIdentity,
)
from accounts.services.kakao import KakaoClient
from growth.models import Experiment, Product

RETRY_DELAYS = [60, 300, 1_800, 7_200, 21_600]


class JobDeferred(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def lease_due_job():
    now = timezone.now()
    with transaction.atomic():
        queryset = AccountJob.objects.filter(next_run_at__lte=now).exclude(
            kind=AccountJob.Kind.STOP_ADS
        )
        queryset = queryset.filter(status__in=[AccountJob.Status.PENDING, AccountJob.Status.FAILED]) | queryset.filter(
            status=AccountJob.Status.RUNNING, lease_expires_at__lte=now
        )
        job = queryset.select_for_update(skip_locked=True).order_by("next_run_at", "created_at").first()
        if not job:
            return None
        job.status = AccountJob.Status.RUNNING
        job.attempts += 1
        job.lease_expires_at = now + timedelta(minutes=2)
        job.save(update_fields=["status", "attempts", "lease_expires_at"])
        return job.id


def _process_unlink(job):
    identity = SocialIdentity.objects.filter(user=job.user).first()
    if not identity or identity.unlinked_at:
        return
    KakaoClient().unlink(identity.provider_subject)
    SocialIdentity.objects.filter(pk=identity.pk, unlinked_at__isnull=True).update(
        unlinked_at=timezone.now()
    )


def _process_purge(job):
    identity = SocialIdentity.objects.filter(user=job.user).first()
    if identity and not identity.unlinked_at:
        completed_unlink = AccountJob.objects.filter(
            user=job.user,
            kind=AccountJob.Kind.UNLINK,
            status=AccountJob.Status.COMPLETED,
        ).exists()
        if not completed_unlink:
            raise JobDeferred("unlink_pending")
    products = Product.objects.filter(advertiser__owner_user=job.user)
    Experiment.objects.filter(product__in=products).update(
        status=Experiment.Status.PAUSED,
        hypothesis="",
        learnings="",
        conversion_definition="",
    )
    for product in products:
        product.url = f"https://deleted.invalid/{product.id}"
        product.name = ""
        product.tagline = ""
        product.description = ""
        product.category = ""
        product.public_note = ""
        product.internal_notes = ""
        product.receipt_enabled = False
        product.receipt_disabled_at = timezone.now()
        product.save(
            update_fields=[
                "url",
                "name",
                "tagline",
                "description",
                "category",
                "public_note",
                "internal_notes",
                "receipt_enabled",
                "receipt_disabled_at",
                "updated_at",
            ]
        )
    ConsentAcceptance.objects.filter(user=job.user).delete()
    ReauthProof.objects.filter(user=job.user).delete()
    IdempotencyRecord.objects.filter(user=job.user).delete()
    SocialIdentity.objects.filter(user=job.user).delete()
    profile = AccountProfile.objects.select_for_update().get(user=job.user)
    profile.display_name = ""
    profile.status = AccountProfile.Status.DELETED
    profile.deleted_at = timezone.now()
    profile.save(update_fields=["display_name", "status", "deleted_at", "updated_at"])
    get_user_model().objects.filter(pk=job.user_id).update(is_active=False)


def process_job(job_id):
    job = AccountJob.objects.select_related("user").get(pk=job_id)
    try:
        if job.kind == AccountJob.Kind.UNLINK:
            _process_unlink(job)
        elif job.kind == AccountJob.Kind.PURGE:
            with transaction.atomic():
                _process_purge(job)
        elif job.kind == AccountJob.Kind.RECONCILE_UNLINK:
            raise JobDeferred("manual_reconciliation_required")
    except Exception as exc:
        delay_index = min(max(job.attempts - 1, 0), len(RETRY_DELAYS) - 1)
        AccountJob.objects.filter(pk=job.id).update(
            status=AccountJob.Status.FAILED,
            next_run_at=timezone.now() + timedelta(seconds=RETRY_DELAYS[delay_index]),
            lease_expires_at=None,
            last_error_code=getattr(exc, "code", type(exc).__name__)[:64],
        )
        return False
    AccountJob.objects.filter(pk=job.id).update(
        status=AccountJob.Status.COMPLETED,
        completed_at=timezone.now(),
        lease_expires_at=None,
        last_error_code="",
    )
    return True


def cleanup_expired_records():
    now = timezone.now()
    ReauthProof.objects.filter(expires_at__lt=now - timedelta(hours=24)).delete()
    IdempotencyRecord.objects.filter(expires_at__lt=now).delete()
    OAuthAttempt.objects.filter(created_at__lt=now - timedelta(hours=24)).delete()
    OAuthBrowser.objects.filter(expires_at__lt=now - timedelta(hours=24)).delete()
