import hashlib
import json
import uuid
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from accounts.models import IdempotencyRecord
from meta_ads.models import MetaAdAccount, MetaConnection, MetaSyncJob

from .client import MetaClient
from .crypto import decrypt_secret


class ConnectionError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def connection_token(connection):
    if connection.status != MetaConnection.Status.CONNECTED or not connection.access_token:
        raise ConnectionError("META_REAUTH_REQUIRED")
    return decrypt_secret(connection.access_token)


def select_ad_account(user, advertiser, external_id, idempotency_key):
    connection = MetaConnection.objects.filter(
        advertiser=advertiser, status=MetaConnection.Status.CONNECTED
    ).first()
    if not connection:
        raise ConnectionError("META_REAUTH_REQUIRED")
    canonical = json.dumps({"external_id": external_id}, sort_keys=True, separators=(",", ":"))
    request_hash = hashlib.sha256(canonical.encode()).hexdigest()
    token = connection_token(connection)
    account_data = MetaClient(token).get_ad_account(external_id)
    if account_data.currency != "KRW" or account_data.timezone_name != "Asia/Seoul":
        raise ConnectionError("UNSUPPORTED_AD_ACCOUNT")
    now = timezone.now()
    with transaction.atomic():
        record, created = IdempotencyRecord.objects.get_or_create(
            user=user,
            operation="meta_account_select",
            key=idempotency_key,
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
                raise ConnectionError("IDEMPOTENCY_CONFLICT")
            if record.response_status:
                return MetaAdAccount.objects.get(pk=record.response_body["id"]), False
        locked = MetaConnection.objects.select_for_update().get(pk=connection.pk)
        if locked.generation != connection.generation or locked.status != MetaConnection.Status.CONNECTED:
            raise ConnectionError("META_CONNECTION_CHANGED")
        existing = MetaAdAccount.objects.filter(connection=locked).first()
        if existing and existing.external_id != account_data.external_id:
            raise ConnectionError("AD_ACCOUNT_CHANGE_NOT_ALLOWED")
        try:
            account, selected = MetaAdAccount.objects.update_or_create(
                connection=locked,
                defaults={
                    "external_id": account_data.external_id,
                    "name": account_data.name,
                    "currency": account_data.currency,
                    "timezone_name": account_data.timezone_name,
                    "account_status": account_data.account_status,
                },
            )
        except IntegrityError as exc:
            raise ConnectionError("AD_ACCOUNT_ALREADY_LINKED") from exc
        MetaSyncJob.objects.get_or_create(
            dedupe_key=f"{locked.generation}:metadata:{account.id}:initial",
            defaults={
                "connection": locked,
                "kind": MetaSyncJob.Kind.METADATA,
                "connection_generation": locked.generation,
                "next_run_at": now,
            },
        )
        record.response_status = 201 if selected else 200
        record.response_body = {"id": str(account.id)}
        record.save(update_fields=["response_status", "response_body"])
    return account, selected


def disconnect(advertiser):
    now = timezone.now()
    with transaction.atomic():
        connection = MetaConnection.objects.select_for_update().filter(
            advertiser=advertiser
        ).first()
        if not connection or connection.status == MetaConnection.Status.DISCONNECTED:
            return
        connection.status = MetaConnection.Status.DISCONNECTED
        connection.access_token = ""
        connection.meta_subject = ""
        connection.generation = uuid.uuid4()
        connection.disconnected_at = now
        connection.delete_after = now + timedelta(days=30)
        connection.save(
            update_fields=[
                "status",
                "access_token",
                "meta_subject",
                "generation",
                "disconnected_at",
                "delete_after",
            ]
        )
        connection.jobs.filter(
            status__in=[MetaSyncJob.Status.QUEUED, MetaSyncJob.Status.RETRY]
        ).update(status=MetaSyncJob.Status.CANCELLED, completed_at=now)
