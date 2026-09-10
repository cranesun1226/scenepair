import secrets
import uuid
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from accounts.services.auth import session_digest
from meta_ads.models import MetaConnection, MetaOAuthAttempt

from .client import MetaClient
from .crypto import encrypt_secret, state_digest, subject_digest


class OAuthError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def start_oauth(request, advertiser, intent):
    connection = MetaConnection.objects.filter(advertiser=advertiser).first()
    if intent == MetaOAuthAttempt.Intent.RECONNECT and not connection:
        raise OAuthError("META_CONNECTION_NOT_FOUND")
    state = secrets.token_urlsafe(48)
    MetaOAuthAttempt.objects.create(
        advertiser=advertiser,
        user=request.user,
        session_hash=session_digest(request),
        state_hash=state_digest(state),
        intent=intent,
        expected_generation=connection.generation if connection else None,
        expires_at=timezone.now() + timedelta(minutes=10),
    )
    return MetaClient().authorization_url(state, intent)


def complete_oauth(request, state, code):
    if not state or not code:
        raise OAuthError("META_OAUTH_CANCELLED")
    with transaction.atomic():
        attempt = (
            MetaOAuthAttempt.objects.select_for_update()
            .select_related("advertiser", "user")
            .filter(state_hash=state_digest(state))
            .first()
        )
        if (
            not attempt
            or attempt.consumed_at
            or attempt.expires_at <= timezone.now()
            or attempt.user_id != request.user.id
            or attempt.session_hash != session_digest(request)
        ):
            raise OAuthError("META_OAUTH_STATE_INVALID")
        attempt.consumed_at = timezone.now()
        attempt.save(update_fields=["consumed_at"])
        expected_generation = attempt.expected_generation
        advertiser_id = attempt.advertiser_id

    token = MetaClient().exchange_code(code)
    required_scopes = (
        {"ads_read", "ads_management"}
        if attempt.intent == MetaOAuthAttempt.Intent.UPGRADE_PUBLISH
        else {"ads_read"}
    )
    token_data = MetaClient().validate_token(token, required_scopes=required_scopes)
    encrypted_subject, key_version = encrypt_secret(token_data["subject"])
    encrypted_token, _ = encrypt_secret(token)
    digest = subject_digest(token_data["subject"])
    try:
        with transaction.atomic():
            connection = MetaConnection.objects.select_for_update().filter(
                advertiser_id=advertiser_id
            ).first()
            if connection and expected_generation and connection.generation != expected_generation:
                raise OAuthError("META_CONNECTION_CHANGED")
            if connection and connection.subject_hmac and connection.subject_hmac != digest:
                raise OAuthError("META_IDENTITY_MISMATCH")
            defaults = {
                "meta_subject": encrypted_subject,
                "subject_hmac": digest,
                "access_token": encrypted_token,
                "encryption_key_version": key_version,
                "granted_scopes": token_data["scopes"],
                "expires_at": token_data["expires_at"],
                "data_access_expires_at": token_data["data_access_expires_at"],
                "status": MetaConnection.Status.CONNECTED,
                "generation": uuid.uuid4(),
                "disconnected_at": None,
                "delete_after": None,
                "last_validated_at": timezone.now(),
            }
            connection, _ = MetaConnection.objects.update_or_create(
                advertiser_id=advertiser_id, defaults=defaults
            )
    except IntegrityError as exc:
        raise OAuthError("META_IDENTITY_MISMATCH") from exc
    return connection
