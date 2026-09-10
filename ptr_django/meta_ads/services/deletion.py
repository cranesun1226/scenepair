import hashlib
import hmac
import json
import secrets
import uuid

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from growth.models import Visit
from meta_ads.models import (
    ExperimentMetaBinding,
    ExperimentVisitDaily,
    MetaAdAccount,
    MetaConnection,
    MetaDeletionRequest,
    MetaSyncJob,
)

from .crypto import base64url_decode, subject_digest


class DeletionError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def verify_signed_request(value):
    if not settings.META_APP_SECRET:
        raise DeletionError("META_NOT_CONFIGURED")
    try:
        encoded_signature, encoded_payload = value.split(".", 1)
        signature = base64url_decode(encoded_signature)
        payload_bytes = base64url_decode(encoded_payload)
        expected = hmac.new(
            settings.META_APP_SECRET.encode(), encoded_payload.encode(), hashlib.sha256
        ).digest()
        if not hmac.compare_digest(signature, expected):
            raise DeletionError("INVALID_SIGNATURE")
        payload = json.loads(payload_bytes)
    except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DeletionError("INVALID_SIGNED_REQUEST") from exc
    if str(payload.get("algorithm", "")).upper() != "HMAC-SHA256":
        raise DeletionError("INVALID_ALGORITHM")
    subject = str(payload.get("user_id", ""))
    if not subject.isdigit() or len(subject) > 64:
        raise DeletionError("INVALID_SUBJECT")
    return subject


def revoke_connection(connection, queue_delete=False):
    now = timezone.now()
    connection.status = MetaConnection.Status.DISCONNECTED
    connection.access_token = ""
    connection.meta_subject = ""
    connection.generation = uuid.uuid4()
    connection.disconnected_at = now
    connection.delete_after = now if queue_delete else connection.delete_after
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
    connection.jobs.exclude(kind=MetaSyncJob.Kind.DELETE).filter(
        status__in=[MetaSyncJob.Status.QUEUED, MetaSyncJob.Status.RETRY]
    ).update(status=MetaSyncJob.Status.CANCELLED, completed_at=now)
    if queue_delete:
        return MetaSyncJob.objects.get_or_create(
            dedupe_key=f"{connection.generation}:delete",
            defaults={
                "connection": connection,
                "kind": MetaSyncJob.Kind.DELETE,
                "connection_generation": connection.generation,
                "next_run_at": now,
            },
        )[0]
    return None


def deauthorize_subject(subject):
    with transaction.atomic():
        connection = MetaConnection.objects.select_for_update().filter(
            subject_hmac=subject_digest(subject)
        ).first()
        if connection:
            revoke_connection(connection)


def request_subject_deletion(subject):
    digest = subject_digest(subject)
    code = secrets.token_urlsafe(32)
    request_hash = hashlib.sha256(code.encode()).hexdigest()
    with transaction.atomic():
        deletion, created = MetaDeletionRequest.objects.get_or_create(
            subject_hmac=digest,
            status=MetaDeletionRequest.Status.PENDING,
            defaults={"confirmation_code_hash": request_hash},
        )
        if not created:
            # 재전송에도 새 공개 코드를 발급하되 같은 삭제 작업을 유지한다.
            deletion.confirmation_code_hash = request_hash
            deletion.save(update_fields=["confirmation_code_hash"])
        connection = MetaConnection.objects.select_for_update().filter(
            subject_hmac=digest
        ).first()
        if connection:
            revoke_connection(connection, queue_delete=True)
        else:
            deletion.status = MetaDeletionRequest.Status.COMPLETED
            deletion.completed_at = timezone.now()
            deletion.save(update_fields=["status", "completed_at"])
    return code


def request_user_deletion(user):
    with transaction.atomic():
        connection = MetaConnection.objects.select_for_update().filter(
            advertiser__owner_user=user
        ).first()
        if not connection:
            return
        MetaDeletionRequest.objects.get_or_create(
            subject_hmac=connection.subject_hmac,
            status=MetaDeletionRequest.Status.PENDING,
            defaults={"confirmation_code_hash": hashlib.sha256(uuid.uuid4().bytes).hexdigest()},
        )
        revoke_connection(connection, queue_delete=True)


def deletion_status(code):
    return MetaDeletionRequest.objects.filter(
        confirmation_code_hash=hashlib.sha256(code.encode()).hexdigest()
    ).first()


def purge_connection(connection_id):
    with transaction.atomic():
        connection = MetaConnection.objects.select_for_update().filter(pk=connection_id).first()
        if not connection:
            return
        digest = connection.subject_hmac
        bindings = ExperimentMetaBinding.objects.filter(
            campaign__ad_account__connection=connection
        )
        binding_ids = list(bindings.values_list("id", flat=True))
        experiment_ids = list(bindings.values_list("experiment_id", flat=True))
        Visit.objects.filter(meta_binding_id__in=binding_ids).update(
            meta_binding=None,
            traffic_source=Visit.TrafficSource.LEGACY_OR_OTHER,
        )
        ExperimentVisitDaily.objects.filter(
            experiment_id__in=experiment_ids,
            traffic_source=ExperimentVisitDaily.TrafficSource.META_LINK,
        ).delete()
        ExperimentMetaBinding.objects.filter(pk__in=binding_ids).delete()
        MetaAdAccount.objects.filter(connection=connection).delete()
        MetaDeletionRequest.objects.filter(
            subject_hmac=digest, status=MetaDeletionRequest.Status.PENDING
        ).update(status=MetaDeletionRequest.Status.COMPLETED, completed_at=timezone.now())
        connection.delete()
