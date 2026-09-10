import hashlib
import json
import secrets
import uuid
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from accounts.models import AccountProfile
from accounts.services.consents import has_current_consents
from meta_ads.models import (
    ExperimentMetaBinding,
    MetaCampaign,
    MetaCampaignDaily,
    MetaConnection,
    MetaSyncCoverage,
    MetaSyncJob,
)

from .client import MetaClient, MetaClientError
from .crypto import CredentialError, decrypt_secret

RETRY_DELAYS = [60, 300, 1_800, 7_200, 21_600]


def schedule_due_jobs(now=None):
    now = now or timezone.now()
    local = timezone.localtime(now)
    bindings = ExperimentMetaBinding.objects.select_related(
        "campaign__ad_account__connection"
    ).filter(campaign__ad_account__connection__status=MetaConnection.Status.CONNECTED)
    for binding in bindings:
        connection = binding.campaign.ad_account.connection
        ranges = [(7, f"hourly-{local:%Y%m%d%H}")]
        if local.hour >= 3:
            ranges.append((28, f"daily-{local:%Y%m%d}"))
        if local.weekday() == 6 and local.hour >= 4:
            ranges.append((90, f"weekly-{local:%G%V}"))
        for days, slot in ranges:
            until = local.date()
            since = until - timedelta(days=days - 1)
            MetaSyncJob.objects.get_or_create(
                dedupe_key=(
                    f"{connection.generation}:daily:{binding.campaign_id}:"
                    f"{since}:{until}:{slot}"
                ),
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


def lease_due_job():
    now = timezone.now()
    with transaction.atomic():
        due = MetaSyncJob.objects.filter(next_run_at__lte=now).filter(
            Q(status__in=[MetaSyncJob.Status.QUEUED, MetaSyncJob.Status.RETRY])
            | Q(status=MetaSyncJob.Status.RUNNING, lease_expires_at__lte=now)
        )
        job = (
            due.select_for_update(skip_locked=True, of=("self",))
            .select_related("connection__advertiser__owner_user__account_profile")
            .order_by("next_run_at", "created_at")
            .first()
        )
        if not job:
            return None
        profile = job.connection.advertiser.owner_user.account_profile
        if job.kind != MetaSyncJob.Kind.DELETE and (
            job.connection.status != MetaConnection.Status.CONNECTED
            or profile.status != AccountProfile.Status.ACTIVE
            or not has_current_consents(profile.user)
        ):
            job.status = MetaSyncJob.Status.CANCELLED
            job.completed_at = now
            job.error_code = "ACCOUNT_NOT_ELIGIBLE"
            job.save(update_fields=["status", "completed_at", "error_code"])
            return None
        job.status = MetaSyncJob.Status.RUNNING
        job.attempts += 1
        job.lease_token = uuid.uuid4()
        job.lease_expires_at = now + timedelta(seconds=120)
        job.save(update_fields=["status", "attempts", "lease_token", "lease_expires_at"])
        return job.id, job.lease_token


def _paginate(fetch):
    rows = []
    after = ""
    seen = set()
    for _ in range(1_000):
        page, next_after = fetch(after)
        rows.extend(page)
        if not next_after:
            return rows
        if next_after in seen:
            raise MetaClientError("META_CURSOR_REPEATED")
        seen.add(next_after)
        after = next_after
    raise MetaClientError("META_PAGE_LIMIT_EXCEEDED")


def _process_metadata(job, client):
    account = job.connection.ad_account
    campaigns = _paginate(
        lambda after: client.list_campaigns(account.external_id, after=after)
    )
    external_ids = [item.external_id for item in campaigns]
    if len(set(external_ids)) != len(external_ids):
        raise MetaClientError("META_DUPLICATE_CAMPAIGN")
    now = timezone.now()
    with transaction.atomic():
        locked = MetaSyncJob.objects.select_for_update().select_related("connection").get(pk=job.pk)
        if (
            locked.lease_token != job.lease_token
            or locked.connection.generation != locked.connection_generation
            or locked.connection.status != MetaConnection.Status.CONNECTED
        ):
            return False
        for item in campaigns:
            MetaCampaign.objects.update_or_create(
                external_id=item.external_id,
                defaults={
                    "ad_account": account,
                    "name": item.name,
                    "objective": item.objective,
                    "effective_status": item.effective_status,
                    "provider_updated_at": item.provider_updated_at,
                    "last_seen_at": now,
                    "inaccessible_at": None,
                },
            )
        MetaCampaign.objects.filter(ad_account=account).exclude(
            external_id__in=external_ids
        ).update(inaccessible_at=now)
        account.last_success_at = now
        account.save(update_fields=["last_success_at"])
    return True


def _process_daily(job, client):
    campaign = job.campaign
    account = campaign.ad_account
    rows = _paginate(
        lambda after: client.daily_insights(
            account.external_id,
            campaign.external_id,
            job.since,
            job.until,
            after=after,
        )
    )
    by_date = {}
    for row in rows:
        if row.date in by_date:
            raise MetaClientError("META_DUPLICATE_DATE")
        by_date[row.date] = row
    now = timezone.now()
    revision = uuid.uuid4()
    with transaction.atomic():
        locked = MetaSyncJob.objects.select_for_update().select_related("connection").get(pk=job.pk)
        if (
            locked.lease_token != job.lease_token
            or locked.connection.generation != locked.connection_generation
            or locked.connection.status != MetaConnection.Status.CONNECTED
        ):
            return False
        current = job.since
        while current <= job.until:
            row = by_date.get(current)
            spend = row.spend if row else Decimal("0")
            impressions = row.impressions if row else 0
            link_clicks = row.link_clicks if row else 0
            MetaCampaignDaily.objects.update_or_create(
                campaign=campaign,
                date=current,
                definition_version=MetaCampaignDaily.DEFINITION_VERSION,
                defaults={
                    "spend": spend,
                    "impressions": impressions,
                    "link_clicks": link_clicks,
                    "field_availability": {"inline_link_clicks": link_clicks is not None},
                    "fetched_at": now,
                    "sync_job": locked,
                    "revision": revision,
                },
            )
            MetaSyncCoverage.objects.update_or_create(
                campaign=campaign,
                date=current,
                definition_version=MetaCampaignDaily.DEFINITION_VERSION,
                defaults={"fetched_at": now, "revision": revision},
            )
            current += timedelta(days=1)
        account.last_success_at = now
        account.save(update_fields=["last_success_at"])
    return True


def process_job(job_id, lease_token):
    job = MetaSyncJob.objects.select_related(
        "connection__ad_account", "campaign__ad_account"
    ).get(pk=job_id)
    try:
        client = (
            MetaClient(decrypt_secret(job.connection.access_token))
            if job.kind != MetaSyncJob.Kind.DELETE
            else MetaClient()
        )
        fingerprint = hashlib.sha256(
            json.dumps(
                {
                    "version": client.version,
                    "kind": job.kind,
                    "campaign": job.campaign.external_id if job.campaign else None,
                    "since": job.since.isoformat() if job.since else None,
                    "until": job.until.isoformat() if job.until else None,
                    "definition": MetaCampaignDaily.DEFINITION_VERSION,
                },
                sort_keys=True,
                separators=(",", ":"),
            ).encode()
        ).hexdigest()
        if job.kind == MetaSyncJob.Kind.METADATA:
            applied = _process_metadata(job, client)
        elif job.kind == MetaSyncJob.Kind.DAILY:
            applied = _process_daily(job, client)
        else:
            from .deletion import purge_connection

            purge_connection(job.connection_id)
            applied = True
        if not applied:
            return False
    except (MetaClientError, CredentialError) as exc:
        code = getattr(exc, "code", "META_CREDENTIAL_INVALID")
        if code in {"META_ACCESS_LOST", "META_CREDENTIAL_INVALID"}:
            MetaConnection.objects.filter(pk=job.connection_id).update(
                status=MetaConnection.Status.REAUTH_REQUIRED
            )
        retryable = getattr(exc, "retryable", False) and job.attempts < len(RETRY_DELAYS)
        delay_index = min(max(job.attempts - 1, 0), len(RETRY_DELAYS) - 1)
        MetaSyncJob.objects.filter(pk=job.id, lease_token=lease_token).update(
            status=MetaSyncJob.Status.RETRY if retryable else MetaSyncJob.Status.FAILED,
            next_run_at=timezone.now()
            + timedelta(seconds=RETRY_DELAYS[delay_index] + secrets.randbelow(30)),
            lease_token=None,
            lease_expires_at=None,
            error_code=code[:64],
        )
        return False
    MetaSyncJob.objects.filter(pk=job.id, lease_token=lease_token).update(
        status=MetaSyncJob.Status.SUCCEEDED,
        completed_at=timezone.now(),
        lease_token=None,
        lease_expires_at=None,
        error_code="",
        request_fingerprint=fingerprint,
    )
    return True
