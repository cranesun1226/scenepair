import io
import json
import uuid
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.utils import timezone

from .channel_candidates import claim_channels, complete_channel, register
from .models import CollectionJob, YouTubeChannelCandidate


def channel(n):
    return "UC" + str(n).zfill(22)


class ChannelCandidateTests(TestCase):
    def test_known_paid_channels_keep_daily_priority_over_bulk_seeds(self):
        register([{"channel_id": channel(i), "language_hint": "ko"} for i in range(50)], "workbook")
        register([{"channel_id": channel(40), "language_hint": "ko"}], "existing-paid")
        item = YouTubeChannelCandidate.objects.get(pk=channel(40))
        self.assertEqual((item.source, item.priority), ("workbook", 0))
        first = claim_channels()[0]
        self.assertEqual(first["channel_id"], channel(40))
        complete_channel({**first, "state": "complete", "backfill": True})
        YouTubeChannelCandidate.objects.filter(pk=channel(40)).update(
            next_scan_at=timezone.now() - timedelta(seconds=1)
        )
        self.assertEqual(claim_channels()[0]["channel_id"], channel(40))

    def test_import_deduplicates_and_keeps_progress(self):
        register(
            [{"channel_id": channel(1)}, {"channel_id": channel(1), "language_hint": "ko"}],
            "workbook",
        )
        item = YouTubeChannelCandidate.objects.get()
        self.assertEqual(item.language_hint, "ko")
        item.last_scan_at = timezone.now()
        item.save()
        register([{"channel_id": channel(1)}], "search")
        item.refresh_from_db()
        self.assertEqual(item.source, "workbook")
        self.assertEqual(item.language_hint, "ko")
        self.assertIsNotNone(item.last_scan_at)
        self.assertEqual(YouTubeChannelCandidate.objects.count(), 1)

    def test_claim_includes_unknown_and_reclaims_expired_reservation(self):
        register(
            [{"channel_id": channel(i), "language_hint": "ko"} for i in range(25)]
            + [{"channel_id": channel(100)}],
            "workbook",
        )
        first, second = claim_channels(limit=20), claim_channels(limit=20)
        self.assertEqual((len(first), len(second)), (20, 6))
        self.assertEqual(claim_channels(), [])
        self.assertFalse(set(r["channel_id"] for r in first) & set(r["channel_id"] for r in second))
        YouTubeChannelCandidate.objects.filter(channel_id=first[0]["channel_id"]).update(
            claim_until=timezone.now() - timedelta(seconds=1)
        )
        self.assertEqual(claim_channels()[0]["channel_id"], first[0]["channel_id"])

    def test_partial_feed_refills_without_reclaiming_running_channel(self):
        register([{"channel_id": channel(i), "language_hint": "ko"} for i in range(4)], "workbook")
        first = claim_channels(limit=2)
        pending = first[0]["channel_id"]
        YouTubeChannelCandidate.objects.filter(channel_id=pending).update(
            claim_until=timezone.now()
        )
        refill = claim_channels(limit=1, exclude=[pending])
        self.assertEqual(len(refill), 1)
        self.assertNotEqual(refill[0]["channel_id"], pending)

    def test_progress_is_idempotent_and_stale_token_cannot_complete(self):
        register([{"channel_id": channel(1), "language_hint": "ko"}], "workbook")
        body = {**claim_channels()[0], "state": "complete", "backfill": True}
        self.assertEqual(complete_channel({**body, "token": str(uuid.uuid4())}), 0)
        self.assertEqual(complete_channel(body), 1)
        self.assertEqual(complete_channel(body), 0)
        self.assertIsNotNone(YouTubeChannelCandidate.objects.get().last_backfill_at)
        self.assertEqual(claim_channels(), [])

    def test_malformed_batch_creates_nothing_and_command_rejects_contacts(self):
        with self.assertRaises(ValidationError):
            register([{"channel_id": channel(1)}, {"channel_id": "invalid"}], "workbook")
        self.assertFalse(YouTubeChannelCandidate.objects.exists())
        with patch(
            "sys.stdin",
            io.StringIO(json.dumps({"channel_id": channel(1), "email": "private@example.invalid"})),
        ):
            with self.assertRaises(CommandError):
                call_command("import_youtube_channels", input="-")

    @override_settings(
        ADVERTISER_RESEARCH_ENABLED=True,
        ADVERTISER_RESEARCH_TOKEN="synthetic-channel-token-0123456789012345",
        ADVERTISER_AUTOMATIC_ENABLED=True,
    )
    def test_feed_requires_live_lease_and_does_not_create_member_channels(self):
        operator = get_user_model().objects.create_superuser(
            "seed-operator", "operator@example.invalid", "synthetic"
        )
        job = CollectionJob.objects.create(
            requested_by=operator,
            kind="automatic",
            status="RUNNING",
            lease_token=uuid.uuid4(),
            lease_until=timezone.now() + timedelta(minutes=5),
        )
        register([{"channel_id": channel(1), "language_hint": "ko"}], "workbook")
        url = "/internal/advertiser-research/v1/channel-candidates/"
        body = {"job_id": str(job.pk), "lease_token": str(job.lease_token)}
        self.assertEqual(
            self.client.post(url, json.dumps(body), content_type="application/json").status_code,
            403,
        )
        response = self.client.post(
            url,
            json.dumps(body),
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer synthetic-channel-token-0123456789012345",
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["channels"][0]["channel_id"], channel(1))
        from creators.models import Channel

        self.assertEqual(Channel.objects.count(), 0)
        job.lease_until = timezone.now() - timedelta(seconds=1)
        job.save()
        self.assertEqual(
            self.client.post(
                url,
                json.dumps(body),
                content_type="application/json",
                HTTP_AUTHORIZATION="Bearer synthetic-channel-token-0123456789012345",
            ).status_code,
            409,
        )
