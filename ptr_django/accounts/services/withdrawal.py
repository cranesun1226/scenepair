import hashlib
import json
import uuid
from datetime import timedelta

from django.contrib.auth import logout
from django.db import transaction
from django.utils import timezone

from accounts.models import (
    AccountJob,
    AccountProfile,
    AuditEvent,
    IdempotencyRecord,
    IdentityDeletionLock,
    ReauthProof,
    SocialIdentity,
)
from accounts.services.auth import digest, identity_hmac, session_digest
from growth.models import Experiment, Product

RETENTION_NOTICE_VERSION = "2026-09-11.v2"


class WithdrawalError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def withdrawal_preview(user):
    products = Product.objects.filter(advertiser__owner_user=user)
    running = Experiment.objects.filter(
        product__in=products, status=Experiment.Status.RUNNING
    ).count()
    return {
        "product_count": products.count(),
        "running_experiment_count": running,
        "can_withdraw": True,
        "blockers": [],
        "requires_ad_stop": running > 0,
        "retention_notice_version": RETENTION_NOTICE_VERSION,
    }


def consume_reauth_proof(request, purpose):
    raw = request.session.get(f"reauth_{purpose}")
    if not raw:
        raise WithdrawalError("REAUTH_REQUIRED")
    proof = (
        ReauthProof.objects.select_for_update()
        .filter(
            token_hash=digest(raw),
            user=request.user,
            purpose=purpose,
            session_hash=session_digest(request),
            used_at__isnull=True,
            expires_at__gt=timezone.now(),
        )
        .first()
    )
    if not proof or proof.auth_version != request.user.account_profile.auth_version:
        raise WithdrawalError("REAUTH_REQUIRED")
    return proof


def request_withdrawal(request, retention_notice_version, idempotency_key):
    if retention_notice_version != RETENTION_NOTICE_VERSION:
        raise WithdrawalError("RETENTION_NOTICE_CHANGED")
    now = timezone.now()
    with transaction.atomic():
        request_hash = hashlib.sha256(
            json.dumps(
                {"confirm": True, "retention_notice_version": retention_notice_version},
                sort_keys=True,
                separators=(",", ":"),
            ).encode()
        ).hexdigest()
        record, created = IdempotencyRecord.objects.get_or_create(
            user=request.user,
            operation="account_withdrawal",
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
                raise WithdrawalError("IDEMPOTENCY_CONFLICT")
            if record.response_status:
                return True
        profile = AccountProfile.objects.select_for_update().get(user=request.user)
        if profile.status not in {
            AccountProfile.Status.ACTIVE,
            AccountProfile.Status.SUSPENDED,
            AccountProfile.Status.REAUTH_REQUIRED,
        }:
            raise WithdrawalError("ACCOUNT_RESTRICTED")
        running = Experiment.objects.filter(
            product__advertiser__owner_user=request.user,
            status=Experiment.Status.RUNNING,
        )
        from meta_ads.services.deletion import request_user_deletion
        from seed_enrollment.services.orders import request_system_cancellations

        request_user_deletion(request.user)
        advertiser = getattr(request.user, "advertiser_account", None)
        if advertiser:
            request_system_cancellations(advertiser)
        proof = consume_reauth_proof(request, ReauthProof.Purpose.WITHDRAW)
        identity = SocialIdentity.objects.select_for_update().get(
            user=request.user, provider=SocialIdentity.Provider.KAKAO
        )
        generation = uuid.uuid4()
        AccountJob.objects.create(
            user=request.user,
            kind=AccountJob.Kind.UNLINK,
            generation=generation,
            next_run_at=now,
        )
        AccountJob.objects.create(
            user=request.user,
            kind=AccountJob.Kind.PURGE,
            generation=uuid.uuid4(),
            next_run_at=now + timedelta(hours=24),
        )
        if running.update(status=Experiment.Status.PAUSED):
            AccountJob.objects.create(
                user=request.user,
                kind=AccountJob.Kind.STOP_ADS,
                generation=uuid.uuid4(),
                next_run_at=now,
            )
        IdentityDeletionLock.objects.update_or_create(
            identity_hmac=identity_hmac(identity.provider_subject),
            defaults={
                "expires_at": now + timedelta(days=7),
                "deletion_job": generation,
            },
        )
        proof.used_at = now
        proof.save(update_fields=["used_at"])
        profile.status = AccountProfile.Status.WITHDRAWAL_PENDING
        profile.auth_version += 1
        profile.withdrawal_requested_at = now
        profile.withdrawal_cleanup_due_at = now + timedelta(hours=24)
        profile.withdrawal_reason = AccountProfile.WithdrawalReason.USER_REQUESTED
        profile.save(
            update_fields=[
                "status",
                "auth_version",
                "withdrawal_requested_at",
                "withdrawal_cleanup_due_at",
                "withdrawal_reason",
                "updated_at",
            ]
        )
        AuditEvent.objects.create(
            actor_user=request.user,
            target=profile.id,
            action="withdrawal_requested",
            result_code="accepted",
        )
        record.response_status = 202
        record.response_body = {"status": "WITHDRAWAL_PENDING"}
        record.save(update_fields=["response_status", "response_body"])
    logout(request)
    return False


def cancel_pending_signup(request):
    now = timezone.now()
    with transaction.atomic():
        profile = AccountProfile.objects.select_for_update().get(user=request.user)
        if profile.status != AccountProfile.Status.PENDING_SIGNUP:
            raise WithdrawalError("ACCOUNT_STATE_CHANGED")
        identity = SocialIdentity.objects.select_for_update().get(user=request.user)
        generation = uuid.uuid4()
        AccountJob.objects.create(
            user=request.user,
            kind=AccountJob.Kind.UNLINK,
            generation=generation,
            next_run_at=now,
        )
        AccountJob.objects.create(
            user=request.user,
            kind=AccountJob.Kind.PURGE,
            generation=uuid.uuid4(),
            next_run_at=now,
        )
        IdentityDeletionLock.objects.update_or_create(
            identity_hmac=identity_hmac(identity.provider_subject),
            defaults={"expires_at": now + timedelta(days=7), "deletion_job": generation},
        )
        profile.status = AccountProfile.Status.WITHDRAWAL_PENDING
        profile.auth_version += 1
        profile.withdrawal_requested_at = now
        profile.withdrawal_cleanup_due_at = now + timedelta(hours=24)
        profile.withdrawal_reason = AccountProfile.WithdrawalReason.SIGNUP_CANCELLED
        profile.save(
            update_fields=[
                "status",
                "auth_version",
                "withdrawal_requested_at",
                "withdrawal_cleanup_due_at",
                "withdrawal_reason",
                "updated_at",
            ]
        )
    logout(request)


def reconnect_account(request):
    with transaction.atomic():
        profile = AccountProfile.objects.select_for_update().get(user=request.user)
        if profile.status != AccountProfile.Status.REAUTH_REQUIRED:
            raise WithdrawalError("ACCOUNT_STATE_CHANGED")
        proof = consume_reauth_proof(request, ReauthProof.Purpose.RECONNECT)
        identity = SocialIdentity.objects.select_for_update().get(user=request.user)
        identity.unlinked_at = None
        identity.save(update_fields=["unlinked_at"])
        proof.used_at = timezone.now()
        proof.save(update_fields=["used_at"])
        profile.status = (
            AccountProfile.Status.SUSPENDED
            if profile.suspended_at
            else AccountProfile.Status.ACTIVE
        )
        profile.auth_version += 1
        profile.save(update_fields=["status", "auth_version", "updated_at"])
        request.session.cycle_key()
        request.session["auth_version"] = profile.auth_version
        request.session["authenticated_at"] = timezone.now().isoformat()
        request.session["last_seen_at"] = timezone.now().isoformat()
        request.session.set_expiry(600 if profile.suspended_at else 2_592_000)
        AuditEvent.objects.create(
            actor_user=request.user,
            target=profile.id,
            action="account_reconnected",
            result_code=profile.status,
        )
    return request.session.get("next_path", "/advertiser")


def restrict_from_unlink(identity, referrer_type):
    now = timezone.now()
    profile = AccountProfile.objects.select_for_update().get(user=identity.user)
    identity.unlinked_at = now
    identity.save(update_fields=["unlinked_at"])
    profile.auth_version += 1
    destructive = referrer_type in {"ACCOUNT_DELETE", "FORCED_ACCOUNT_DELETE"}
    if destructive or (
        referrer_type == "INCOMPLETE_SIGN_UP"
        and profile.status == AccountProfile.Status.PENDING_SIGNUP
    ):
        from meta_ads.services.deletion import request_user_deletion
        from seed_enrollment.services.orders import request_system_cancellations

        if destructive:
            request_user_deletion(identity.user)
            advertiser = getattr(identity.user, "advertiser_account", None)
            if advertiser:
                request_system_cancellations(advertiser)
        profile.status = AccountProfile.Status.WITHDRAWAL_PENDING
        profile.withdrawal_requested_at = now
        profile.withdrawal_cleanup_due_at = now + timedelta(hours=24)
        profile.withdrawal_reason = {
            "ACCOUNT_DELETE": AccountProfile.WithdrawalReason.KAKAO_ACCOUNT_DELETED,
            "FORCED_ACCOUNT_DELETE": (
                AccountProfile.WithdrawalReason.KAKAO_ACCOUNT_FORCED_DELETED
            ),
            "INCOMPLETE_SIGN_UP": (
                AccountProfile.WithdrawalReason.KAKAO_INCOMPLETE_SIGNUP
            ),
        }[referrer_type]
        pending_purge = AccountJob.objects.filter(
            user=identity.user,
            kind=AccountJob.Kind.PURGE,
            status__in=[
                AccountJob.Status.PENDING,
                AccountJob.Status.RUNNING,
                AccountJob.Status.FAILED,
            ],
        ).order_by("created_at").first()
        if not pending_purge:
            pending_purge = AccountJob.objects.create(
                user=identity.user,
                kind=AccountJob.Kind.PURGE,
                generation=uuid.uuid4(),
                next_run_at=now + timedelta(hours=24),
            )
        IdentityDeletionLock.objects.update_or_create(
            identity_hmac=identity_hmac(identity.provider_subject),
            defaults={
                "expires_at": now + timedelta(days=7),
                "deletion_job": pending_purge.generation,
            },
        )
    elif profile.status != AccountProfile.Status.SUSPENDED:
        profile.status = AccountProfile.Status.REAUTH_REQUIRED
    profile.save(
        update_fields=[
            "status",
            "auth_version",
            "withdrawal_requested_at",
            "withdrawal_cleanup_due_at",
            "withdrawal_reason",
            "updated_at",
        ]
    )
    running = Experiment.objects.filter(
        product__advertiser__owner_user=identity.user,
        status=Experiment.Status.RUNNING,
    )
    if running.update(status=Experiment.Status.PAUSED):
        AccountJob.objects.create(
            user=identity.user,
            kind=AccountJob.Kind.STOP_ADS,
            generation=uuid.uuid4(),
        )
    return profile.status
