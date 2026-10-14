"""외부 호출 없이 OAuth 경계·소유권·동기화 복구와 삭제를 검증한다."""

import base64
import io
import json
import logging
import threading
import uuid
from contextlib import ExitStack
from datetime import timedelta
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

import requests
from django.contrib.auth import get_user_model
from django.db import IntegrityError, close_old_connections, transaction
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from compliance.test_factories import member

from . import google, sync
from .models import (
    Channel,
    CreatorProfile,
    MetricSnapshot,
    OAuthAttempt,
    OAuthGrant,
    PendingConnection,
    SyncJob,
    Video,
)
from .services import connect_channels, enqueue, remove_channel, verified_channels

TEST_KEY = base64.urlsafe_b64encode(b"test" * 8).decode()
ITEM = {
    "id": "channel-example",
    "snippet": {"title": "검증용 채널"},
    "statistics": {"viewCount": "1200", "videoCount": "2", "hiddenSubscriberCount": True},
    "contentDetails": {"relatedPlaylists": {"uploads": "uploads-example"}},
}
TOKENS = {
    "access_token": "synthetic-access",
    "refresh_token": "synthetic-refresh",
    "expires_in": 3600,
    "scope": " ".join(google.SCOPES),
}


@override_settings(
    GOOGLE_CLIENT_ID="synthetic-client",
    GOOGLE_CLIENT_SECRET="synthetic-secret",
    YOUTUBE_TOKEN_ENCRYPTION_KEY=TEST_KEY,
    INFLUENCER_SITE_URL="http://localhost:3100",
    PUBLIC_SITE_URL="http://localhost:3000",
    ADVERTISER_SITE_URL="http://localhost:3200",
)
class CreatorTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="creator-example")
        member(self.user)
        CreatorProfile.objects.create(user=self.user, consented_at=timezone.now())
        self.client = Client(HTTP_HOST="localhost:3100")

    def connect(self, user=None, subject="subject-example", item=None):
        connect_channels(user or self.user, TOKENS, {"sub": subject}, [item or ITEM])
        return Channel.objects.get(youtube_id=(item or ITEM)["id"])

    def begin(self, **extra):
        self.client.force_login(self.user)
        from compliance.test_factories import youtube_payload

        response = self.client.post("/api/auth/youtube/start/", {**youtube_payload(), **extra})
        self.assertEqual(response.status_code, 302)
        params = parse_qs(urlsplit(response.url).query)
        return params

    def finish(self, state):
        with (
            patch(
                "creators.views.google.exchange_code",
                return_value=(TOKENS, {"sub": "login-subject", "name": "검증 사용자"}),
            ),
            patch("creators.views.verified_channels", return_value=[ITEM]),
        ):
            return self.client.get(
                "/api/auth/google/callback/", {"state": state, "code": "synthetic-code"}
            )

    def test_youtube_connection_keeps_existing_account(self):
        params = self.begin()
        self.assertEqual(params["code_challenge_method"], ["S256"])
        self.assertEqual(
            params["redirect_uri"], ["http://localhost:3100/api/auth/google/callback/"]
        )
        self.assertEqual(set(params["scope"][0].split()), set(google.SCOPES))
        result = self.finish(params["state"][0])
        self.assertTrue(result.url.endswith("/connect"))
        self.assertEqual(self.client.session["_auth_user_id"], str(self.user.pk))
        pending = PendingConnection.objects.get(user=self.user)
        self.assertNotIn("synthetic-access", pending.payload_encrypted)
        self.assertNotIn(
            "id_token", json.loads(google.decrypt(pending.payload_encrypted))["tokens"]
        )
        self.finish(self.begin()["state"][0])
        self.assertEqual(get_user_model().objects.count(), 1)

    def test_json_youtube_start_keeps_pkce_and_browser_bound_callback(self):
        from compliance.test_factories import youtube_payload

        self.client.force_login(self.user)
        response = self.client.post(
            "/api/auth/youtube/start/", youtube_payload(), HTTP_ACCEPT="application/json"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Cache-Control"], "private, no-store")
        url = response.json()["authorization_url"]
        self.assertEqual(urlsplit(url).netloc, "accounts.google.com")
        params = parse_qs(urlsplit(url).query)
        self.assertEqual(params["code_challenge_method"], ["S256"])
        self.assertEqual(set(params["scope"][0].split()), set(google.SCOPES))
        self.assertEqual(self.finish(params["state"][0]).status_code, 302)
        self.assertTrue(PendingConnection.objects.filter(user=self.user).exists())

    def test_json_youtube_start_rejects_missing_legal_without_creating_attempt(self):
        from compliance.models import LegalAcceptance
        from compliance.test_factories import youtube_payload

        self.client.force_login(self.user)
        LegalAcceptance.objects.filter(user=self.user, document="terms").delete()
        response = self.client.post(
            "/api/auth/youtube/start/", youtube_payload(), HTTP_ACCEPT="application/json"
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["error"], "SIGNUP_REQUIRED")
        self.assertFalse(OAuthAttempt.objects.exists())

    def test_videos_list_is_capped(self):
        channel = self.connect()
        self.client.force_login(self.user)
        Video.objects.bulk_create(
            Video(channel=channel, youtube_id=f"video-{i}", fetched_at=timezone.now())
            for i in range(60)
        )
        payload = self.client.get(f"/api/channels/{channel.pk}/videos/").json()
        self.assertEqual(len(payload["videos"]), 50)
        self.assertTrue(payload["has_more"])

    def test_videos_before_cursor_continues_in_publish_order(self):
        channel = self.connect()
        self.client.force_login(self.user)
        Video.objects.bulk_create(
            Video(
                channel=channel,
                youtube_id=f"video-{i:03d}",
                fetched_at=timezone.now(),
                metadata={
                    "title": f"영상 {i}",
                    "published_at": f"2026-01-{(i % 28) + 1:02d}T00:00:00Z",
                },
            )
            for i in range(55)
        )
        path = f"/api/channels/{channel.pk}/videos/"
        first = self.client.get(path).json()
        self.assertEqual(len(first["videos"]), 50)
        self.assertTrue(first["has_more"])
        published = [video["published_at"] for video in first["videos"]]
        self.assertEqual(published, sorted(published, reverse=True))
        anchor = first["videos"][-1]["youtube_id"]
        second = self.client.get(path + f"?before={anchor}").json()
        self.assertEqual(len(second["videos"]), 5)
        self.assertFalse(second["has_more"])
        seen = [video["youtube_id"] for video in first["videos"]]
        rest = [video["youtube_id"] for video in second["videos"]]
        self.assertEqual(len(set(seen) & set(rest)), 0)
        self.assertEqual(len(set(seen) | set(rest)), 55)
        self.assertEqual(self.client.get(path + "?before=unknown-video").status_code, 400)

    def test_google_cannot_create_account(self):
        self.assertEqual(
            self.client.post("/api/auth/google/start/", {"consent": "yes"}).status_code, 404
        )
        self.assertEqual(
            self.client.post("/api/auth/youtube/start/", {"consent": "yes"}).status_code, 401
        )
        self.client.force_login(self.user)
        self.assertEqual(
            self.client.post(
                "/api/auth/youtube/start/", {"mode": "login", "consent": "yes"}
            ).status_code,
            400,
        )

    def test_me_reports_verification_and_gates_console_reads(self):
        self.client.force_login(self.user)
        me = self.client.get("/api/auth/me/").json()
        self.assertFalse(me["verified"])
        self.assertEqual(me["verified_channel_count"], 0)
        channel = self.connect()
        me = self.client.get("/api/auth/me/").json()
        self.assertTrue(me["verified"])
        self.assertEqual(me["verified_channel_count"], 1)
        self.assertEqual(
            self.client.get(f"/api/channels/{channel.pk}/dashboard/?period=28").status_code,
            200,
        )
        channel.status = "PAUSED"
        channel.save()
        self.assertFalse(self.client.get("/api/auth/me/").json()["verified"])
        gated = self.client.get(f"/api/channels/{channel.pk}/dashboard/?period=28")
        self.assertEqual(gated.status_code, 403)
        self.assertEqual(gated.json()["error"], "VERIFICATION_REQUIRED")
        self.assertEqual(self.client.get(f"/api/channels/{channel.pk}/videos/").status_code, 403)
        self.assertEqual(
            self.client.get(f"/api/channels/{channel.pk}/sync/status/").status_code, 403
        )
        # 채널 목록·연결 흐름은 인증 유도를 위해 미인증에도 연다.
        self.assertEqual(self.client.get("/api/channels/").status_code, 200)

    def test_callback_state_replay_and_other_browser_rejected(self):
        state = self.begin()["state"][0]
        other = Client(HTTP_HOST="localhost:3100")
        with patch("creators.views.google.exchange_code") as exchange:
            self.assertIn(
                "INVALID_OAUTH_STATE",
                other.get("/api/auth/google/callback/", {"state": state, "code": "x"}).url,
            )
            exchange.assert_not_called()
        self.finish(state)
        with patch("creators.views.google.exchange_code") as exchange:
            self.assertIn(
                "INVALID_OAUTH_STATE",
                self.client.get("/api/auth/google/callback/", {"state": state, "code": "x"}).url,
            )
            exchange.assert_not_called()

    def test_expired_state_and_cancelled_consent(self):
        state = self.begin()["state"][0]
        OAuthAttempt.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertIn(
            "INVALID_OAUTH_STATE",
            self.client.get("/api/auth/google/callback/", {"state": state}).url,
        )
        state = self.begin()["state"][0]
        self.assertIn(
            "CONSENT_CANCELLED",
            self.client.get(
                "/api/auth/google/callback/", {"state": state, "error": "access_denied"}
            ).url,
        )

    def test_partial_permissions_keep_kakao_session(self):
        state = self.begin()["state"][0]
        with patch(
            "creators.views.google.exchange_code",
            return_value=({**TOKENS, "scope": "openid email profile"}, {"sub": "partial-subject"}),
        ):
            response = self.client.get("/api/auth/google/callback/", {"state": state, "code": "x"})
        self.assertIn("PARTIAL_PERMISSION", response.url)
        self.assertEqual(get_user_model().objects.count(), 1)
        self.assertEqual(Channel.objects.count(), 0)
        self.assertIn("_auth_user_id", self.client.session)

    def test_add_other_google_subject_does_not_register_login_identity(self):
        self.client.force_login(self.user)
        state = self.begin(mode="add")["state"][0]
        self.finish(state)
        self.assertEqual(self.client.session["_auth_user_id"], str(self.user.pk))
        self.assertEqual(get_user_model().objects.count(), 1)
        response = self.client.post(
            "/api/channels/connection/confirm/",
            json.dumps({"channel_ids": [ITEM["id"]]}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Channel.objects.get().user, self.user)

    def test_pending_confirmation_is_owned_expires_and_validates_selection(self):
        self.client.force_login(self.user)
        from compliance.content import DOCUMENTS
        from compliance.models import LegalAcceptance

        doc = DOCUMENTS["privacy"]
        LegalAcceptance.objects.create(
            user=self.user,
            document="youtube",
            version=doc["version"],
            content_hash=doc["hash"],
            accepted=True,
        )
        pending = PendingConnection.objects.create(
            user=self.user,
            payload_encrypted=google.encrypt(
                json.dumps({"tokens": TOKENS, "identity": {"sub": "other"}, "items": [ITEM]})
            ),
            expires_at=timezone.now() + timedelta(minutes=10),
        )
        response = self.client.get("/api/channels/connection/")
        self.assertNotIn("synthetic-access", response.content.decode())
        response = self.client.post(
            "/api/channels/connection/confirm/",
            json.dumps({"channel_ids": ["unknown"]}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertTrue(PendingConnection.objects.filter(pk=pending.pk).exists())
        pending.expires_at = timezone.now() - timedelta(seconds=1)
        pending.save()
        self.assertEqual(self.client.get("/api/channels/connection/").status_code, 410)

    def test_same_channel_is_idempotent_and_other_account_conflicts(self):
        first = self.connect()
        second = self.connect()
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(OAuthGrant.objects.count(), 1)
        outsider = get_user_model().objects.create_user(username="outsider")
        with self.assertRaises(google.ProviderError) as failure:
            self.connect(user=outsider)
        self.assertEqual(failure.exception.code, "CHANNEL_CONFLICT")
        self.assertEqual(Channel.objects.get().user, self.user)

    def test_api_rejects_other_surface_and_anonymous(self):
        for host in ["localhost:3000", "localhost:3200", "localhost:8100"]:
            response = self.client.get("/api/auth/me/", HTTP_HOST=host)
            self.assertEqual(response.status_code, 404)
        self.assertEqual(self.client.get("/api/channels/").status_code, 401)

    def test_loopback_alias_can_open_creator_session(self):
        response = Client(HTTP_HOST="127.0.0.1:3100").get("/api/auth/me/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("csrf_token", response.json())

    def test_channel_apis_reject_other_owner(self):
        channel = self.connect()
        outsider = get_user_model().objects.create_user(username="outsider")
        member(outsider)
        CreatorProfile.objects.create(user=outsider, consented_at=timezone.now())
        Channel.objects.create(
            user=outsider,
            youtube_id="synthetic-outsider-channel",
            metadata={"title": "무관한 채널"},
            next_sync_at=timezone.now() + timedelta(days=100),
        )
        self.client.force_login(outsider)
        for endpoint in ["dashboard/", "videos/", "sync/status/"]:
            self.assertEqual(
                self.client.get(f"/api/channels/{channel.pk}/{endpoint}").status_code, 404
            )
        for endpoint in ["sync/", "disconnect/", "data/delete/"]:
            self.assertEqual(
                self.client.post(f"/api/channels/{channel.pk}/{endpoint}").status_code, 410
            )

    def test_mutations_require_csrf(self):
        client = Client(enforce_csrf_checks=True, HTTP_HOST="localhost:3100")
        expired = client.post("/api/auth/youtube/start/", {"consent": "yes"})
        self.assertEqual(expired.status_code, 302)
        self.assertIn("INVALID_OAUTH_STATE", expired.url)
        response = client.get("/api/auth/me/")
        self.assertNotIn("Domain=", response.cookies.output())
        token = response.json()["csrf_token"]
        client.force_login(self.user)
        self.assertEqual(
            client.post(
                "/api/auth/youtube/start/",
                __import__(
                    "compliance.test_factories", fromlist=["youtube_payload"]
                ).youtube_payload(),
                HTTP_X_CSRFTOKEN=token,
            ).status_code,
            302,
        )

    def test_configuration_missing_disables_oauth_and_worker(self):
        self.client.force_login(self.user)
        with override_settings(GOOGLE_CLIENT_SECRET=""):
            self.assertFalse(self.client.get("/api/auth/me/").json()["oauth_configured"])
            self.assertEqual(
                self.client.post("/api/auth/youtube/start/", {"consent": "yes"}).status_code, 503
            )
            with patch("creators.sync.google.provider_request") as request:
                self.assertFalse(sync.tick())
                request.assert_not_called()

    def test_no_channel_or_owner_analytics_denied(self):
        with patch("creators.services.google.data_api", return_value={"items": []}):
            with self.assertRaises(google.ProviderError) as failure:
                verified_channels("synthetic")
            self.assertEqual(failure.exception.code, "NO_CHANNEL")
        with (
            patch("creators.services.google.data_api", return_value={"items": [ITEM]}),
            patch(
                "creators.services.google.analytics",
                side_effect=google.ProviderError("ACCESS_DENIED"),
            ),
        ):
            with self.assertRaises(google.ProviderError):
                verified_channels("synthetic")

    def test_token_refresh_is_encrypted_and_rotation_retained(self):
        grant = self.connect().grant
        grant.expires_at = timezone.now() - timedelta(seconds=1)
        grant.save()
        with patch(
            "creators.google.provider_request",
            return_value={
                "access_token": "synthetic-new-access",
                "refresh_token": "synthetic-new-refresh",
                "expires_in": 3600,
            },
        ):
            self.assertEqual(google.access_token(grant), "synthetic-new-access")
        grant.refresh_from_db()
        self.assertNotIn("synthetic-new", grant.access_encrypted)
        self.assertEqual(google.decrypt(grant.refresh_encrypted), "synthetic-new-refresh")

    def test_identity_nonce_validation_and_audience(self):
        with (
            patch("creators.google.provider_request", return_value={"id_token": "synthetic-id"}),
            patch(
                "creators.google.verify_oauth2_token",
                return_value={"sub": "subject", "email_verified": True, "nonce": "right"},
            ) as verify,
        ):
            google.exchange_code("code", "verifier", "right")
            self.assertEqual(verify.call_args.args[2], "synthetic-client")
            with self.assertRaises(google.ProviderError):
                google.exchange_code("code", "verifier", "wrong")

    def test_provider_failures_are_sanitized_and_classified(self):
        response = Mock(status_code=403)
        response.json.return_value = {
            "error": {"message": "synthetic-private-error", "errors": [{"reason": "quotaExceeded"}]}
        }
        with (
            patch("creators.google.requests.request", return_value=response),
            self.assertLogs("creators.google", level="WARNING") as captured,
        ):
            with self.assertRaises(google.ProviderError) as failure:
                google.provider_request(
                    "GET",
                    "https://www.googleapis.com/youtube/v3/channels?key=synthetic-private-key",
                    headers={"Authorization": "Bearer synthetic-private-token"},
                )
            self.assertEqual(str(failure.exception), "QUOTA_EXCEEDED")
        self.assertIn(
            "endpoint=/youtube/v3/channels status=403 code=QUOTA_EXCEEDED", captured.output[0]
        )
        self.assertNotIn("synthetic-private", " ".join(captured.output))
        response.status_code = 401
        response.json.return_value = {
            "error": {
                "message": "synthetic-private-error",
                "errors": [{"reason": "youtubeSignupRequired"}],
            }
        }
        with (
            patch("creators.google.requests.request", return_value=response),
            self.assertLogs("creators.google", level="WARNING") as captured,
        ):
            with self.assertRaises(google.ProviderError) as failure:
                google.data_api("synthetic-private-token", "channels")
            self.assertEqual(failure.exception.code, "NO_CHANNEL")
        self.assertNotIn("synthetic-private", " ".join(captured.output))
        with patch(
            "creators.google.requests.request",
            side_effect=requests.ConnectionError("synthetic-private-error"),
        ):
            with self.assertRaises(google.ProviderError) as failure:
                google.data_api("synthetic", "channels")
            self.assertEqual(str(failure.exception), "TRANSIENT_ERROR")

    def test_queue_merges_active_jobs_and_allows_next_scheduled_job(self):
        channel = self.connect()
        job = enqueue(channel.pk, self.user)
        self.assertEqual(enqueue(channel.pk, self.user).pk, job.pk)
        job.status = "DONE"
        job.save()
        first = enqueue(channel.pk, self.user)
        self.assertNotEqual(first.pk, job.pk)
        self.assertEqual(enqueue(channel.pk, self.user).pk, first.pk)

    def test_database_rejects_second_active_job(self):
        channel = self.connect()
        with self.assertRaises(IntegrityError), transaction.atomic():
            SyncJob.objects.create(channel=channel, run_at=timezone.now())

    def test_expired_lease_reclaimed_and_old_result_discarded(self):
        channel = self.connect()
        job = channel.jobs.get()
        old_token = uuid.uuid4()
        job.status, job.lease_token, job.lease_until = (
            "RUNNING",
            old_token,
            timezone.now() - timedelta(seconds=1),
        )
        job.save()
        sync.cleanup()
        job.refresh_from_db()
        self.assertEqual(job.status, "PENDING")
        job.lease_token = old_token
        sync.store_report(job, channel.data_generation, "daily", 28, {"rows": [{"views": 1}]}, True)
        self.assertEqual(MetricSnapshot.objects.count(), 0)

    def mock_public(self, token, resource, **params):
        if resource == "channels":
            return {"items": [ITEM]}
        if resource == "playlistItems":
            return {
                "items": [
                    {"contentDetails": {"videoId": "video-public"}},
                    {"contentDetails": {"videoId": "video-private"}},
                ]
            }
        return {
            "items": [
                {
                    "id": "video-public",
                    "snippet": {"title": "공개 영상", "publishedAt": "2026-08-01T00:00:00Z"},
                    "status": {"privacyStatus": "public"},
                    "statistics": {"viewCount": "30"},
                },
                {"id": "video-private", "status": {"privacyStatus": "private"}},
            ]
        }

    def mock_analytics(self, token, channel_id, start, end, metrics, **params):
        if params.get("dimensions") == "video,creatorContentType":
            raise google.ProviderError("UNSUPPORTED_REPORT")
        if params.get("dimensions") == "video":
            return {
                "columnHeaders": [
                    {"name": "video"},
                    {"name": "engagedViews"},
                    {"name": "views"},
                ],
                "rows": [["video-public", 30, 40]],
            }
        if params.get("dimensions") == "day":
            return {
                "columnHeaders": [{"name": "day"}, {"name": "engagedViews"}],
                "rows": [
                    [start, 10],
                    [(timezone.now().date() - timedelta(days=4)).isoformat(), 20],
                ],
            }
        return {"columnHeaders": [{"name": "engagedViews"}, {"name": "views"}], "rows": [[30, 40]]}

    def test_worker_collects_separate_reports_periods_public_and_effective_dates(self):
        channel = self.connect()
        with (
            patch("creators.sync.google.data_api", side_effect=self.mock_public),
            patch("creators.sync.google.analytics", side_effect=self.mock_analytics) as reports,
        ):
            self.assertTrue(sync.tick())
        channel.refresh_from_db()
        self.assertEqual(channel.jobs.get().status, "DONE")
        self.assertEqual(channel.snapshots.count(), 27)
        self.assertEqual(channel.videos.count(), 1)
        self.assertIsNone(channel.metadata["subscriber_count"])
        self.assertEqual(channel.videos.get().metadata["content_type"], "UNSPECIFIED")
        actual = channel.snapshots.get(report="daily", period=28).payload["actual_end"]
        summaries = [call for call in reports.call_args_list if not call.kwargs.get("dimensions")]
        self.assertEqual(summaries[0].args[3], actual)
        top = channel.snapshots.get(report="top_videos", period=28).payload
        self.assertEqual(top["status"], "AVAILABLE")
        self.assertEqual(top["rows"][0]["video"], "video-public")
        video_calls = [
            call for call in reports.call_args_list if call.kwargs.get("dimensions") == "video"
        ]
        self.assertEqual(len(video_calls), 3)
        self.assertTrue(all(call.kwargs["metrics"] == sync.METRICS for call in video_calls))
        previous = channel.snapshots.get(report="previous_summary", period=28).payload
        self.assertEqual(previous["status"], "AVAILABLE")
        self.assertEqual(previous["comparison_for_end"], actual)
        self.client.force_login(self.user)
        comparison = self.client.get(f"/api/channels/{channel.pk}/dashboard/?period=28").json()[
            "reports"
        ]["summary"]["comparison"]
        self.assertEqual(comparison["row"]["views"], 40)
        self.assertNotIn(
            "previous_summary",
            self.client.get(f"/api/channels/{channel.pk}/dashboard/?period=28").json()["reports"],
        )

    def test_collect_stores_avg_views(self):
        channel = self.connect()
        with (
            patch("creators.sync.google.data_api", side_effect=self.mock_public),
            patch("creators.sync.google.analytics", side_effect=self.mock_analytics),
        ):
            self.assertTrue(sync.tick())
        channel.refresh_from_db()
        self.assertEqual(channel.avg_views, 30)
        self.assertIsNotNone(channel.avg_views_at)

    def test_top_video_outside_recent_fifty_gets_public_title_without_entering_list(self):
        channel = self.connect()

        def public(token, resource, **params):
            if resource == "videos" and params.get("id") == "older-top":
                return {
                    "items": [
                        {
                            "id": "older-top",
                            "snippet": {
                                "title": "이전 인기 영상",
                                "publishedAt": "2025-01-01T00:00:00Z",
                            },
                            "status": {"privacyStatus": "public"},
                        }
                    ]
                }
            return self.mock_public(token, resource, **params)

        def analytics(token, channel_id, start, end, metrics, **params):
            if params.get("dimensions") == "video":
                return {
                    "columnHeaders": [{"name": "video"}, {"name": "views"}],
                    "rows": [["older-top", 50]],
                }
            return self.mock_analytics(token, channel_id, start, end, metrics, **params)

        with (
            patch("creators.sync.google.data_api", side_effect=public),
            patch("creators.sync.google.analytics", side_effect=analytics),
        ):
            sync.tick()
        top = channel.snapshots.get(report="top_videos", period=28).payload["rows"][0]
        self.assertEqual(top["title"], "이전 인기 영상")
        self.assertEqual(top["published_at"], "2025-01-01T00:00:00Z")
        self.assertFalse(channel.videos.filter(youtube_id="older-top").exists())

    def test_public_failure_keeps_previous_avg_views(self):
        channel = self.connect()
        stamped = timezone.now() - timedelta(days=1)
        channel.avg_views, channel.avg_views_at = 999, stamped
        channel.save()

        def failing_public(token, resource, **params):
            if resource == "channels":
                return {"items": [ITEM]}
            raise google.ProviderError("PROVIDER_ERROR")

        with (
            patch("creators.sync.google.data_api", side_effect=failing_public),
            patch("creators.sync.google.analytics", side_effect=self.mock_analytics),
        ):
            sync.tick()
        channel.refresh_from_db()
        self.assertEqual(channel.jobs.get().status, "PARTIAL")
        self.assertEqual(channel.avg_views, 999)
        self.assertEqual(channel.avg_views_at, stamped)

    def test_disconnect_and_reauth_clear_avg_views(self):
        channel = self.connect()
        channel.avg_views, channel.avg_views_at = 30, timezone.now()
        channel.save()
        remove_channel(channel.pk, self.user, keep_placeholder=True)
        channel.refresh_from_db()
        self.assertIsNone(channel.avg_views)
        self.assertIsNone(channel.avg_views_at)
        second = self.connect(
            subject="reauth-example", item={**ITEM, "id": "channel-reauth-example"}
        )
        second.avg_views, second.avg_views_at = 30, timezone.now()
        second.save()
        sync.invalidate_grant(second.grant_id)
        second.refresh_from_db()
        self.assertIsNone(second.avg_views)
        self.assertIsNone(second.avg_views_at)

    def test_recent_public_videos_continue_past_private_uploads_and_stop_at_fifty(self):
        channel = self.connect()
        pages = []

        def public(token, resource, **params):
            if resource == "channels":
                return {"items": [ITEM]}
            if resource == "playlistItems":
                page = params.get("pageToken", "first")
                pages.append(page)
                start = 0 if page == "first" else 50
                return {
                    "items": [
                        {"contentDetails": {"videoId": f"video-{i}"}}
                        for i in range(start, start + 50)
                    ],
                    "nextPageToken": "second" if page == "first" else "third",
                }
            return {
                "items": [
                    {
                        "id": video_id,
                        "status": {
                            "privacyStatus": "private"
                            if int(video_id.split("-")[1]) < 10
                            else "public"
                        },
                    }
                    for video_id in reversed(params["id"].split(","))
                ]
            }

        with (
            patch("creators.sync.google.data_api", side_effect=public),
            patch("creators.sync.google.analytics", side_effect=self.mock_analytics),
        ):
            sync.tick()
        self.assertEqual(pages, ["first", "second"])
        self.assertEqual(channel.videos.count(), 50)
        self.assertEqual(
            set(channel.videos.values_list("youtube_id", flat=True)),
            {f"video-{i}" for i in range(10, 60)},
        )

    def test_partial_report_failure_keeps_success_timestamp_and_other_reports(self):
        channel = self.connect()
        old = timezone.now() - timedelta(days=2)
        MetricSnapshot.objects.create(
            channel=channel,
            report="demographics",
            period=28,
            collected_at=old,
            payload={"rows": [{"viewerPercentage": 12}], "requested_start": "2026-08-01"},
        )

        def analytics(*args, **kwargs):
            if kwargs.get("dimensions") == "ageGroup,gender":
                raise google.ProviderError("UNSUPPORTED_REPORT")
            return self.mock_analytics(*args, **kwargs)

        with (
            patch("creators.sync.google.data_api", side_effect=self.mock_public),
            patch("creators.sync.google.analytics", side_effect=analytics),
        ):
            sync.tick()
        snapshot = channel.snapshots.get(report="demographics", period=28)
        self.assertEqual(snapshot.collected_at, old)
        self.assertEqual(snapshot.payload["rows"], [{"viewerPercentage": 12}])
        self.assertEqual(snapshot.payload["status"], "UNSUPPORTED_REPORT")
        self.assertTrue(channel.snapshots.filter(report="summary").exists())

    def test_empty_analytics_are_not_filled_with_zero(self):
        channel = self.connect()
        with (
            patch("creators.sync.google.data_api", side_effect=self.mock_public),
            patch("creators.sync.google.analytics", return_value={"columnHeaders": [], "rows": []}),
        ):
            sync.tick()
        snapshot = channel.snapshots.get(report="summary", period=28)
        self.assertEqual(snapshot.payload["rows"], [])
        self.assertEqual(snapshot.payload["status"], "EMPTY_OR_LIMITED")

    def test_previous_period_failure_does_not_hide_current_summary(self):
        channel = self.connect()
        current_end = (timezone.now().date() - timedelta(days=4)).isoformat()

        def analytics(token, channel_id, start, end, metrics, **params):
            if not params and end < current_end:
                raise google.ProviderError("TRANSIENT_ERROR")
            return self.mock_analytics(token, channel_id, start, end, metrics, **params)

        with (
            patch("creators.sync.google.data_api", side_effect=self.mock_public),
            patch("creators.sync.google.analytics", side_effect=analytics),
        ):
            sync.tick()
        self.client.force_login(self.user)
        reports = self.client.get(f"/api/channels/{channel.pk}/dashboard/?period=28").json()[
            "reports"
        ]
        self.assertEqual(reports["summary"]["status"], "AVAILABLE")
        self.assertNotIn("comparison", reports["summary"])

    def test_transient_retry_quota_deferral_and_reauth(self):
        for code in ["TRANSIENT_ERROR", "QUOTA_EXCEEDED", "REAUTH_REQUIRED"]:
            Channel.objects.all().delete()
            channel = self.connect(item={**ITEM, "id": code})
            with patch("creators.sync.collect", side_effect=google.ProviderError(code)):
                sync.tick()
            job = channel.jobs.get()
            channel.refresh_from_db()
            if code == "TRANSIENT_ERROR":
                self.assertEqual(job.status, "PENDING")
                self.assertGreater(job.run_at, timezone.now())
            else:
                self.assertEqual(job.status, "FAILED")
                self.assertGreater(channel.next_sync_at, timezone.now() + timedelta(hours=23))
            if code == "REAUTH_REQUIRED":
                self.assertEqual(channel.status, "REAUTH_REQUIRED")

    def test_deletion_during_network_call_does_not_restore_data(self):
        channel = self.connect()
        PendingConnection.objects.create(
            user=self.user,
            payload_encrypted=google.encrypt("{}"),
            expires_at=timezone.now() + timedelta(minutes=10),
        )

        def public(*args, **kwargs):
            remove_channel(channel.pk, self.user, keep_placeholder=True)
            return {"items": [ITEM]}

        with (
            patch("creators.sync.google.data_api", side_effect=public),
            patch("creators.sync.google.analytics") as analytics,
        ):
            sync.tick()
            analytics.assert_not_called()
        channel.refresh_from_db()
        self.assertEqual(channel.status, "PAUSED")
        self.assertEqual(channel.metadata, {})
        self.assertIsNone(channel.youtube_id)
        self.assertEqual(MetricSnapshot.objects.count(), 0)
        self.assertEqual(Video.objects.count(), 0)
        self.assertEqual(SyncJob.objects.count(), 0)
        self.assertEqual(PendingConnection.objects.count(), 0)

    def test_late_auth_failure_does_not_invalidate_reconnected_channel(self):
        channel = self.connect()
        old_grant = channel.grant_id

        def reconnect(job):
            connect_channels(self.user, TOKENS, {"sub": "subject-example"}, [ITEM])
            raise google.ProviderError("REAUTH_REQUIRED")

        with patch("creators.sync.collect", side_effect=reconnect):
            sync.tick()
        channel.refresh_from_db()
        self.assertEqual(channel.status, "CONNECTED")
        self.assertNotEqual(channel.grant_id, old_grant)
        self.assertTrue(channel.grant.active)
        self.assertEqual(channel.jobs.get().status, "PENDING")

    def test_invalidated_approval_removes_cached_data_and_tokens(self):
        channel = self.connect()
        from matching.models import ChannelAudienceSlice

        MetricSnapshot.objects.create(
            channel=channel, report="summary", period=28, collected_at=timezone.now()
        )
        ChannelAudienceSlice.objects.create(
            channel=channel,
            age_group="age25-34",
            gender="female",
            percentage=25,
            collected_at=timezone.now(),
        )
        Video.objects.create(channel=channel, youtube_id="example-video", fetched_at=timezone.now())
        with patch("creators.sync.collect", side_effect=google.ProviderError("REAUTH_REQUIRED")):
            sync.tick()
        channel.refresh_from_db()
        self.assertEqual(channel.metadata, {})
        self.assertEqual(channel.snapshots.count(), 0)
        self.assertFalse(ChannelAudienceSlice.objects.filter(channel=channel).exists())
        self.assertEqual(channel.videos.count(), 0)
        self.assertFalse(channel.grant.active)
        self.assertEqual(channel.grant.access_encrypted, "")
        self.assertEqual(channel.grant.refresh_encrypted, "")

    def test_revoke_clears_other_approvals_for_same_google_subject(self):
        first = self.connect(subject="shared-subject")
        second = self.connect(subject="shared-subject", item={**ITEM, "id": "second-channel"})
        remove_channel(first.pk, self.user)
        with patch("creators.sync.google.revoke"):
            sync.process_revocations()
        second.refresh_from_db()
        self.assertEqual(second.status, "REAUTH_REQUIRED")
        self.assertEqual(second.metadata, {})
        self.assertFalse(second.grant.active)
        self.assertEqual(second.jobs.count(), 0)

    def test_shared_grant_retained_until_last_channel_then_revoke_retried(self):
        connect_channels(
            self.user, TOKENS, {"sub": "shared"}, [ITEM, {**ITEM, "id": "second-channel"}]
        )
        first, second = list(Channel.objects.all())
        grant = first.grant
        remove_channel(first.pk, self.user)
        grant.refresh_from_db()
        self.assertFalse(grant.revoke_pending)
        remove_channel(second.pk, self.user)
        grant.refresh_from_db()
        self.assertTrue(grant.revoke_pending)
        self.assertFalse(grant.active)
        with patch(
            "creators.sync.google.revoke", side_effect=google.ProviderError("TRANSIENT_ERROR")
        ):
            sync.process_revocations()
        grant.refresh_from_db()
        self.assertEqual(grant.revoke_attempts, 1)
        grant.revoke_at = timezone.now() - timedelta(seconds=1)
        grant.save()
        with patch("creators.sync.google.revoke"):
            sync.process_revocations()
        self.assertFalse(OAuthGrant.objects.filter(pk=grant.pk).exists())

    def test_retention_purges_stale_data_and_keeps_recent(self):
        channel = self.connect()
        from matching.models import ChannelAudienceSlice

        old = timezone.now() - timedelta(days=31)
        channel.metadata_at = old
        channel.save()
        MetricSnapshot.objects.create(channel=channel, report="daily", period=28, collected_at=old)
        MetricSnapshot.objects.create(
            channel=channel, report="daily", period=90, collected_at=timezone.now()
        )
        Video.objects.create(channel=channel, youtube_id="stale", fetched_at=old)
        ChannelAudienceSlice.objects.create(
            channel=channel,
            age_group="age25-34",
            gender="female",
            percentage=25,
            collected_at=old,
        )
        sync.cleanup()
        channel.refresh_from_db()
        self.assertEqual(channel.metadata, {})
        self.assertEqual(channel.snapshots.count(), 1)
        self.assertEqual(channel.videos.count(), 0)
        self.assertFalse(ChannelAudienceSlice.objects.filter(channel=channel).exists())

    def test_dashboard_invalid_period_no_tokens_and_private_cache(self):
        channel = self.connect()
        self.client.force_login(self.user)
        self.assertEqual(
            self.client.get(f"/api/channels/{channel.pk}/dashboard/?period=29").status_code, 400
        )
        result = self.client.get(f"/api/channels/{channel.pk}/dashboard/")
        self.assertEqual(result["Cache-Control"], "private, no-store")
        self.assertNotIn("synthetic-access", result.content.decode())
        self.assertNotIn("grant", result.json()["channel"])

    def test_dashboard_sections_are_bounded_and_keep_legacy_response(self):
        channel = self.connect()
        self.client.force_login(self.user)
        from .models import MetricSnapshot, Video

        for report in ["summary", "daily", "top_videos", "demographics", "devices"]:
            MetricSnapshot.objects.update_or_create(
                channel=channel,
                period=28,
                report=report,
                defaults={
                    "collected_at": timezone.now(),
                    "payload": {
                        "status": "AVAILABLE",
                        "rows": [{"video": f"video-{i}"} for i in range(10)],
                    },
                },
            )
        Video.objects.bulk_create(
            [
                Video(
                    channel=channel,
                    youtube_id=f"video-{i}",
                    fetched_at=timezone.now(),
                    metadata={"title": "제목"},
                )
                for i in range(10)
            ]
        )
        legacy = self.client.get(f"/api/channels/{channel.pk}/dashboard/").json()
        self.assertIn("demographics", legacy["reports"])
        overview = self.client.get(f"/api/channels/{channel.pk}/dashboard/?section=overview").json()
        self.assertNotIn("demographics", overview["reports"])
        self.assertEqual(len(overview["reports"]["top_videos"]["rows"]), 5)
        self.assertEqual(len(overview["top_videos"]), 5)
        audience = self.client.get(f"/api/channels/{channel.pk}/dashboard/?section=audience").json()
        self.assertNotIn("top_videos", audience["reports"])
        self.assertNotIn("top_videos", audience)
        summary = self.client.get(f"/api/channels/{channel.pk}/dashboard/?section=summary").json()
        self.assertEqual(set(summary["reports"]), {"summary"})
        self.assertNotIn("top_videos", summary)
        self.assertEqual(
            self.client.get(f"/api/channels/{channel.pk}/dashboard/?section=invalid").status_code,
            400,
        )

    def test_owned_channel_eligibility_is_computed_together(self):
        from matching.models import CollaborationPrice, CollaborationProfile

        channel = self.connect()
        self.client.force_login(self.user)
        profile = CollaborationProfile.objects.create(channel=channel, consented_at=timezone.now())
        price = CollaborationPrice.objects.create(
            profile=profile, ppl_type="PLANNED", amount=500000
        )
        CollaborationProfile.objects.filter(pk=profile.pk).update(onboarded_at=None)

        def eligible():
            return self.client.get("/api/channels/").json()["channels"][0]["eligible_for_pitch"]

        self.assertFalse(eligible())
        profile.onboarded_at = timezone.now()
        profile.save()
        self.assertTrue(eligible())
        profile.consented_at = None
        profile.save()
        self.assertFalse(eligible())
        profile.consented_at = timezone.now()
        profile.save()
        price.delete()
        self.assertFalse(eligible())

    def test_sync_status_exposes_server_retry_time(self):
        channel = self.connect()
        channel.last_requested_at = timezone.now()
        channel.save(update_fields=["last_requested_at"])
        self.client.force_login(self.user)
        result = self.client.get(f"/api/channels/{channel.pk}/sync/status/")
        self.assertEqual(result.status_code, 200)
        self.assertNotIn("next_manual_sync_at", result.json())
        self.assertEqual(
            result.json()["next_auto_sync_at"][:19], channel.next_sync_at.isoformat()[:19]
        )

    def test_paused_channel_requires_explicit_reconnect(self):
        channel = self.connect()
        remove_channel(channel.pk, self.user, keep_placeholder=True)
        with self.assertRaises(google.ProviderError):
            enqueue(channel.pk)
        connect_channels(self.user, TOKENS, {"sub": "subject-example"}, [ITEM], target=channel.pk)
        channel.refresh_from_db()
        self.assertEqual(channel.status, "CONNECTED")
        self.assertEqual(channel.youtube_id, ITEM["id"])

    def test_wrong_channel_reconnect_does_not_replace_original(self):
        channel = self.connect()
        with self.assertRaises(google.ProviderError):
            connect_channels(
                self.user,
                TOKENS,
                {"sub": "subject-example"},
                [{**ITEM, "id": "wrong-channel"}],
                target=channel.pk,
            )
        self.assertEqual(Channel.objects.get(pk=channel.pk).youtube_id, ITEM["id"])

    def test_development_access_log_omits_oauth_query(self):
        from .logging import RemoveQueryString

        record = logging.LogRecord(
            "django.server",
            logging.INFO,
            "",
            1,
            '"%s" %s %s',
            (
                "GET /api/auth/google/callback/?code=synthetic-private&state=synthetic-state HTTP/1.1",
                302,
                0,
            ),
            None,
        )
        RemoveQueryString().filter(record)
        self.assertNotIn("synthetic-private", record.getMessage())
        self.assertNotIn("synthetic-state", record.getMessage())
        self.assertIn("/api/auth/google/callback/", record.getMessage())

    def test_production_asgi_access_log_contains_only_method_and_status(self):
        output = io.StringIO()
        logger = logging.getLogger("uvicorn.access")
        with ExitStack() as stack:
            for handler in logger.handlers:
                stack.enter_context(patch.object(handler, "stream", output))
            logger.info(
                '%s - "%s %s HTTP/%s" %d',
                "203.0.113.1:12345",
                "GET",
                "/api/auth/google/callback/?code=synthetic-private&state=synthetic-state",
                "1.1",
                302,
            )
        self.assertEqual(output.getvalue().strip(), "GET 302")

    def test_unknown_asgi_access_log_format_does_not_expose_payload(self):
        from .logging import RemoveQueryString

        record = logging.LogRecord(
            "uvicorn.access",
            logging.INFO,
            "",
            1,
            "OAuth payload: %s",
            ({"code": "synthetic-private"},),
            None,
        )
        RemoveQueryString().filter(record)
        self.assertEqual(record.getMessage(), "ASGI request")

    def test_unexpected_oauth_failure_does_not_render_tokens_in_debug(self):
        state = self.begin()["state"][0]
        with (
            patch(
                "creators.views.google.exchange_code",
                return_value=(TOKENS, {"sub": "exception-subject"}),
            ),
            patch(
                "creators.views.verified_channels",
                side_effect=RuntimeError("synthetic-private-error"),
            ),
        ):
            response = self.client.get(
                "/api/auth/google/callback/", {"state": state, "code": "synthetic-code"}
            )
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("synthetic-private", response.content.decode())

    def test_content_report_uses_supported_playback_metrics(self):
        self.assertNotIn("subscribersGained", sync.REPORTS["content"]["metrics"])
        self.assertNotIn("likes", sync.REPORTS["content"]["metrics"])
        self.assertIn("engagedViews", sync.REPORTS["content"]["metrics"])

    def test_public_collection_failure_does_not_block_analytics(self):
        channel = self.connect()
        with (
            patch(
                "creators.sync.google.data_api", side_effect=google.ProviderError("ACCESS_DENIED")
            ),
            patch("creators.sync.google.analytics", side_effect=self.mock_analytics),
        ):
            sync.tick()
        self.assertEqual(channel.jobs.get().status, "PARTIAL")
        self.assertEqual(channel.snapshots.count(), 27)


@override_settings(YOUTUBE_TOKEN_ENCRYPTION_KEY=TEST_KEY)
class WorkerConcurrencyTests(TransactionTestCase):
    def test_two_workers_do_not_collect_same_channel(self):
        user = get_user_model().objects.create_user(username="concurrency-example")
        connect_channels(user, TOKENS, {"sub": "concurrency-subject"}, [ITEM])
        started, finish = threading.Event(), threading.Event()
        errors = []
        calls = []

        def collect(job):
            calls.append(job.pk)
            started.set()
            finish.wait(5)

        def run():
            close_old_connections()
            try:
                sync.tick()
            except Exception as exc:
                errors.append(type(exc).__name__)
            finally:
                close_old_connections()

        with (
            patch("creators.sync.google.configured", return_value=True),
            patch("creators.sync.process_revocations"),
            patch("creators.sync.collect", side_effect=collect),
        ):
            thread = threading.Thread(target=run)
            thread.start()
            try:
                self.assertTrue(started.wait(5))
                self.assertFalse(sync.tick())
            finally:
                finish.set()
                thread.join(5)
        self.assertEqual(errors, [])
        self.assertEqual(len(calls), 1)
        self.assertEqual(SyncJob.objects.get().status, "DONE")
