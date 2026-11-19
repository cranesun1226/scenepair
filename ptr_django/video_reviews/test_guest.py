import json
import tempfile
import uuid
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from accounts.entry import fingerprint
from accounts.models import EntryLimit

from .guest import COOKIE
from .models import VideoReview


@override_settings(
    PUBLIC_BETA_ENABLED=True,
    VIDEO_REVIEW_ENABLED=True,
    VIDEO_REVIEW_OPENAI_API_KEY="synthetic",
    INFLUENCER_SITE_URL="http://localhost:3000",
    ADVERTISER_SITE_URL="http://localhost:3200",
)
class GuestReviewTests(TestCase):
    base = "/api/matching/video-reviews/"

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.settings_override = override_settings(VIDEO_REVIEW_ROOT=self.temp.name)
        self.settings_override.enable()
        self.addCleanup(self.settings_override.disable)
        self.client, self.token = self.browser()

    def browser(self, ip="127.0.0.1"):
        client = Client(enforce_csrf_checks=True, HTTP_HOST="localhost:3000", REMOTE_ADDR=ip)
        response = client.get(self.base)
        self.assertEqual(response.status_code, 200, response.content)
        return client, response.json()["csrf_token"]

    def upload(self, client=None, token=None, key=None):
        return (client or self.client).post(
            self.base,
            {
                "client_key": str(key or uuid.uuid4()),
                "guideline": SimpleUploadedFile("brief.txt", b"Show product name"),
                "video": SimpleUploadedFile("draft.mp4", b"\x00\x00\x00\x18ftypmp42" + b"0" * 20),
            },
            HTTP_X_CSRFTOKEN=token or self.token,
        )

    def test_guest_can_download_editor_exports(self):
        self.assertEqual(self.upload().status_code, 201)
        row = VideoReview.objects.get()
        row.status, row.duration = "COMPLETED", 10.0
        row.media = {"fps": "30/1", "variable": False}
        row.result = {"checklist": [], "checks": []}
        row.save()
        for kind in ("csv", "fcpxml", "transcript-srt"):
            with self.subTest(kind=kind):
                response = self.client.get(f"{self.base}{row.pk}/exports/{kind}/")
                self.assertEqual(response.status_code, 200, response.content)
        self.assertNotEqual(self.client.get(f"{self.base}{row.pk}/exports/../").status_code, 200)

    def test_guest_upload_resume_files_idempotency_and_delete_without_checkbox(self):
        key = uuid.uuid4()
        response = self.upload(key=key)
        self.assertEqual(response.status_code, 201, response.content)
        row = VideoReview.objects.get()
        self.assertIsNone(row.owner_id)
        self.assertIsNotNone(row.guest_key)
        self.assertEqual(self.upload(key=key).status_code, 200)
        self.assertEqual(EntryLimit.objects.get(key=fingerprint("guest-review:global")).count, 1)
        self.assertEqual(len(self.client.get(self.base).json()["reviews"]), 1)
        for suffix in ("", "files/video/", "files/guideline/", "files/captions/"):
            response = self.client.get(f"{self.base}{row.pk}/{suffix}")
            self.assertEqual(response.status_code, 200)
        response = self.client.post(
            f"{self.base}{row.pk}/",
            json.dumps({"action": "delete"}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=self.token,
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(VideoReview.objects.exists())

    def test_other_browser_cannot_read_modify_or_download_even_with_known_id(self):
        row_id = self.upload().json()["review"]["id"]
        other, token = self.browser()
        self.assertEqual(other.get(self.base).json()["reviews"], [])
        for suffix in ("", "files/video/", "files/guideline/", "files/captions/", "files/frame-0/"):
            self.assertEqual(other.get(f"{self.base}{row_id}/{suffix}").status_code, 404)
        self.assertEqual(
            other.post(
                f"{self.base}{row_id}/",
                json.dumps({"action": "delete"}),
                content_type="application/json",
                HTTP_X_CSRFTOKEN=token,
            ).status_code,
            404,
        )
        self.assertEqual(VideoReview.objects.count(), 1)

    def test_existing_member_data_is_not_exposed_and_incomplete_signup_can_use_guest_review(self):
        row_id = self.upload().json()["review"]["id"]
        user = get_user_model().objects.create_user(username="synthetic-review-member")
        VideoReview.objects.filter(pk=row_id).update(owner=user, guest_key=None)
        self.client.force_login(user)
        self.assertEqual(self.client.get(self.base).json()["reviews"], [])
        self.assertEqual(self.client.get(f"{self.base}{row_id}/").status_code, 404)
        self.assertEqual(self.upload().status_code, 201)

    def test_csrf_tampered_cookie_wrong_host_and_disabled_flag(self):
        self.assertEqual(self.upload(token="invalid").status_code, 403)
        self.client.cookies[COOKIE] = "forged"
        self.assertEqual(self.upload().status_code, 403)
        self.assertEqual(Client(HTTP_HOST="localhost:3200").get(self.base).status_code, 404)
        self.assertEqual(
            Client(HTTP_HOST="localhost:3200").get("/api/business/video-reviews/").status_code, 403
        )
        with override_settings(PUBLIC_BETA_ENABLED=False):
            self.assertEqual(self.client.get(self.base).status_code, 401)
        self.assertFalse(VideoReview.objects.exists())

    def test_expired_review_and_lost_cookie_do_not_recover_by_id(self):
        row_id = self.upload().json()["review"]["id"]
        VideoReview.objects.filter(pk=row_id).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )
        self.assertEqual(self.client.get(f"{self.base}{row_id}/").status_code, 404)
        self.assertEqual(self.client.get(self.base).json()["reviews"], [])
        del self.client.cookies[COOKIE]
        self.assertEqual(self.client.get(f"{self.base}{row_id}/").status_code, 403)

    def test_budget_survives_deleted_jobs_and_reset_cookie(self):
        for _ in range(3):
            self.assertEqual(self.upload().status_code, 201)
        VideoReview.objects.all().delete()
        self.assertEqual(self.upload().status_code, 429)
        other, token = self.browser()
        for _ in range(2):
            self.assertEqual(self.upload(other, token).status_code, 201)
        self.assertEqual(self.upload(other, token).status_code, 429)
        EntryLimit.objects.filter(key=fingerprint("guest-review:global")).update(count=30)
        third, token = self.browser("192.0.2.55")
        self.assertEqual(self.upload(third, token).status_code, 429)

    def test_processing_retry_and_segment_confirmation_use_guest_ownership(self):
        row_id = self.upload().json()["review"]["id"]
        row = VideoReview.objects.get(pk=row_id)
        row.duration = 10
        row.requirements = [{"id": "R1", "requirement": "제품명"}]
        row.status = "AWAITING_SEGMENT"
        row.save()
        path = f"{self.base}{row_id}/"
        response = self.client.post(
            path,
            json.dumps({"action": "confirm_segments", "segments": [{"start": 1, "end": 5}]}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=self.token,
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["review"]["status"], "QUEUED_REVIEW")
        row.refresh_from_db()
        row.status = "REVIEWING"
        row.save()
        response = self.client.post(
            path,
            json.dumps({"action": "delete"}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=self.token,
        )
        self.assertEqual(response.status_code, 409)
        row.status, row.error_code = "FAILED", "WORKER_RESTARTED"
        row.save()
        response = self.client.post(
            path,
            json.dumps({"action": "retry"}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=self.token,
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["review"]["attempts"], 0)
