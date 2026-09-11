import uuid
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from creative_agent.models import CreativeRegistration
from creative_agent.serializers import PublishConfigSerializer
from creative_agent.services.storage import read_bytes
from meta_ads.models import MetaAdAccount, MetaCampaign, MetaConnection, MetaPageAsset

from .assets import PAGE_AD_TASKS, missing_publish_permissions
from .connections import connection_token
from .publish_client import MetaPublishClient, MetaPublishError


class PublishingError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def validate_registration(registration):
    if registration.approval.scope == "seed_preparation":
        raise PublishingError("PREPARATION_ONLY_APPROVAL")
    if registration.channel != CreativeRegistration.Channel.META_API:
        raise PublishingError("META_CHANNEL_REQUIRED")
    if registration.approval.revoked_at or registration.project.status != "active":
        raise PublishingError("APPROVAL_STALE")
    if registration.approval.snapshot_hash != registration.snapshot.get("approval_hash"):
        raise PublishingError("APPROVAL_STALE")
    config_serializer = PublishConfigSerializer(data=registration.snapshot.get("publish_config"))
    if not config_serializer.is_valid():
        raise PublishingError("META_PUBLISH_CONFIG_INVALID")
    config = config_serializer.validated_data
    connection = MetaConnection.objects.filter(
        advertiser=registration.project.advertiser,
        status=MetaConnection.Status.CONNECTED,
        generation=registration.connection_generation,
    ).first()
    if not connection or missing_publish_permissions(connection):
        raise PublishingError("META_WRITE_PERMISSION_REQUIRED")
    account = MetaAdAccount.objects.filter(pk=config["ad_account_id"], connection=connection).first()
    page = MetaPageAsset.objects.filter(
        connection=connection,
        external_id=config["page_id"],
        inaccessible_at__isnull=True,
    ).first()
    if not account or account.currency != "KRW" or account.timezone_name != "Asia/Seoul":
        raise PublishingError("META_ASSET_UNAVAILABLE")
    if not page or not PAGE_AD_TASKS.intersection(page.tasks):
        raise PublishingError("META_ASSET_UNAVAILABLE")
    asset = registration.approval.revision.final_asset
    if not asset or asset.status != "ready" or asset.sha256 != registration.approval.snapshot.get("asset_sha256"):
        raise PublishingError("APPROVAL_STALE")
    return connection, account, page, config, asset


def queue_registration(registration, snapshot_hash):
    if registration.approval.scope == "seed_preparation":
        raise PublishingError("PREPARATION_ONLY_APPROVAL")
    with transaction.atomic():
        registration = CreativeRegistration.objects.select_for_update().get(pk=registration.pk)
        if registration.snapshot_hash != snapshot_hash:
            raise PublishingError("APPROVAL_STALE")
        if registration.status not in {
            CreativeRegistration.Status.PREPARED,
            CreativeRegistration.Status.FAILED,
        }:
            raise PublishingError("REGISTRATION_NOT_RETRYABLE")
        validate_registration(registration)
        registration.status = CreativeRegistration.Status.QUEUED
        registration.next_run_at = timezone.now()
        registration.error_code = ""
        registration.save(update_fields=["status", "next_run_at", "error_code", "updated_at"])
    return registration


def claim_registration(now=None):
    now = now or timezone.now()
    with transaction.atomic():
        registration = (
            CreativeRegistration.objects.select_for_update(skip_locked=True)
            .filter(status=CreativeRegistration.Status.QUEUED, next_run_at__lte=now)
            .order_by("next_run_at", "created_at")
            .first()
        )
        if not registration:
            return None
        registration.status = CreativeRegistration.Status.RUNNING
        registration.attempts += 1
        registration.lease_token = uuid.uuid4()
        registration.lease_expires_at = now + timedelta(minutes=6)
        registration.save(
            update_fields=["status", "attempts", "lease_token", "lease_expires_at", "updated_at"]
        )
        return registration.id, registration.lease_token


def save_step(registration_id, token, step, objects, trace_id=""):
    with transaction.atomic():
        registration = CreativeRegistration.objects.select_for_update().get(pk=registration_id)
        if registration.lease_token != token or registration.status != CreativeRegistration.Status.RUNNING:
            raise PublishingError("REGISTRATION_LEASE_LOST")
        registration.publish_step = step
        registration.external_objects = objects
        registration.provider_trace_id = trace_id
        registration.save(
            update_fields=["publish_step", "external_objects", "provider_trace_id", "updated_at"]
        )


def process_next_registration(client_factory=MetaPublishClient):
    claim = claim_registration()
    if not claim:
        return False
    registration_id, token = claim
    registration = CreativeRegistration.objects.select_related(
        "project__advertiser", "approval__revision__final_asset"
    ).get(pk=registration_id)
    objects = dict(registration.external_objects)
    try:
        connection, account, page, config, asset = validate_registration(registration)
        client = client_factory(connection_token(connection))
        marker = f"ptr:{str(registration.id)[:8]}"
        if not objects.get("image_hash"):
            objects["image_hash"] = client.upload_image(account.external_id, read_bytes(asset.storage_key))
            save_step(registration_id, token, "image", objects)
        if not objects.get("campaign_id"):
            objects["campaign_id"] = client.create_campaign(
                account.external_id, name=f"{marker}:campaign {config['campaign_name']}"
            )
            save_step(registration_id, token, "campaign", objects)
        if not objects.get("adset_id"):
            serializable_config = {
                **config,
                "start_time": config["start_time"].isoformat(),
                "end_time": config["end_time"].isoformat() if config.get("end_time") else None,
            }
            objects["adset_id"] = client.create_adset(
                account.external_id,
                campaign_id=objects["campaign_id"],
                config=serializable_config,
            )
            save_step(registration_id, token, "adset", objects)
        if not objects.get("creative_id"):
            objects["creative_id"] = client.create_creative(
                account.external_id,
                image_hash=objects["image_hash"],
                destination_url=registration.destination_url,
                page_id=page.external_id,
                payload=registration.approval.snapshot["payload"],
                name=f"{marker}:creative {config['ad_name']}",
            )
            save_step(registration_id, token, "creative", objects)
        if not objects.get("ad_id"):
            objects["ad_id"] = client.create_ad(
                account.external_id,
                adset_id=objects["adset_id"],
                creative_id=objects["creative_id"],
                name=f"{marker}:ad {config['ad_name']}",
            )
            save_step(registration_id, token, "ad", objects)
        for key in ("campaign_id", "adset_id", "ad_id"):
            client.verify_paused(objects[key])
        campaign, _ = MetaCampaign.objects.update_or_create(
            external_id=objects["campaign_id"],
            defaults={
                "ad_account": account,
                "name": config["campaign_name"],
                "objective": "OUTCOME_TRAFFIC",
                "effective_status": "PAUSED",
                "last_seen_at": timezone.now(),
                "landing_mode": MetaCampaign.LandingMode.DIRECT_PRODUCT,
            },
        )
        with transaction.atomic():
            locked = CreativeRegistration.objects.select_for_update().get(pk=registration_id)
            if locked.lease_token != token:
                raise PublishingError("REGISTRATION_LEASE_LOST")
            locked.campaign = campaign
            locked.status = CreativeRegistration.Status.REGISTERED
            locked.publish_step = "verify"
            locked.external_objects = objects
            locked.lease_token = None
            locked.lease_expires_at = None
            locked.next_run_at = None
            locked.save()
    except (PublishingError, MetaPublishError) as exc:
        uncertain = getattr(exc, "uncertain", False)
        with transaction.atomic():
            locked = CreativeRegistration.objects.select_for_update().get(pk=registration_id)
            if locked.lease_token != token:
                return True
            locked.status = (
                CreativeRegistration.Status.UNKNOWN if uncertain else CreativeRegistration.Status.FAILED
            )
            locked.error_code = getattr(exc, "code", "META_PUBLISH_FAILED")
            locked.provider_trace_id = getattr(exc, "trace_id", "")
            locked.external_objects = objects
            locked.lease_token = None
            locked.lease_expires_at = None
            locked.next_run_at = None
            locked.save()
    return True
