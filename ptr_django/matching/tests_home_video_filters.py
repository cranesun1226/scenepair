from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from automation.models import VideoSnapshot

from . import tests_home as fixtures
from .models import AdvertisingCandidate, CompanyAdvertisingEvidence


class HomeVideoFilterTests(TestCase):
    setUp = fixtures.HomeTests.setUp
    company = fixtures.HomeTests.company

    def video(self, index, days=0, views=100):
        video_id = f"FILTER{index:05d}"
        entry, (evidence,) = self.company(
            f"필터 브랜드 {index}", [(video_id, "필터 채널", self.today)]
        )
        evidence.published_on = self.today - timedelta(days=days) if days is not None else None
        candidate = AdvertisingCandidate.objects.create(
            video_id=video_id, url=evidence.url, collected_at=timezone.now()
        )
        evidence.candidate = candidate
        evidence.save()
        snapshot = VideoSnapshot.objects.create(
            candidate=candidate,
            available=True,
            paid_promotion=True,
            fetched_at=timezone.now(),
            expires_at=timezone.now() + timedelta(days=30),
            payload={"views": views} if views is not None else {},
        )
        return evidence, snapshot

    def results(self, **params):
        response = self.client.get("/api/matching/videos/", params)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def test_views_are_sorted_before_paging_and_unknown_is_after_zero(self):
        for i, count in enumerate((100, None, 900, 0, 500)):
            self.video(i, days=i, views=count)
        result = self.results(ordering="views", limit=2)
        self.assertEqual(result["total"], 5)
        self.assertEqual([row["view_count"] for row in result["videos"]], [900, 500])
        rest = self.results(ordering="views", limit=3, offset=2)
        self.assertEqual([row["view_count"] for row in rest["videos"]], [100, 0, None])
        latest = self.results()
        self.assertEqual(latest["videos"][0]["view_count"], 100)
        self.assertEqual(latest["ordering"], "latest")

    def test_period_includes_today_and_boundary_and_excludes_undated_future(self):
        for i, age in enumerate((0, 6, 7, 29, 30, None, -1)):
            self.video(i, days=age)
        for days, expected in (("7", 2), ("30", 4)):
            with self.subTest(days=days):
                result = self.results(days=days)
                self.assertEqual(result["total"], expected)
                count = self.results(days=days, counts_only=1, ordering="views")
                self.assertEqual(count["total"], expected)
        self.assertEqual(self.results()["total"], 7)

    def test_view_updates_reorder_warm_membership_without_caching_raw_metadata(self):
        from .ppl import video_membership_plan

        _, snapshot = self.video(1, views=100)
        self.video(2, views=500)
        self.results(ordering="views")
        VideoSnapshot.objects.filter(pk=snapshot.pk).update(payload={"views": 1000})
        with patch(
            "matching.home.video_membership_plan", wraps=video_membership_plan
        ) as membership:
            result = self.results(ordering="views")
            self.assertEqual(result["videos"][0]["view_count"], 1000)
            membership.assert_not_called()

    def test_stale_invalid_and_malformed_counts_are_not_used(self):
        evidence, snapshot = self.video(1)
        for payload in (
            {"views": -1},
            {"views": "900"},
            {"views": True},
            {"views": 1.5},
            {"views": 10**30},
            {},
        ):
            with self.subTest(payload=payload):
                VideoSnapshot.objects.filter(pk=snapshot.pk).update(payload=payload)
                self.assertIsNone(self.results(ordering="views")["videos"][0]["view_count"])
        for change in (
            {"fetched_at": timezone.now() - timedelta(days=31)},
            {"fetched_at": timezone.now() + timedelta(minutes=6)},
            {"expires_at": timezone.now() - timedelta(seconds=1)},
            {"available": False},
            {"paid_promotion": False},
        ):
            with self.subTest(change=change):
                original = VideoSnapshot.objects.filter(pk=snapshot.pk).values(*change).get()
                VideoSnapshot.objects.filter(pk=snapshot.pk).update(
                    payload={"views": 100}, **change
                )
                self.assertIsNone(self.results(ordering="views")["videos"][0]["view_count"])
                VideoSnapshot.objects.filter(pk=snapshot.pk).update(**original)
        AdvertisingCandidate.objects.filter(pk=evidence.candidate_id).update(
            collected_at=timezone.now() - timedelta(days=31)
        )
        self.assertIsNone(self.results()["videos"][0]["view_count"])

    def test_filters_keep_all_advertisers_of_a_matching_video(self):
        evidence, _ = self.video(1, views=500)
        second, (older,) = self.company(
            "다른 광고주", [("FILTER00001", "이전 채널", self.today - timedelta(days=20))]
        )
        result = self.results(q="다른 광고주", days="7", ordering="views")
        self.assertEqual(result["total"], 1)
        self.assertEqual(len(result["videos"][0]["advertisers"]), 2)
        self.assertEqual(result["videos"][0]["view_count"], 500)
        CompanyAdvertisingEvidence.objects.filter(pk=older.pk).update(published_on=None)
        self.assertEqual(self.results(q="다른 광고주", days="7")["total"], 1)

    def test_invalid_filters_are_rejected_without_returning_unfiltered_results(self):
        for params in ({"days": "0"}, {"days": "90"}, {"days": "week"}, {"ordering": "random"}):
            with self.subTest(params=params):
                self.assertEqual(self.client.get("/api/matching/videos/", params).status_code, 400)
