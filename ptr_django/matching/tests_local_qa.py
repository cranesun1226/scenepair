"""로컬 QA 시드가 역할 경계와 재실행 가능성을 유지하는지 검증한다."""

import io
import secrets
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, TestCase, override_settings

from accounts.services import withdraw_user
from automation.models import CollectionJob
from config.admin_test_utils import force_admin_login
from creators.models import Channel

from .models import Block, BusinessAccount, CompanyDirectoryEntry, MatchOffer, Report


@override_settings(DEBUG=True)
class LocalQaTests(TestCase):
    def setUp(self):
        self.password = secrets.token_urlsafe(20)

    def seed(self):
        with patch.dict("os.environ", {"QA_ACCOUNT_PASSWORD": self.password}):
            call_command("seed_local_qa", stdout=io.StringIO())

    def test_enrichment_error_fixtures_are_terminal_inactive_and_repeatable(self):
        self.seed()
        self.seed()
        jobs = CollectionJob.objects.filter(options__qa_fixture="enrichment-error")
        self.assertEqual(
            set(jobs.values_list("status", "reason")),
            {("PARTIAL", "budget_exhausted"), ("FAILED", "forbidden")},
        )
        self.assertEqual(jobs.count(), 2)
        self.assertFalse(jobs.exclude(active_key=None).exists())
        self.assertFalse(jobs.exclude(lease_token=None).exists())
        from automation.collection import clean_stats

        for job in jobs:
            self.assertEqual(clean_stats(job.stats), job.stats)
            self.assertEqual(job.stats, {"api_calls": 3, "search_calls": 0, "videos": 1})

    def test_seed_clears_only_alerts_for_qa_owned_offers(self):
        from django.utils import timezone

        from matching.models import OperatorAlert

        self.seed()
        qa_offer = MatchOffer.objects.filter(
            channel__user__username="qa-local-creator-main"
        ).first()
        qa_alert = OperatorAlert.objects.create(
            kind="UNLINKED_PITCH",
            offer=qa_offer,
            event_key="qa-pitch",
            thread_key="qa-pitch",
            occurred_at=timezone.now(),
            status="BLOCKED",
        )
        user = get_user_model().objects.create_user(username="unrelated-creator")
        channel = Channel.objects.create(
            user=user, youtube_id="unrelated-channel", next_sync_at=timezone.now()
        )
        entry = CompanyDirectoryEntry.objects.create(
            name="unrelated", website="https://unrelated.example"
        )
        offer = MatchOffer.objects.create(
            advertiser=entry,
            channel=channel,
            source="CREATOR_PITCHED",
            status="APPLIED",
            creator_fee=500000,
            ppl_type="SIMPLE",
        )
        unrelated = OperatorAlert.objects.create(
            kind="UNLINKED_PITCH",
            offer=offer,
            event_key="unrelated-pitch",
            thread_key="unrelated-pitch",
            occurred_at=timezone.now(),
            status="BLOCKED",
        )
        self.seed()
        self.assertFalse(OperatorAlert.objects.filter(pk=qa_alert.pk).exists())
        self.assertTrue(OperatorAlert.objects.filter(pk=unrelated.pk, offer=offer).exists())
        self.assertTrue(MatchOffer.objects.filter(pk=offer.pk).exists())

    def test_seed_is_repeatable_and_keeps_unrelated_data(self):
        unrelated = get_user_model().objects.create_user(username="unrelated")
        self.seed()
        self.assertEqual(
            BusinessAccount.objects.filter(user__username__startswith="qa-local-").count(), 2
        )
        self.assertEqual(Channel.objects.filter(user__username="qa-local-creator-main").count(), 16)
        self.assertEqual(
            CompanyDirectoryEntry.objects.filter(
                linked_business__user__username="qa-local-business-main"
            ).count(),
            1,
        )
        self.assertEqual(
            MatchOffer.objects.filter(
                advertiser__linked_business__user__username="qa-local-business-main"
            ).count(),
            17,
        )
        self.assertEqual(
            set(MatchOffer.objects.values_list("status", flat=True)), set(MatchOffer.Status.values)
        )
        self.assertEqual(Report.objects.filter(status="PENDING").count(), 1)
        self.assertEqual(Block.objects.filter(user__username="qa-local-creator-main").count(), 0)
        self.assertEqual(
            set(MatchOffer.objects.filter(status="CONFIRMED").values_list("progress", flat=True)),
            {"BRIEF", "PRODUCTION", "REVIEW", "SCHEDULED", "LIVE", "SETTLED"},
        )
        self.seed()
        self.assertTrue(get_user_model().objects.filter(pk=unrelated.pk).exists())
        self.assertEqual(
            CompanyDirectoryEntry.objects.filter(
                linked_business__user__username="qa-local-business-main"
            ).count(),
            1,
        )
        self.assertTrue(
            get_user_model()
            .objects.get(username="qa-local-operator-manager")
            .has_perm("matching.change_matchoffer")
        )
        self.assertFalse(
            get_user_model()
            .objects.get(username="qa-local-operator-viewer")
            .has_perm("matching.change_matchoffer")
        )

    def test_login_and_role_surfaces(self):
        self.seed()
        creator = Client(HTTP_HOST="localhost:3100", enforce_csrf_checks=True)
        page = creator.get("/api/qa/login/")
        self.assertEqual(page.status_code, 200)
        self.assertIn("porturun_influencer_csrf", creator.cookies)
        result = creator.post(
            "/api/qa/login/",
            {"username": "qa-local-creator-main", "password": self.password},
            HTTP_X_CSRFTOKEN=creator.cookies["porturun_influencer_csrf"].value,
        )
        self.assertEqual(result.status_code, 302)
        self.assertIsNotNone(creator.get("/api/auth/me/").json()["user"])
        self.assertEqual(creator.get("/api/business/creators/").status_code, 404)

        business = Client(HTTP_HOST="localhost:3200")
        response = business.post(
            "/api/business/auth/login/",
            data='{"email":"qa-local-business-main@example.test","password":"'
            + self.password
            + '"}',
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertIsNotNone(business.get("/api/business/auth/me/").json()["business"])
        self.assertGreaterEqual(business.get("/api/business/creators/").json()["total"], 1)
        self.assertEqual(business.get("/api/business/offers/").status_code, 200)

        operator = Client(HTTP_HOST="localhost:8100")
        force_admin_login(
            operator, get_user_model().objects.get(username="qa-local-operator-manager")
        )
        self.assertEqual(operator.get("/vhxnfjsqnwkehlwk!/").status_code, 200)

    def test_onboarding_creators_stay_verified_without_registered_prices_after_reseed(self):
        for _ in range(2):
            self.seed()
            for browser in ("chrome", "webkit"):
                user = get_user_model().objects.get(
                    username=f"qa-local-creator-onboarding-{browser}"
                )
                client = Client(HTTP_HOST="localhost:3100")
                client.force_login(user)
                session = client.get("/api/auth/me/").json()
                self.assertTrue(session["verified"])
                self.assertFalse(session["matching_onboarded"])
                self.assertFalse(session["matching_setup"])
                self.assertEqual(user.channel_set.count(), 1)
                self.assertFalse(user.channel_set.get().collaboration.prices.exists())

    def test_debug_only_login_and_password_requirement(self):
        with patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(CommandError):
                call_command("seed_local_qa", stdout=io.StringIO())
        self.assertEqual(Client(HTTP_HOST="localhost:3200").get("/api/qa/login/").status_code, 404)
        with override_settings(DEBUG=False):
            self.assertEqual(
                Client(HTTP_HOST="localhost:3100").get("/api/qa/login/").status_code, 404
            )
            with patch.dict("os.environ", {"QA_ACCOUNT_PASSWORD": self.password}):
                with self.assertRaises(CommandError):
                    call_command("seed_local_qa", stdout=io.StringIO())

    def test_withdrawn_empty_creator_can_be_reseeded(self):
        self.seed()
        user = get_user_model().objects.get(username="qa-local-creator-empty")
        withdraw_user(user.pk)
        self.assertFalse(get_user_model().objects.get(pk=user.pk).is_active)
        self.seed()
        user.refresh_from_db()
        self.assertTrue(user.is_active)
        self.assertTrue(user.check_password(self.password))
