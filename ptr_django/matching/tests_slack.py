import json
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from .models import BusinessAccount, OperatorAlert
from .slack import dispatch_slack_alerts, queue_business_alert


class FakeResponse:
    def __init__(self, payload, status_code=200, headers=None):
        self.payload = payload
        self.status_code = status_code
        self.headers = headers or {}

    def json(self):
        return self.payload


class SlackOperatorAlertTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(username="slack-business")
        self.business = BusinessAccount.objects.create(
            user=user,
            name="Slack에 보이면 안 되는 광고주",
            website="https://private.example.com",
            representative="비공개 담당자",
            login_email="private@example.com",
            contact_phone="01012345678",
            contact_email="private@example.com",
        )
        self.occurred_at = timezone.now()

    def test_disabled_configuration_does_not_create_backlog(self):
        self.assertIsNone(
            queue_business_alert(
                self.business,
                OperatorAlert.Kind.BUSINESS_WAITLIST,
                self.occurred_at,
            )
        )
        self.assertFalse(OperatorAlert.objects.exists())

    @override_settings(SLACK_NOTIFICATIONS_ENABLED=True)
    def test_event_key_makes_queue_idempotent(self):
        for _ in range(2):
            queue_business_alert(
                self.business,
                OperatorAlert.Kind.BUSINESS_WAITLIST,
                self.occurred_at,
            )
        self.assertEqual(OperatorAlert.objects.count(), 1)

    @override_settings(
        SLACK_NOTIFICATIONS_ENABLED=True,
        SLACK_BOT_TOKEN="xoxb-test-secret",
        SLACK_SIGNUP_CHANNEL_ID="C123OPS",
        PUBLIC_SITE_URL="https://porturun.example",
    )
    def test_messages_are_threaded_without_personal_data(self):
        queue_business_alert(
            self.business,
            OperatorAlert.Kind.BUSINESS_WAITLIST,
            self.occurred_at,
        )
        queue_business_alert(
            self.business,
            OperatorAlert.Kind.BUSINESS_APPROVED,
            self.occurred_at + timedelta(minutes=1),
        )
        responses = [
            FakeResponse({"ok": True, "channel": "C123OPS", "ts": "100.001"}),
            FakeResponse({"ok": True, "channel": "C123OPS", "ts": "100.002"}),
        ]
        with patch("matching.slack.requests.post", side_effect=responses) as post:
            self.assertEqual(dispatch_slack_alerts(), 2)

        first_payload = post.call_args_list[0].kwargs["json"]
        second_payload = post.call_args_list[1].kwargs["json"]
        self.assertNotIn("thread_ts", first_payload)
        self.assertEqual(second_payload["thread_ts"], "100.001")
        self.assertEqual(first_payload["channel"], "C123OPS")
        serialized = json.dumps([first_payload, second_payload], ensure_ascii=False)
        for secret in [
            self.business.name,
            self.business.website,
            self.business.representative,
            self.business.login_email,
            self.business.contact_phone,
            self.business.contact_email,
        ]:
            self.assertNotIn(secret, serialized)
        self.assertNotIn("xoxb-test-secret", serialized)
        self.assertEqual(OperatorAlert.objects.filter(status=OperatorAlert.Status.SENT).count(), 2)

    @override_settings(
        SLACK_NOTIFICATIONS_ENABLED=True,
        SLACK_BOT_TOKEN="xoxb-test-secret",
        SLACK_SIGNUP_CHANNEL_ID="C123OPS",
    )
    def test_rate_limit_uses_retry_after(self):
        alert = queue_business_alert(
            self.business,
            OperatorAlert.Kind.BUSINESS_WAITLIST,
            self.occurred_at,
        )
        before = timezone.now()
        response = FakeResponse({}, status_code=429, headers={"Retry-After": "17"})
        with patch("matching.slack.requests.post", return_value=response):
            dispatch_slack_alerts()
        alert.refresh_from_db()
        self.assertEqual(alert.status, OperatorAlert.Status.PENDING)
        self.assertEqual(alert.attempts, 1)
        self.assertEqual(alert.last_error_code, "ratelimited")
        self.assertGreaterEqual(alert.next_attempt_at, before + timedelta(seconds=17))

    @override_settings(
        SLACK_NOTIFICATIONS_ENABLED=True,
        SLACK_BOT_TOKEN="xoxb-test-secret",
        SLACK_SIGNUP_CHANNEL_ID="C123OPS",
    )
    def test_permanent_error_is_visible_without_response_body(self):
        alert = queue_business_alert(
            self.business,
            OperatorAlert.Kind.BUSINESS_WAITLIST,
            self.occurred_at,
        )
        response = FakeResponse({"ok": False, "error": "missing_scope", "detail": "private"})
        with (
            patch("matching.slack.requests.post", return_value=response),
            patch("matching.slack.sentry_sdk.capture_message") as capture,
        ):
            dispatch_slack_alerts()
        alert.refresh_from_db()
        self.assertEqual(alert.status, OperatorAlert.Status.FAILED)
        self.assertEqual(alert.last_error_code, "missing_scope")
        self.assertNotIn("private", alert.last_error_code)
        capture.assert_called_once()

    @override_settings(
        SLACK_NOTIFICATIONS_ENABLED=True,
        SLACK_BOT_TOKEN="xoxb-test-secret",
        SLACK_SIGNUP_CHANNEL_ID="C123OPS",
    )
    @override_settings(
        SLACK_NOTIFICATIONS_ENABLED=True,
        SLACK_BOT_TOKEN="[REDACTED]",
        SLACK_SIGNUP_CHANNEL_ID="C123OPS",
    )
    def test_unexpected_error_fails_one_alert_and_continues_with_others(self):
        other_user = get_user_model().objects.create_user(username="slack-business-2")
        other = BusinessAccount.objects.create(user=other_user, login_email="other@example.com")
        poisoned = queue_business_alert(
            self.business,
            OperatorAlert.Kind.BUSINESS_WAITLIST,
            self.occurred_at,
        )
        healthy = queue_business_alert(
            other,
            OperatorAlert.Kind.BUSINESS_WAITLIST,
            self.occurred_at,
        )
        with (
            patch(
                "matching.slack._post_message",
                side_effect=[RuntimeError("boom"), {"ok": True, "ts": "100.009"}],
            ),
            patch("matching.slack.sentry_sdk.capture_message") as capture,
        ):
            self.assertEqual(dispatch_slack_alerts(), 2)
        poisoned.refresh_from_db()
        healthy.refresh_from_db()
        self.assertEqual(poisoned.status, OperatorAlert.Status.FAILED)
        self.assertEqual(poisoned.last_error_code, "unexpected_error")
        self.assertEqual(healthy.status, OperatorAlert.Status.SENT)
        capture.assert_called_once()

    @override_settings(
        SLACK_NOTIFICATIONS_ENABLED=True,
        SLACK_BOT_TOKEN="[REDACTED]",
        SLACK_SIGNUP_CHANNEL_ID="C123OPS",
    )
    def test_failed_event_blocks_later_events_in_the_same_thread(self):
        first = queue_business_alert(
            self.business,
            OperatorAlert.Kind.BUSINESS_WAITLIST,
            self.occurred_at,
        )
        second = queue_business_alert(
            self.business,
            OperatorAlert.Kind.BUSINESS_APPROVED,
            self.occurred_at + timedelta(minutes=1),
        )
        response = FakeResponse({"ok": False, "error": "missing_scope"})
        with (
            patch("matching.slack.requests.post", return_value=response) as post,
            patch("matching.slack.sentry_sdk.capture_message"),
        ):
            dispatch_slack_alerts()
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual(first.status, OperatorAlert.Status.FAILED)
        self.assertEqual(second.status, OperatorAlert.Status.PENDING)
        post.assert_called_once()


class UnlinkedPitchAlertTests(TestCase):
    def setUp(self):
        from creators.models import Channel

        from .models import CompanyDirectoryEntry, MatchOffer

        self.user = get_user_model().objects.create_user(username="private-creator")
        self.channel = Channel.objects.create(
            user=self.user, youtube_id="private-channel", next_sync_at=timezone.now()
        )
        self.entry = CompanyDirectoryEntry.objects.create(
            name="PRIVATE BRAND", website="https://private.example"
        )
        self.offer = MatchOffer.objects.create(
            advertiser=self.entry,
            channel=self.channel,
            source="CREATOR_PITCHED",
            status="APPLIED",
            creator_fee=123456,
            ppl_type="SIMPLE",
            idea="PRIVATE IDEA",
            delivery_consented_at=timezone.now(),
        )

    def queue(self):
        from .slack import queue_unlinked_pitch_alert

        return queue_unlinked_pitch_alert(self.offer)

    def test_disabled_destination_is_durable_visible_and_idempotent(self):
        alert = self.queue()
        self.assertEqual(alert.status, "BLOCKED")
        self.assertIsNone(alert.business_id)
        self.assertEqual(self.queue().pk, alert.pk)
        with patch("matching.slack.requests.post") as post:
            self.assertEqual(dispatch_slack_alerts(), 0)
            post.assert_not_called()
        from django.contrib import admin

        from .admin import OperatorAlertAdmin

        display = OperatorAlertAdmin(OperatorAlert, admin.site)
        self.assertIn("설정 대기", display.delivery_configuration(alert))
        self.assertIn(str(self.offer.pk), display.offer_link(alert))
        self.assertEqual(display.business_link(alert), "—")

    @override_settings(
        SLACK_PROPOSAL_NOTIFICATIONS_ENABLED=True,
        SLACK_BOT_TOKEN="synthetic-token",
        SLACK_PROPOSAL_CHANNEL_ID="",
    )
    def test_missing_channel_cannot_send_or_fall_back_to_signup_channel(self):
        with override_settings(SLACK_SIGNUP_CHANNEL_ID="CSIGNUP"):
            alert = self.queue()
            with patch("matching.slack.requests.post") as post:
                self.assertEqual(dispatch_slack_alerts(), 0)
                post.assert_not_called()
            self.assertEqual(alert.status, "BLOCKED")

    def test_queue_excludes_linked_delivered_closed_and_other_sources(self):
        for field, value in (
            ("source", "OPERATOR_SOURCED"),
            ("delivered_at", timezone.now()),
            ("closed_at", timezone.now()),
        ):
            original = getattr(self.offer, field)
            setattr(self.offer, field, value)
            self.assertIsNone(self.queue())
            setattr(self.offer, field, original)
        business = BusinessAccount.objects.create(user=self.user, name="MEMBER")
        self.entry.linked_business = business
        self.assertIsNone(self.queue())

    def test_database_enforces_event_target(self):
        from django.db import IntegrityError, transaction

        for data in (
            {"kind": "UNLINKED_PITCH"},
            {"kind": "BUSINESS_STARTED", "offer": self.offer},
        ):
            with self.subTest(data=data), self.assertRaises(IntegrityError), transaction.atomic():
                OperatorAlert.objects.create(
                    event_key=str(data), thread_key="invalid", occurred_at=timezone.now(), **data
                )

    @override_settings(
        SLACK_PROPOSAL_NOTIFICATIONS_ENABLED=True,
        SLACK_BOT_TOKEN="synthetic-token",
        SLACK_PROPOSAL_CHANNEL_ID="CPROPOSAL",
        PUBLIC_SITE_URL="https://porturun.example",
    )
    def test_blocked_event_resumes_with_private_minimal_payload_once(self):
        with override_settings(SLACK_PROPOSAL_NOTIFICATIONS_ENABLED=False):
            alert = self.queue()
        response = FakeResponse({"ok": True, "channel": "CPROPOSAL", "ts": "200.001"})
        with patch("matching.slack.requests.post", return_value=response) as post:
            self.assertEqual(dispatch_slack_alerts(), 1)
            self.assertEqual(dispatch_slack_alerts(), 0)
            payload = post.call_args.kwargs["json"]
            self.assertEqual(payload["channel"], "CPROPOSAL")
            self.assertEqual(payload["client_msg_id"], str(alert.pk))
            self.assertIn(str(self.offer.pk), json.dumps(payload))
            for private in (
                "PRIVATE BRAND",
                "private-creator",
                "private-channel",
                "PRIVATE IDEA",
                "123456",
                "private.example",
            ):
                self.assertNotIn(private, json.dumps(payload))
        alert.refresh_from_db()
        self.assertEqual(alert.status, "SENT")
        self.offer.refresh_from_db()
        self.assertIsNone(self.offer.delivered_at)
        self.assertEqual(self.offer.status, "APPLIED")

    @override_settings(
        SLACK_PROPOSAL_NOTIFICATIONS_ENABLED=True,
        SLACK_BOT_TOKEN="synthetic-token",
        SLACK_PROPOSAL_CHANNEL_ID="CPROPOSAL",
    )
    def test_failed_delivery_retries_same_event_and_client_message_id(self):
        alert = self.queue()
        with patch(
            "matching.slack.requests.post",
            return_value=FakeResponse({}, 429, {"Retry-After": "10"}),
        ) as post:
            dispatch_slack_alerts()
            first_payload = post.call_args.kwargs["json"]
        alert.refresh_from_db()
        self.assertEqual(alert.attempts, 1)
        self.assertEqual(alert.status, "PENDING")
        self.assertEqual(alert.last_error_code, "ratelimited")
        OperatorAlert.objects.filter(pk=alert.pk).update(
            next_attempt_at=timezone.now() - timedelta(seconds=1)
        )
        with patch(
            "matching.slack.requests.post", return_value=FakeResponse({"ok": True, "ts": "300.1"})
        ) as post:
            dispatch_slack_alerts()
            self.assertEqual(
                post.call_args.kwargs["json"]["client_msg_id"], first_payload["client_msg_id"]
            )
        self.assertEqual(OperatorAlert.objects.count(), 1)

    @override_settings(
        SLACK_PROPOSAL_NOTIFICATIONS_ENABLED=True,
        SLACK_BOT_TOKEN="synthetic-token",
        SLACK_PROPOSAL_CHANNEL_ID="CPROPOSAL",
    )
    def test_changed_destination_does_not_mark_pending_event_sent(self):
        alert = self.queue()
        with (
            override_settings(SLACK_PROPOSAL_CHANNEL_ID=""),
            patch("matching.slack.requests.post") as post,
        ):
            self.assertEqual(dispatch_slack_alerts(), 0)
            post.assert_not_called()
        alert.refresh_from_db()
        self.assertEqual(alert.status, "PENDING")
        self.assertIsNone(alert.sent_at)


@override_settings(
    SLACK_PROPOSAL_NOTIFICATIONS_ENABLED=True,
    SLACK_BOT_TOKEN="synthetic-token",
    SLACK_PROPOSAL_CHANNEL_ID="CPROPOSAL",
)
class UnlinkedAlertConcurrencyTests(TransactionTestCase):
    setUp = UnlinkedPitchAlertTests.setUp
    queue = UnlinkedPitchAlertTests.queue

    def test_two_workers_lock_one_event_without_duplicate_send(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event

        from django.db import close_old_connections

        alert = self.queue()
        entered, release = Event(), Event()

        def response(*args, **kwargs):
            entered.set()
            if not release.wait(5):
                raise RuntimeError("synthetic worker synchronization timeout")
            return FakeResponse({"ok": True, "ts": "400.1"})

        def dispatch():
            close_old_connections()
            try:
                return dispatch_slack_alerts()
            finally:
                close_old_connections()

        with patch("matching.slack.requests.post", side_effect=response) as post:
            with ThreadPoolExecutor(max_workers=2) as pool:
                first = pool.submit(dispatch)
                try:
                    self.assertTrue(entered.wait(5))
                    self.assertEqual(pool.submit(dispatch).result(timeout=5), 0)
                finally:
                    release.set()
                self.assertEqual(first.result(timeout=5), 1)
            self.assertEqual(post.call_count, 1)
        alert.refresh_from_db()
        self.assertEqual(alert.status, "SENT")
