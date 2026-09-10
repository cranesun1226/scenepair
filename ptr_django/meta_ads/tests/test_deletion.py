import base64
import hashlib
import hmac
import json
from urllib.parse import urlsplit

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from accounts.models import AccountProfile, AdvertiserAccount
from meta_ads.models import MetaConnection, MetaDeletionRequest, MetaSyncJob
from meta_ads.services.crypto import subject_digest
from meta_ads.services.sync import lease_due_job, process_job


def encode(value):
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode()


def signed_request(subject, secret="meta-secret"):
    payload = encode(json.dumps({"algorithm": "HMAC-SHA256", "user_id": subject}).encode())
    signature = encode(hmac.new(secret.encode(), payload.encode(), hashlib.sha256).digest())
    return f"{signature}.{payload}"


@override_settings(META_APP_SECRET="meta-secret", META_SUBJECT_HMAC_KEY="subject-key")
class MetaDeletionTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user("deletion-owner")
        AccountProfile.objects.create(user=user, status=AccountProfile.Status.ACTIVE)
        advertiser = AdvertiserAccount.objects.create(owner_user=user)
        self.connection = MetaConnection.objects.create(
            advertiser=advertiser,
            subject_hmac=subject_digest("12345"),
            access_token="encrypted-token",
            meta_subject="encrypted-subject",
        )
        self.client = APIClient()

    def test_forged_deletion_callback_is_rejected(self):
        response = self.client.post(
            "/api/integrations/meta/data-deletion/",
            {"signed_request": signed_request("12345", "wrong-secret")},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.connection.refresh_from_db()
        self.assertEqual(self.connection.status, MetaConnection.Status.CONNECTED)

    def test_valid_deletion_revokes_token_before_worker_purges(self):
        response = self.client.post(
            "/api/integrations/meta/data-deletion/",
            {"signed_request": signed_request("12345")},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.connection.refresh_from_db()
        self.assertEqual(self.connection.status, MetaConnection.Status.DISCONNECTED)
        self.assertEqual(self.connection.access_token, "")
        job = MetaSyncJob.objects.get(kind=MetaSyncJob.Kind.DELETE)
        self.assertEqual(job.status, MetaSyncJob.Status.QUEUED)

        leased = lease_due_job()
        self.assertIsNotNone(leased)
        self.assertTrue(process_job(*leased))
        self.assertFalse(MetaConnection.objects.filter(pk=self.connection.pk).exists())
        deletion = MetaDeletionRequest.objects.get()
        self.assertEqual(deletion.status, MetaDeletionRequest.Status.COMPLETED)
        code = urlsplit(response.data["url"]).path.rsplit("/", 1)[-1]
        status_response = self.client.get(f"/api/integrations/meta/data-deletion/{code}/")
        self.assertEqual(status_response.status_code, 200)
        self.assertEqual(status_response.data["status"], MetaDeletionRequest.Status.COMPLETED)
