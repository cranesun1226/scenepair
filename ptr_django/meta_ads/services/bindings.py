import hashlib
import json
from datetime import timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from accounts.models import AuditEvent, IdempotencyRecord
from growth.models import Experiment, Product, Visit
from meta_ads.models import (
    ExperimentMetaBinding,
    MetaCampaign,
    MetaCampaignDaily,
    MetaSyncJob,
)


class BindingError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def binding_payload(binding):
    return {
        "id": str(binding.id),
        "experiment_id": binding.experiment_id,
        "campaign_id": str(binding.campaign_id),
        "campaign_name": binding.campaign.name,
        "measurement_status": binding.measurement_status,
        "tracking_url": (
            f"{settings.PUBLIC_SITE_URL}/find?campaign={binding.experiment.slug}"
            f"&tracking={binding.tracking_key}"
        ),
    }


def bind_campaign(user, advertiser, experiment_id, campaign_id, confirm_exclusive, key):
    if not confirm_exclusive:
        raise BindingError("EXCLUSIVE_CONFIRMATION_REQUIRED")
    canonical = json.dumps(
        {"campaign_id": str(campaign_id), "confirm_exclusive": True},
        sort_keys=True,
        separators=(",", ":"),
    )
    request_hash = hashlib.sha256(canonical.encode()).hexdigest()
    now = timezone.now()
    with transaction.atomic():
        advertiser = type(advertiser).objects.select_for_update().get(pk=advertiser.pk)
        record, created = IdempotencyRecord.objects.get_or_create(
            user=user,
            operation="meta_binding",
            key=key,
            defaults={
                "request_hash": request_hash,
                "response_status": 0,
                "response_body": {},
                "expires_at": now + timedelta(hours=24),
            },
        )
        record = IdempotencyRecord.objects.select_for_update().get(pk=record.pk)
        if not created:
            if record.request_hash != request_hash:
                raise BindingError("IDEMPOTENCY_CONFLICT")
            if record.response_status:
                binding = ExperimentMetaBinding.objects.select_related(
                    "campaign", "experiment"
                ).get(pk=record.response_body["id"])
                return binding, False
        experiment = (
            Experiment.objects.select_for_update()
            .select_related("product")
            .filter(pk=experiment_id, product__advertiser=advertiser)
            .first()
        )
        campaign = (
            MetaCampaign.objects.select_for_update()
            .select_related("ad_account__connection")
            .filter(pk=campaign_id, ad_account__connection__advertiser=advertiser)
            .first()
        )
        if not experiment or not campaign:
            raise BindingError("NOT_FOUND")
        if campaign.landing_mode == MetaCampaign.LandingMode.DIRECT_PRODUCT:
            raise BindingError("CAMPAIGN_DESTINATION_INCOMPATIBLE")
        if (
            experiment.channel != "meta"
            or experiment.product.status != Product.Status.SELECTED
            or experiment.status not in {
                Experiment.Status.DRAFT,
                Experiment.Status.RUNNING,
                Experiment.Status.PAUSED,
            }
        ):
            raise BindingError("EXPERIMENT_NOT_BINDABLE")
        try:
            binding, bound = ExperimentMetaBinding.objects.get_or_create(
                experiment=experiment, defaults={"campaign": campaign}
            )
        except IntegrityError as exc:
            raise BindingError("BINDING_CONFLICT") from exc
        if binding.campaign_id != campaign.id:
            raise BindingError("BINDING_CONFLICT")
        job = queue_initial_history(binding, now=now)
        payload = binding_payload(binding)
        payload["job_id"] = str(job.id)
        record.response_status = 201 if bound else 200
        record.response_body = {"id": str(binding.id)}
        record.save(update_fields=["response_status", "response_body"])
    return binding, bound


def queue_daily_job(binding, now=None, slot="manual"):
    now = now or timezone.now()
    until = now.date()
    since = until - timedelta(days=6 if slot == "initial" else 89)
    connection = binding.campaign.ad_account.connection
    job, _ = MetaSyncJob.objects.get_or_create(
        dedupe_key=f"{connection.generation}:daily:{binding.campaign_id}:{since}:{until}:{slot}",
        defaults={
            "connection": connection,
            "campaign": binding.campaign,
            "kind": MetaSyncJob.Kind.DAILY,
            "since": since,
            "until": until,
            "connection_generation": connection.generation,
            "next_run_at": now,
        },
    )
    return job


def queue_initial_history(binding, now=None):
    now = now or timezone.now()
    recent = queue_daily_job(binding, now=now, slot="initial")
    connection = binding.campaign.ad_account.connection
    chunk_until = recent.since - timedelta(days=1)
    oldest = now.date() - timedelta(days=89)
    sequence = 1
    while chunk_until >= oldest:
        chunk_since = max(oldest, chunk_until - timedelta(days=6))
        MetaSyncJob.objects.get_or_create(
            dedupe_key=(
                f"{connection.generation}:daily:{binding.campaign_id}:"
                f"{chunk_since}:{chunk_until}:backfill"
            ),
            defaults={
                "connection": connection,
                "campaign": binding.campaign,
                "kind": MetaSyncJob.Kind.DAILY,
                "since": chunk_since,
                "until": chunk_until,
                "connection_generation": connection.generation,
                "next_run_at": now + timedelta(seconds=sequence),
            },
        )
        chunk_until = chunk_since - timedelta(days=1)
        sequence += 1
    return recent


def unbind_campaign(advertiser, experiment_id):
    with transaction.atomic():
        binding = (
            ExperimentMetaBinding.objects.select_for_update()
            .filter(
                experiment_id=experiment_id,
                experiment__product__advertiser=advertiser,
            )
            .first()
        )
        if not binding:
            return
        has_metrics = MetaCampaignDaily.objects.filter(campaign=binding.campaign).exists()
        has_visits = Visit.objects.filter(meta_binding=binding).exists()
        if has_metrics or has_visits:
            raise BindingError("BINDING_LOCKED")
        binding.delete()


def verify_tracking(binding_id, user):
    now = timezone.now()
    with transaction.atomic():
        binding = (
            ExperimentMetaBinding.objects.select_for_update()
            .select_related("experiment")
            .get(pk=binding_id)
        )
        kst = ZoneInfo("Asia/Seoul")
        verified_next_day = timezone.localtime(now, kst).date() + timedelta(days=1)
        starts_at = timezone.localtime(binding.experiment.starts_at, kst)
        first_full_day = starts_at.date()
        if starts_at.time().replace(tzinfo=None).isoformat() != "00:00:00":
            first_full_day += timedelta(days=1)
        binding.measurement_status = ExperimentMetaBinding.MeasurementStatus.VERIFIED
        binding.comparable_from = max(verified_next_day, first_full_day)
        binding.verified_by = user
        binding.verified_at = now
        binding.invalidated_at = None
        binding.save(
            update_fields=[
                "measurement_status",
                "comparable_from",
                "verified_by",
                "verified_at",
                "invalidated_at",
            ]
        )
        AuditEvent.objects.create(
            actor_user=user,
            target=binding.id,
            action="meta_tracking_verified",
            result_code="verified",
        )
    return binding


def invalidate_tracking(binding_id, user):
    with transaction.atomic():
        binding = ExperimentMetaBinding.objects.select_for_update().get(pk=binding_id)
        binding.measurement_status = ExperimentMetaBinding.MeasurementStatus.INVALID
        binding.invalidated_at = timezone.now()
        binding.save(update_fields=["measurement_status", "invalidated_at"])
        AuditEvent.objects.create(
            actor_user=user,
            target=binding.id,
            action="meta_tracking_invalidated",
            result_code="invalid",
        )
    return binding
