import json
import uuid
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import (
    AccountJob,
    AccountProfile,
    AdvertiserAccount,
    ConsentAcceptance,
    ConsentDocument,
    IdentityDeletionLock,
    ReauthProof,
    SocialIdentity,
    UnlinkEvent,
)
from accounts.services.auth import digest
from accounts.services.jobs import cleanup_expired_records, process_job
from growth.models import Experiment, Product


@override_settings(
    KAKAO_APP_ID="12345",
    KAKAO_ADMIN_KEY="admin-key",
)
class AccountLifecycleTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("advertiser")
        self.profile = AccountProfile.objects.create(
            user=self.user,
            status=AccountProfile.Status.ACTIVE,
            display_name="광고주",
            signup_completed_at=timezone.now(),
        )
        self.account = AdvertiserAccount.objects.create(owner_user=self.user)
        self.identity = SocialIdentity.objects.create(
            user=self.user,
            provider_app_id="12345",
            provider_subject="987654321",
        )
        for document in ConsentDocument.objects.all():
            ConsentAcceptance.objects.create(
                user=self.user,
                document=document,
                source=ConsentAcceptance.Source.SIGNUP,
            )
        self.client = APIClient(enforce_csrf_checks=True)

    def login(self):
        self.client.force_login(self.user)
        session = self.client.session
        session["auth_version"] = self.profile.auth_version
        session["authenticated_at"] = timezone.now().isoformat()
        session["last_seen_at"] = timezone.now().isoformat()
        session.save()
        return self.client.get("/api/auth/csrf/").data["csrf_token"]

    def test_unlink_webhook_restricts_account_and_pauses_experiment(self):
        product = Product.objects.create(
            url="https://example.com",
            advertiser=self.account,
            status=Product.Status.SELECTED,
        )
        experiment = Experiment.objects.create(
            product=product,
            name="진행 광고",
            status=Experiment.Status.RUNNING,
            hypothesis="가설",
        )
        response = self.client.post(
            "/api/webhooks/kakao/unlink/",
            {"app_id": "12345", "user_id": "987654321", "referrer_type": "UNLINK_FROM_APPS"},
            format="multipart",
            HTTP_AUTHORIZATION="KakaoAK admin-key",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.profile.refresh_from_db()
        self.identity.refresh_from_db()
        experiment.refresh_from_db()
        self.assertEqual(self.profile.status, AccountProfile.Status.REAUTH_REQUIRED)
        self.assertIsNotNone(self.identity.unlinked_at)
        self.assertEqual(experiment.status, Experiment.Status.PAUSED)
        self.assertTrue(AccountJob.objects.filter(kind=AccountJob.Kind.STOP_ADS).exists())
        event = UnlinkEvent.objects.get()
        self.assertNotEqual(event.subject, "987654321")

    def test_kakao_account_delete_starts_withdrawal_and_identity_lock(self):
        response = self.client.post(
            "/api/webhooks/kakao/unlink/",
            {
                "app_id": "12345",
                "user_id": "987654321",
                "referrer_type": "ACCOUNT_DELETE",
            },
            format="multipart",
            HTTP_AUTHORIZATION="KakaoAK admin-key",
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.status, AccountProfile.Status.WITHDRAWAL_PENDING)
        self.assertEqual(
            self.profile.withdrawal_reason,
            AccountProfile.WithdrawalReason.KAKAO_ACCOUNT_DELETED,
        )
        self.assertIsNotNone(self.profile.withdrawal_cleanup_due_at)
        purge = AccountJob.objects.get(kind=AccountJob.Kind.PURGE)
        lock = IdentityDeletionLock.objects.get()
        self.assertEqual(lock.deletion_job, purge.generation)

    def test_unlink_webhook_rejects_bad_key_and_app(self):
        payload = {"app_id": "12345", "user_id": "987654321", "referrer_type": "UNLINK_FROM_APPS"}
        self.assertEqual(
            self.client.post("/api/webhooks/kakao/unlink/", payload, format="multipart").status_code,
            401,
        )
        payload["app_id"] = "other"
        self.assertEqual(
            self.client.post(
                "/api/webhooks/kakao/unlink/",
                payload,
                format="multipart",
                HTTP_AUTHORIZATION="KakaoAK admin-key",
            ).status_code,
            403,
        )

    def test_withdrawal_requires_reauth_then_worker_purges(self):
        csrf = self.login()
        product = Product.objects.create(
            url="https://private.example/path",
            name="개인 제품",
            description="개인 메모",
            advertiser=self.account,
            receipt_enabled=False,
        )
        preview = self.client.get("/api/account/withdrawal-preview/")
        self.assertTrue(preview.data["can_withdraw"])
        session = self.client.session
        raw_proof = "withdraw-proof"
        ReauthProof.objects.create(
            token_hash=digest(raw_proof),
            user=self.user,
            session_hash=digest(session.session_key),
            purpose=ReauthProof.Purpose.WITHDRAW,
            authenticated_at=timezone.now(),
            oauth_started_at=timezone.now(),
            auth_version=self.profile.auth_version,
            expires_at=timezone.now() + timedelta(minutes=5),
        )
        session["reauth_withdraw"] = raw_proof
        session.save()
        response = self.client.post(
            "/api/account/withdraw/",
            data=json.dumps(
                {"confirm": True, "retention_notice_version": "2026-09-11.v2"}
            ),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=csrf,
            HTTP_ORIGIN="http://localhost:3100",
            HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
        )
        self.assertEqual(response.status_code, 202, response.data)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.status, AccountProfile.Status.WITHDRAWAL_PENDING)
        self.assertEqual(
            self.profile.withdrawal_reason,
            AccountProfile.WithdrawalReason.USER_REQUESTED,
        )
        self.assertIsNotNone(self.profile.withdrawal_cleanup_due_at)
        self.assertTrue(IdentityDeletionLock.objects.exists())

        unlink = AccountJob.objects.get(kind=AccountJob.Kind.UNLINK)
        with patch("accounts.services.jobs.KakaoClient.unlink", return_value=True):
            self.assertTrue(process_job(unlink.id))
        purge = AccountJob.objects.get(kind=AccountJob.Kind.PURGE)
        self.assertTrue(process_job(purge.id))
        self.profile.refresh_from_db()
        product.refresh_from_db()
        self.assertEqual(self.profile.status, AccountProfile.Status.DELETED)
        self.assertEqual(self.profile.display_name, "")
        self.assertTrue(product.url.startswith("https://deleted.invalid/"))
        self.assertFalse(get_user_model().objects.get(pk=self.user.pk).is_active)
        self.assertFalse(SocialIdentity.objects.filter(user=self.user).exists())

    def test_running_experiment_does_not_block_withdrawal(self):
        product = Product.objects.create(
            url="https://example.com", advertiser=self.account, status=Product.Status.SELECTED
        )
        experiment = Experiment.objects.create(
            product=product,
            name="진행 중",
            status=Experiment.Status.RUNNING,
            hypothesis="가설",
        )
        csrf = self.login()
        preview = self.client.get("/api/account/withdrawal-preview/")
        self.assertTrue(preview.data["can_withdraw"])
        self.assertTrue(preview.data["requires_ad_stop"])
        session = self.client.session
        raw_proof = "running-withdraw-proof"
        ReauthProof.objects.create(
            token_hash=digest(raw_proof),
            user=self.user,
            session_hash=digest(session.session_key),
            purpose=ReauthProof.Purpose.WITHDRAW,
            authenticated_at=timezone.now(),
            oauth_started_at=timezone.now(),
            auth_version=self.profile.auth_version,
            expires_at=timezone.now() + timedelta(minutes=5),
        )
        session["reauth_withdraw"] = raw_proof
        session.save()

        response = self.client.post(
            "/api/account/withdraw/",
            data=json.dumps(
                {"confirm": True, "retention_notice_version": "2026-09-11.v2"}
            ),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=csrf,
            HTTP_ORIGIN="http://localhost:3100",
            HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
        )

        self.assertEqual(response.status_code, 202, response.data)
        experiment.refresh_from_db()
        self.assertEqual(experiment.status, Experiment.Status.PAUSED)
        self.assertTrue(AccountJob.objects.filter(kind=AccountJob.Kind.STOP_ADS).exists())

    def test_stale_incomplete_accounts_are_scheduled_for_unlink_and_purge(self):
        for index, account_status in enumerate(
            [
                AccountProfile.Status.PENDING_SIGNUP,
                AccountProfile.Status.REAUTH_REQUIRED,
            ],
            start=1,
        ):
            user = get_user_model().objects.create_user(f"stale-{index}")
            AccountProfile.objects.create(
                user=user,
                status=account_status,
                last_authenticated_at=timezone.now() - timedelta(days=31),
            )
            SocialIdentity.objects.create(
                user=user,
                provider_app_id="12345",
                provider_subject=f"stale-subject-{index}",
            )

        cleanup_expired_records()

        for profile in AccountProfile.objects.filter(user__username__startswith="stale-"):
            self.assertEqual(profile.status, AccountProfile.Status.WITHDRAWAL_PENDING)
            self.assertTrue(
                AccountJob.objects.filter(
                    user=profile.user, kind=AccountJob.Kind.UNLINK
                ).exists()
            )
            self.assertTrue(
                AccountJob.objects.filter(
                    user=profile.user, kind=AccountJob.Kind.PURGE
                ).exists()
            )
            expected_reason = (
                AccountProfile.WithdrawalReason.SIGNUP_EXPIRED
                if profile.user.username == "stale-1"
                else AccountProfile.WithdrawalReason.RECONNECT_EXPIRED
            )
            self.assertEqual(profile.withdrawal_reason, expected_reason)
            self.assertIsNotNone(profile.withdrawal_cleanup_due_at)
        self.assertEqual(IdentityDeletionLock.objects.count(), 2)
