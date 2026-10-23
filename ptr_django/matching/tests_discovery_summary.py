from datetime import timedelta
from unittest.mock import patch

from django.core.management import call_command
from django.db import connection
from django.test import TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from . import tests_home as home_tests
from .discovery_summary import read_summary, refresh_summaries, summary_key
from .home import home_data
from .models import BusinessAccount, CompanyDirectoryEntry, DiscoverySummary


class DiscoverySummaryTests(TransactionTestCase):
    setUp = home_tests.HomeTests.setUp
    company = home_tests.HomeTests.company
    observed_company = home_tests.HomeTests.observed_company

    def test_projection_matches_live_counts_for_ready_pending_and_owned_relations(self):
        from automation.models import AutomaticBrand, AutomaticEvidence

        from .home import feed_evidence, home_entries
        from .home_market import category_counts

        _, automatic = self.observed_company()
        automatic.product = "선크림"
        automatic.keywords = ["선크림"]
        automatic.excerpt = "영상에서 나온 이름 선크림 광고"
        automatic.save()
        other, (evidence,) = self.company("다른 기업", [("OBSERVE0001", "제작자", self.today)])
        evidence.candidate = automatic.candidate
        evidence.save(update_fields=["candidate"])
        brand = AutomaticBrand.objects.create(
            company=other,
            identity_key="summary-overlap",
            brand=other.name,
            verified_at=automatic.verified_at,
            expires_at=automatic.expires_at,
        )
        AutomaticEvidence.objects.create(
            evidence=evidence,
            candidate=automatic.candidate,
            brand=brand,
            product="세럼",
            excerpt="세럼 광고",
            verified_at=automatic.verified_at,
            expires_at=automatic.expires_at,
        )
        # A previous-slot bulk write leaves one relation requiring classification.
        AutomaticEvidence.objects.filter(pk=automatic.pk).update(product="선 크림")
        business = BusinessAccount.objects.create(user=self.user, name="내 기업")
        CompanyDirectoryEntry.objects.filter(pk=other.pk).update(linked_business=business)
        refresh_summaries(force=True)
        for user in (None, self.user):
            snapshot = read_summary(user)
            expected = home_data(user, "analysis")["market"]
            self.assertEqual(
                snapshot["market"],
                {key: expected[key] for key in ("videos", "channels", "advertisers")},
            )
            self.assertEqual(
                snapshot["categories"], category_counts(feed_evidence(home_entries(user)))
            )
            beauty = next(row for row in snapshot["categories"] if row["id"] == "beauty")
            self.assertEqual((beauty["videos"], beauty["channels"]), (1, 1))

    def test_cached_directory_ids_recheck_visibility_and_invalidate_on_publication(self):
        from .models import CompanyAdvertisingEvidence

        first, _ = self.company("첫 기업", [("SUMMARY0001", "채널", self.today)])
        path = "/api/matching/advertisers/"
        self.assertEqual(self.client.get(path, {"counts_only": "1"}).json()["total"], 1)
        self.assertEqual(self.client.get(path).json()["total"], 1)
        CompanyDirectoryEntry.objects.filter(pk=first.pk).update(status="HIDDEN")
        self.assertEqual(self.client.get(path).json()["advertisers"], [])
        second, _ = self.company("새 기업", [("SUMMARY0002", "채널", self.today)])
        self.assertEqual(self.client.get(path).json()["advertisers"][0]["id"], str(second.pk))
        CompanyAdvertisingEvidence.objects.filter(entry=second).delete()
        # A manually published directory entry remains eligible without a video.
        self.assertEqual(self.client.get(path, {"counts_only": "1"}).json()["total"], 1)

    def test_snapshot_matches_current_market_and_directory_without_card_loading(self):
        self.company("첫 브랜드", [("SUMMARY0001", "채널", self.today)])
        self.company("다른 브랜드", [("SUMMARY0001", "채널", self.today)])
        self.company("영상 없는 기업")
        self.company("비공개", [("SUMMARY0002", "채널", self.today)], False)
        refresh_summaries(force=True)
        expected = home_data(self.user, "analysis")["market"]
        snapshot = read_summary(self.user)
        self.assertEqual(
            snapshot["market"],
            {key: expected[key] for key in ("videos", "channels", "advertisers")},
        )
        self.assertEqual(snapshot["market"]["videos"], 1)
        self.assertEqual(snapshot["directory_advertisers"], 3)
        with CaptureQueriesContext(connection) as queries:
            for _ in range(10):
                self.assertEqual(read_summary(self.user), snapshot)
        self.assertEqual(len(queries), 20)
        self.assertTrue(
            all("matching_companyadvertisingevidence" not in query["sql"] for query in queries)
        )
        response = self.client.get("/api/matching/summary/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["summary"], snapshot)
        self.assertEqual(response["Cache-Control"], "private, no-store")
        me = self.client.get("/api/auth/me/").json()
        self.assertEqual(me["discovery_summary"], snapshot)

    def test_own_business_scope_preserves_distinct_video_and_directory_counts(self):
        owned, _ = self.company("내 기업", [("SUMMARY0001", "채널", self.today)])
        self.company("다른 기업", [("SUMMARY0001", "채널", self.today)])
        business = BusinessAccount.objects.create(user=self.user, name="내 기업")
        CompanyDirectoryEntry.objects.filter(pk=owned.pk).update(linked_business=business)
        refresh_summaries(force=True)
        mine = read_summary(self.user)
        self.assertEqual(mine["market"]["videos"], 1)
        self.assertEqual(mine["market"]["advertisers"], 1)
        self.assertEqual(mine["directory_advertisers"], 1)
        self.assertEqual(
            DiscoverySummary.objects.get(key=summary_key([])).payload["directory_advertisers"], 2
        )

    def test_missing_expired_and_future_snapshots_do_not_become_fake_zero(self):
        self.assertIsNone(read_summary(self.user))
        refresh_summaries(force=True)
        DiscoverySummary.objects.update(computed_at=timezone.now() - timedelta(minutes=6))
        self.assertIsNone(read_summary(self.user))
        self.assertIsNone(self.client.get("/api/matching/summary/").json()["summary"])
        DiscoverySummary.objects.update(computed_at=timezone.now() + timedelta(minutes=1))
        self.assertIsNone(read_summary(self.user))

    def test_refresh_publishes_atomically_and_keeps_last_success_on_failure(self):
        self.company("첫 기업", [("SUMMARY0001", "채널", self.today)])
        refresh_summaries(force=True)
        previous = read_summary(self.user)
        self.company("둘째 기업", [("SUMMARY0002", "채널", self.today)])
        with patch("matching.home_market.category_counts", side_effect=RuntimeError("synthetic")):
            with self.assertRaises(RuntimeError):
                refresh_summaries(force=True)
        self.assertEqual(read_summary(self.user), previous)
        # The failed worker also released its cross-slot advisory lock.
        call_command("refresh_discovery_summary")
        self.assertEqual(read_summary(self.user)["market"]["videos"], 2)

    def test_counter_paths_do_not_hydrate_advertiser_or_video_cards(self):
        self.company("집계 기업", [("SUMMARY0001", "채널", self.today)])
        with patch("matching.advertisers.advertiser_data", side_effect=AssertionError("card")):
            count = self.client.get("/api/matching/advertisers/?counts_only=1&keyword=집계").json()
            self.assertEqual(count["total"], 1)
        with patch(
            "matching.home_candidates.current_video_groups", side_effect=AssertionError("card")
        ):
            count = self.client.get("/api/matching/videos/?counts_only=1").json()
            self.assertEqual(count["total"], 1)

    def test_unverified_and_wrong_surface_cannot_read_summary(self):
        refresh_summaries(force=True)
        response = self.client.get("/api/matching/summary/", HTTP_HOST="localhost:3200")
        self.assertEqual(response.status_code, 404)
        from creators.models import Channel

        Channel.objects.filter(user=self.user).update(status="PAUSED")
        self.assertEqual(self.client.get("/api/matching/summary/").status_code, 403)
        self.assertIsNone(self.client.get("/api/auth/me/").json()["discovery_summary"])
