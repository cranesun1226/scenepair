"""실제 HTTP·SMTP 경계에서 제공자 모의 응답을 쓰는 통합 시나리오."""

import base64
import json
import re
import socketserver
import threading
from email import message_from_bytes
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from accounts.models import KakaoAttempt, KakaoIdentity
from creators import google, sync
from creators.models import Channel, CreatorProfile, OAuthAttempt, PendingConnection
from matching.models import BusinessAccount


def response(data, status=200):
    return Mock(status_code=status, json=lambda: data)


@override_settings(
    KAKAO_APP_ID="integration-app",
    KAKAO_REST_API_KEY="integration-rest",
    KAKAO_CLIENT_SECRET="integration-secret",
    KAKAO_IDENTITY_HMAC_KEY="integration-hmac-key-with-at-least-32-characters",
    KAKAO_SIGNUP_TERMS_TAGS=[],
)
class KakaoProviderFlowTests(TestCase):
    def test_callback_uses_provider_http_and_rejects_state_replay(self):
        browser = Client(HTTP_HOST="localhost:3100")
        start = browser.post(
            "/api/auth/kakao/start/",
            {
                "legal_acceptances": json.dumps(
                    __import__(
                        "compliance.test_factories", fromlist=["legal_payload"]
                    ).legal_payload()
                )
            },
        )
        self.assertEqual(start.status_code, 302)
        state = parse_qs(urlsplit(start.url).query)["state"][0]
        calls = []

        def provider(method, url, **kwargs):
            calls.append((method, url))
            if url.endswith("/oauth/token"):
                self.assertEqual(kwargs["data"]["code"], "integration-code")
                return response({"access_token": "integration-private-token"})
            if url.endswith("/v2/user/me"):
                self.assertEqual(
                    kwargs["headers"]["Authorization"], "Bearer integration-private-token"
                )
                return response(
                    {
                        "id": 1456,
                        "kakao_account": {
                            "profile": {"nickname": "통합 인플루언서"},
                            "email": "creator@example.test",
                            "is_email_valid": True,
                            "is_email_verified": True,
                        },
                    }
                )
            self.fail(f"Unexpected Kakao endpoint: {url}")

        with patch("accounts.kakao.requests.request", side_effect=provider):
            done = browser.get(
                "/api/auth/kakao/callback/", {"state": state, "code": "integration-code"}
            )
            replay = browser.get(
                "/api/auth/kakao/callback/", {"state": state, "code": "integration-code"}
            )
        self.assertEqual(done.status_code, 302)
        self.assertIn("/stamp?", done.url)
        self.assertEqual(replay.url, "http://localhost:3100/")
        self.assertTrue(KakaoAttempt.objects.get().consumed)
        self.assertEqual(len(calls), 2)
        self.assertEqual(KakaoIdentity.objects.count(), 1)
        self.assertTrue(CreatorProfile.objects.exists())
        self.assertNotIn("integration-private-token", str(KakaoIdentity.objects.values().first()))


@override_settings(
    GOOGLE_CLIENT_ID="integration-client",
    GOOGLE_CLIENT_SECRET="integration-secret",
    YOUTUBE_TOKEN_ENCRYPTION_KEY=base64.urlsafe_b64encode(b"test" * 8).decode(),
)
class YouTubeProviderFlowTests(TestCase):
    def test_oauth_connect_and_worker_sync_through_mock_http(self):
        user = get_user_model().objects.create_user(username="integration-creator")
        CreatorProfile.objects.create(user=user, consented_at=timezone.now())
        browser = Client(HTTP_HOST="localhost:3100")
        browser.force_login(user)
        from compliance.test_factories import member, youtube_payload

        member(user)
        start = browser.post("/api/auth/youtube/start/", youtube_payload())
        self.assertEqual(start.status_code, 302)
        state = parse_qs(urlsplit(start.url).query)["state"][0]
        nonce = OAuthAttempt.objects.get().nonce
        channel_item = {
            "id": "integration-channel",
            "snippet": {"title": "통합 채널"},
            "statistics": {"viewCount": "1200", "videoCount": "1", "hiddenSubscriberCount": True},
            "contentDetails": {"relatedPlaylists": {"uploads": "integration-uploads"}},
        }
        endpoints = []

        def provider(method, url, **kwargs):
            endpoints.append(urlsplit(url).path)
            if url.endswith("/token"):
                return response(
                    {
                        "access_token": "integration-private-token",
                        "refresh_token": "integration-private-refresh",
                        "expires_in": 3600,
                        "scope": " ".join(google.SCOPES),
                        "id_token": "integration-jwt",
                    }
                )
            if url.endswith("/channels"):
                return response({"items": [channel_item]})
            if url.endswith("/playlistItems"):
                return response({"items": [{"contentDetails": {"videoId": "integration-video"}}]})
            if url.endswith("/videos"):
                return response(
                    {
                        "items": [
                            {
                                "id": "integration-video",
                                "snippet": {
                                    "title": "통합 영상",
                                    "publishedAt": "2026-08-01T00:00:00Z",
                                },
                                "status": {"privacyStatus": "public"},
                                "statistics": {"viewCount": "30"},
                            }
                        ]
                    }
                )
            if url.endswith("/reports"):
                dimensions = kwargs.get("params", {}).get("dimensions")
                if dimensions == "video,creatorContentType":
                    return response({"error": {"message": "unsupported"}}, 400)
                if dimensions == "day":
                    return response(
                        {
                            "columnHeaders": [{"name": "day"}, {"name": "engagedViews"}],
                            "rows": [[kwargs["params"]["startDate"], 10]],
                        }
                    )
                if dimensions == "video":
                    return response(
                        {
                            "columnHeaders": [
                                {"name": "video"},
                                {"name": "engagedViews"},
                                {"name": "views"},
                            ],
                            "rows": [["integration-video", 30, 40]],
                        }
                    )
                return response(
                    {
                        "columnHeaders": [{"name": "engagedViews"}, {"name": "views"}],
                        "rows": [[30, 40]],
                    }
                )
            self.fail(f"Unexpected Google endpoint: {url}")

        with (
            patch("creators.google.requests.request", side_effect=provider),
            patch(
                "creators.google.verify_oauth2_token",
                return_value={"sub": "integration-sub", "nonce": nonce},
            ),
        ):
            callback = browser.get(
                "/api/auth/google/callback/", {"state": state, "code": "integration-code"}
            )
            self.assertEqual(callback.status_code, 302)
            self.assertTrue(callback.url.endswith("/connect"))
            pending = browser.get("/api/channels/connection/")
            self.assertEqual(pending.status_code, 200)
            self.assertEqual(pending.json()["channels"][0]["youtube_id"], "integration-channel")
            confirmed = browser.post(
                "/api/channels/connection/confirm/",
                json.dumps({"channel_ids": ["integration-channel"]}),
                content_type="application/json",
            )
            self.assertEqual(confirmed.status_code, 200)
            self.assertTrue(sync.tick())

        channel = Channel.objects.get(youtube_id="integration-channel")
        self.assertEqual(channel.videos.get().youtube_id, "integration-video")
        self.assertTrue(channel.snapshots.exists())
        self.assertFalse(PendingConnection.objects.exists())
        self.assertNotIn("integration-private-token", str(channel.metadata))
        self.assertIn("/token", endpoints)
        self.assertIn("/v2/reports", endpoints)


class CaptureSMTP(socketserver.ThreadingTCPServer):
    allow_reuse_address = True

    def __init__(self):
        self.messages = []
        super().__init__(("127.0.0.1", 0), SMTPHandler)


class SMTPHandler(socketserver.StreamRequestHandler):
    def handle(self):
        self.wfile.write(b"220 local smtp ready\r\n")
        data = bytearray()
        receiving = False
        while line := self.rfile.readline():
            command = line.upper()
            if receiving:
                if line == b".\r\n":
                    self.server.messages.append(message_from_bytes(bytes(data)))
                    receiving = False
                    self.wfile.write(b"250 queued\r\n")
                else:
                    data.extend(line[1:] if line.startswith(b"..") else line)
            elif command.startswith((b"EHLO", b"HELO")):
                self.wfile.write(b"250-local\r\n250 HELP\r\n")
            elif command.startswith((b"MAIL FROM", b"RCPT TO", b"RSET")):
                self.wfile.write(b"250 ok\r\n")
            elif command.startswith(b"DATA"):
                data.clear()
                receiving = True
                self.wfile.write(b"354 send data\r\n")
            elif command.startswith(b"QUIT"):
                self.wfile.write(b"221 bye\r\n")
                return
            else:
                self.wfile.write(b"502 unsupported\r\n")


class BusinessSMTPFlowTests(TestCase):
    def test_verification_and_reset_links_arrive_over_smtp(self):
        server = CaptureSMTP()
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        browser = Client(HTTP_HOST="localhost:3200")
        try:
            with override_settings(
                MATCHING_EMAIL_ENABLED=True,
                EMAIL_BACKEND="django.core.mail.backends.smtp.EmailBackend",
                EMAIL_HOST="127.0.0.1",
                EMAIL_PORT=server.server_address[1],
                EMAIL_USE_TLS=False,
                EMAIL_USE_SSL=False,
                EMAIL_HOST_USER="",
                EMAIL_HOST_PASSWORD="",
            ):
                from compliance.test_factories import legal_payload
                from matching.tests_required_logos import image_upload

                signup = browser.post(
                    "/api/business/auth/signup/",
                    {
                        "payload": json.dumps(
                            {
                                "legal_acceptances": legal_payload(),
                                "logo_authority_confirmed": True,
                                "email": "integration@example.test",
                                "password": "v9Kq#tR4mBn2wXz8",
                            }
                        ),
                        "file": image_upload(),
                    },
                )
                self.assertEqual(signup.status_code, 201)
                self.assertEqual(len(server.messages), 1)
                body = server.messages[0].get_payload(decode=True).decode()
                link = re.search(r"https?://\S+/api/business/auth/verify-email/\?\S+", body).group(
                    0
                )
                verified = browser.get(urlsplit(link).path, dict(parse_qs(urlsplit(link).query)))
                self.assertEqual(verified.status_code, 302)
                self.assertIn("/stamp?", verified.url)
                reset = browser.post(
                    "/api/business/auth/password-reset/",
                    json.dumps({"email": "integration@example.test"}),
                    content_type="application/json",
                )
                self.assertEqual(reset.status_code, 200)
                self.assertEqual(len(server.messages), 2)
                self.assertIn(
                    "/reset-password", server.messages[1].get_payload(decode=True).decode()
                )
                self.assertTrue(
                    BusinessAccount.objects.get(
                        login_email="integration@example.test"
                    ).user.has_usable_password()
                )
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
