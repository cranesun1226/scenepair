"""PostHog 식별·동의·서버 수집을 검증한다."""

import json
import uuid
from datetime import timedelta
from decimal import Decimal
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.test import Client, RequestFactory, TestCase, override_settings
from django.utils import timezone

from config import analytics
from config.analytics import (
    analytics_id_for,
    analytics_id_for_user,
    capture_event,
    consent_granted,
    current_analytics_id,
    feature_enabled,
    identify_current,
    posthog_request_filter,
    posthog_tag_map,
    role_for_request,
    surface_for_request,
)


class FakeClient:
    def __init__(self):
        self.captures = []

    def capture(self, event, **kwargs):
        self.captures.append((event, kwargs))


def request_with(host, user=None, consent=None):
    factory = RequestFactory()
    request = factory.get("/api/x/", HTTP_HOST=host)
    request.user = user if user is not None else AnonymousUser()
    if consent is not None:
        request.COOKIES[analytics.CONSENT_COOKIE] = consent
    return request


class AnalyticsIdTests(TestCase):
    def test_stable_opaque_and_salt_bound(self):
        first = analytics_id_for(7, "salt-a")
        self.assertEqual(first, analytics_id_for(7, "salt-a"))
        self.assertTrue(first.startswith("u-"))
        self.assertEqual(len(first), 34)
        int(first[2:], 16)
        self.assertNotEqual(first, analytics_id_for(8, "salt-a"))
        self.assertNotEqual(first, analytics_id_for(7, "salt-b"))

    def test_anonymous_user_has_no_id(self):
        self.assertIsNone(analytics_id_for_user(AnonymousUser(), "salt"))
        self.assertIsNone(analytics_id_for_user(None, "salt"))
        user = get_user_model().objects.create_user(username="analytics-id-test")
        self.assertEqual(
            analytics_id_for_user(user, "salt"), analytics_id_for(user.pk, "salt")
        )

    def test_current_id_uses_configured_salt(self):
        user = get_user_model().objects.create_user(username="analytics-salt-test")
        with override_settings(POSTHOG_ID_SALT="explicit-salt"):
            self.assertEqual(
                current_analytics_id(user), analytics_id_for(user.pk, "explicit-salt")
            )


class ConsentSurfaceTests(TestCase):
    def test_consent_cookie_gates_capture(self):
        self.assertTrue(
            consent_granted(request_with("localhost:3100", consent="granted"))
        )
        self.assertFalse(
            consent_granted(request_with("localhost:3100", consent="denied"))
        )
        self.assertFalse(consent_granted(request_with("localhost:3100")))

    def test_surface_and_role_follow_host(self):
        self.assertEqual(
            surface_for_request(request_with("localhost:3100")), "influencer"
        )
        self.assertEqual(
            surface_for_request(request_with("localhost:3200")), "advertiser"
        )
        self.assertEqual(surface_for_request(request_with("localhost:3000")), "main")
        self.assertEqual(surface_for_request(request_with("testserver")), "unknown")
        self.assertEqual(role_for_request(request_with("localhost:3200")), "business")
        self.assertEqual(role_for_request(request_with("localhost:3100")), "creator")


class CaptureTests(TestCase):
    def test_unconfigured_client_captures_nothing(self):
        analytics.reset_client()
        request = request_with("localhost:3100", consent="granted")
        self.assertFalse(capture_event(request, "offer_created"))

    def test_consent_denied_captures_nothing(self):
        fake = FakeClient()
        with patch.object(analytics, "_client", fake):
            request = request_with("localhost:3100")
            self.assertFalse(capture_event(request, "offer_created"))
            self.assertEqual(fake.captures, [])

    def test_capture_merges_surface_role_and_jsonable_props(self):
        fake = FakeClient()
        user = get_user_model().objects.create_user(username="analytics-capture-test")
        with patch.object(analytics, "_client", fake):
            request = request_with("localhost:3200", user=user, consent="granted")
            offer_id = uuid.uuid4()
            self.assertTrue(
                capture_event(
                    request,
                    "offer_created",
                    {
                        "offer_id": offer_id,
                        "amount": Decimal("1000"),
                        "ratio": Decimal("1.5"),
                        "drop": None,
                    },
                )
            )
        self.assertEqual(len(fake.captures), 1)
        event, kwargs = fake.captures[0]
        self.assertEqual(event, "offer_created")
        self.assertEqual(kwargs["distinct_id"], current_analytics_id(user))
        self.assertEqual(kwargs["properties"]["surface"], "advertiser")
        self.assertEqual(kwargs["properties"]["role"], "business")
        self.assertEqual(kwargs["properties"]["offer_id"], str(offer_id))
        self.assertEqual(kwargs["properties"]["amount"], 1000)
        self.assertEqual(kwargs["properties"]["ratio"], 1.5)
        self.assertNotIn("drop", kwargs["properties"])
        self.assertFalse(kwargs["disable_geoip"])

    def test_explicit_distinct_id_wins(self):
        fake = FakeClient()
        with patch.object(analytics, "_client", fake):
            request = request_with("localhost:3100", consent="granted")
            capture_event(request, "business_verified", distinct_id="u-explicit")
        self.assertEqual(fake.captures[0][1]["distinct_id"], "u-explicit")

    def test_lifecycle_capture_bypasses_consent_only_when_asked(self):
        fake = FakeClient()
        with patch.object(analytics, "_client", fake):
            request = request_with("localhost:3100")
            self.assertTrue(
                capture_event(
                    request, "business_verified", require_consent=False
                )
            )
            self.assertEqual(len(fake.captures), 1)


class IdentifyTests(TestCase):
    def test_identify_returns_stable_id(self):
        user = get_user_model().objects.create_user(username="analytics-identify-test")
        self.assertEqual(identify_current(user), current_analytics_id(user))


class FeatureFlagTests(TestCase):
    def test_unconfigured_returns_default(self):
        analytics.reset_client()
        self.assertFalse(feature_enabled("u-x", "some-flag"))
        self.assertTrue(feature_enabled("u-x", "some-flag", default=True))

    def test_flag_value_and_failure_fallback(self):
        enabled = Mock()
        enabled.is_enabled.return_value = True
        fake = Mock()
        fake.evaluate_flags.return_value = enabled
        with patch.object(analytics, "_client", fake):
            self.assertTrue(feature_enabled("u-x", "some-flag"))
            fake.evaluate_flags.assert_called_once_with("u-x")
        failing = Mock()
        failing.evaluate_flags.side_effect = TimeoutError("posthog down")
        with patch.object(analytics, "_client", failing):
            self.assertFalse(feature_enabled("u-x", "some-flag"))


class MiddlewareHookTests(TestCase):
    def test_request_filter_skips_system_paths_and_missing_consent(self):
        factory = RequestFactory()
        for path in ["/api/health/", "/admin/", "/static/app.js"]:
            request = factory.get(path, HTTP_HOST="localhost:3100")
            self.assertFalse(posthog_request_filter(request), path)
        self.assertFalse(posthog_request_filter(request_with("localhost:3100")))
        self.assertTrue(
            posthog_request_filter(request_with("localhost:3100", consent="granted"))
        )

    def test_tag_map_removes_email_and_query(self):
        tags = posthog_tag_map(
            {
                "email": "user@example.com",
                "$current_url": "https://app.example.com/connect/?code=secret",
                "$request_path": "/connect/",
            }
        )
        self.assertNotIn("email", tags)
        self.assertEqual(tags["$current_url"], "https://app.example.com/connect/?[REDACTED]")
        self.assertEqual(tags["$request_path"], "/connect/")


class SessionAnalyticsIdTests(TestCase):
    def test_me_exposes_opaque_id_when_authenticated(self):
        from creators.models import CreatorProfile

        user = get_user_model().objects.create_user(
            username="analytics-me-test", first_name="측정"
        )
        CreatorProfile.objects.create(user=user)
        client = Client(HTTP_HOST="localhost:3100")
        client.force_login(user)
        response = client.get("/api/auth/me/")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["analytics_id"], current_analytics_id(user))
        self.assertTrue(payload["analytics_id"].startswith("u-"))

    def test_me_omits_id_when_anonymous(self):
        client = Client(HTTP_HOST="localhost:3100")
        payload = client.get("/api/auth/me/").json()
        self.assertIsNone(payload["user"])
        self.assertIsNone(payload["analytics_id"])

    def test_business_me_exposes_opaque_id(self):
        from matching.models import BusinessAccount

        user = get_user_model().objects.create_user(username="analytics-bme-test")
        BusinessAccount.objects.create(user=user)
        client = Client(HTTP_HOST="localhost:3200")
        client.force_login(user)
        client.cookies["porturun_business_session"] = client.cookies[
            "porturun_influencer_session"
        ].value
        payload = client.get("/api/business/auth/me/").json()
        self.assertEqual(payload["analytics_id"], current_analytics_id(user))


def consented(client):
    client.cookies[analytics.CONSENT_COOKIE] = "granted"
    return client


@override_settings(MATCHING_EMAIL_ENABLED=False)
class HookFiringTests(TestCase):
    def setUp(self):
        from creators.models import Channel, CreatorProfile
        from matching.models import BusinessAccount, Campaign, MatchOffer

        self.brand_user = get_user_model().objects.create_user(
            username="analytics-hook-business"
        )
        self.creator_user = get_user_model().objects.create_user(
            username="analytics-hook-creator"
        )
        self.business = BusinessAccount.objects.create(
            user=self.brand_user, status="EMAIL_CONFIRMED"
        )
        CreatorProfile.objects.create(user=self.creator_user)
        self.channel = Channel.objects.create(
            user=self.creator_user,
            youtube_id="analytics-hook-channel",
            next_sync_at=timezone.now() + timedelta(days=100),
        )
        self.campaign = Campaign.objects.create(
            business=self.business,
            brand="측정 브랜드",
            category="생활",
            objective="인지도",
            audience="무관",
            budget_min=1000000,
            budget_max=2000000,
            format="롱폼",
            schedule="협의",
            deliverables="영상 1건",
            rights="없음",
            status="RECEIVED",
            mode="DIRECT",
        )
        self.offer = MatchOffer.objects.create(
            campaign=self.campaign,
            channel=self.channel,
            status="SENT",
            source="BUSINESS_SOURCED",
            proposed_fee=1000000,
            expires_at=timezone.now() + timedelta(days=3),
        )
        self.brand = Client(HTTP_HOST="localhost:3200")
        self.brand.force_login(self.brand_user)
        self.brand.cookies["porturun_business_session"] = self.brand.cookies[
            "porturun_influencer_session"
        ].value
        self.creator = Client(HTTP_HOST="localhost:3100")
        self.creator.force_login(self.creator_user)

    def test_publish_campaign_fires_with_budget_props(self):
        fake = FakeClient()
        with patch.object(analytics, "_client", fake):
            response = consented(self.brand).post(
                f"/api/business/campaigns/{self.campaign.pk}/publish/",
                json.dumps({"publish": True}),
                content_type="application/json",
            )
        self.assertEqual(response.status_code, 200)
        names = [event for event, _ in fake.captures]
        self.assertIn("campaign_published", names)
        props = fake.captures[names.index("campaign_published")][1]["properties"]
        self.assertEqual(props["campaign_id"], str(self.campaign.pk))
        self.assertEqual(props["budget_min"], 1000000)
        self.assertEqual(props["surface"], "advertiser")
        self.assertEqual(props["role"], "business")

    def test_decline_fires_and_denied_consent_stays_silent(self):
        fake = FakeClient()
        with patch.object(analytics, "_client", fake):
            response = consented(self.creator).post(
                f"/api/matching/offers/{self.offer.pk}/action/",
                json.dumps({"action": "decline"}),
                content_type="application/json",
            )
        self.assertEqual(response.status_code, 200)
        names = [event for event, _ in fake.captures]
        self.assertIn("offer_declined", names)
        props = fake.captures[names.index("offer_declined")][1]["properties"]
        self.assertEqual(props["role"], "creator")
        self.assertEqual(props["offer_id"], str(self.offer.pk))

        silent = FakeClient()
        with patch.object(analytics, "_client", silent):
            self.creator.cookies[analytics.CONSENT_COOKIE] = "denied"
            self.creator.post(
                f"/api/matching/offers/{self.offer.pk}/action/",
                json.dumps({"action": "decline"}),
                content_type="application/json",
            )
        self.assertEqual(silent.captures, [])


@override_settings(
    KAKAO_APP_ID="123",
    KAKAO_REST_API_KEY="synthetic-rest",
    KAKAO_CLIENT_SECRET="synthetic-secret",
    KAKAO_ADMIN_KEY="synthetic-admin",
    KAKAO_IDENTITY_HMAC_KEY="test-hmac-key-with-at-least-32-characters",
    KAKAO_SIGNUP_TERMS_TAGS=["test_terms", "test_privacy"],
    MATCHING_EMAIL_ENABLED=False,
)
class AuthHookTests(TestCase):
    identity = {
        "subject_hash": "analytics-auth-subject",
        "name": "측정 사용자",
        "email": "",
        "phone": "",
        "signup_terms": [
            {
                "tag": "test_terms",
                "required": True,
                "agreed": True,
                "agreed_by": "KAUTH",
                "agreed_at": "2026-01-01T00:00:00Z",
            },
            {
                "tag": "test_privacy",
                "required": True,
                "agreed": True,
                "agreed_by": "KAUTH",
                "agreed_at": "2026-01-01T00:00:00Z",
            },
        ],
    }

    def begin(self, client):
        response = client.post("/api/auth/kakao/start/")
        self.assertEqual(response.status_code, 302)
        query = parse_qs(urlsplit(response.url).query)
        return query["state"][0]

    def callback(self, client, state):
        with patch(
            "accounts.views.kakao.exchange_code", return_value=dict(self.identity)
        ):
            return client.get(
                "/api/auth/kakao/callback/", {"state": state, "code": "synthetic"}
            )

    def test_signup_then_login_fire_distinct_events(self):
        fake = FakeClient()
        with patch.object(analytics, "_client", fake):
            browser = consented(Client(HTTP_HOST="localhost:3100"))
            first = self.callback(browser, self.begin(browser))
            self.assertEqual(first.status_code, 302)
            second_browser = consented(Client(HTTP_HOST="localhost:3100"))
            second = self.callback(second_browser, self.begin(second_browser))
            self.assertEqual(second.status_code, 302)
        names = [event for event, _ in fake.captures]
        self.assertEqual(names, ["auth_signed_up", "auth_logged_in"])
        for _, kwargs in fake.captures:
            self.assertEqual(kwargs["properties"]["method"], "kakao")
            self.assertEqual(kwargs["properties"]["surface"], "influencer")
        self.assertEqual(
            fake.captures[0][1]["distinct_id"], fake.captures[1][1]["distinct_id"]
        )
