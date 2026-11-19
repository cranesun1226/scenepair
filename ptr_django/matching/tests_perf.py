"""목록의 행 수가 늘어도 쿼리가 늘지 않고 개별 협업을 독립 집계한다."""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import Client, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from compliance.test_factories import member
from creators.models import CreatorProfile

from .collaboration_state import closed_offer_q
from .models import CompanyAdvertisingEvidence, CompanyDirectoryEntry, MatchOffer, Message
from .services import business_reputation, creator_reputation
from .test_factories import advertiser_for
from .tests_discovery import make_business, make_channel


@override_settings(MATCHING_EMAIL_ENABLED=False)
class ListQueryBudgetTests(TestCase):
    def setUp(self):

        User = get_user_model()
        self.buser = User.objects.create_user(username="list-business")
        self.cuser = User.objects.create_user(username="list-creator")
        member(self.cuser)
        self.business = make_business(self.buser, "목록 광고주")
        self.entry = advertiser_for(self.business)
        CreatorProfile.objects.create(user=self.cuser, consented_at=timezone.now())
        self.business_client = Client(HTTP_HOST="localhost:3200")
        self.business_client.force_login(self.buser)
        self.business_client.cookies["porturun_business_session"] = self.business_client.cookies[
            "porturun_influencer_session"
        ].value
        self.creator_client = Client(HTTP_HOST="localhost:3100")
        self.creator_client.force_login(self.cuser)
        self.offers = []
        self.add_offer(0)

    def add_offer(self, index):
        channel = make_channel(self.cuser, f"list-channel-{index}", f"목록 채널 {index}")
        offer = MatchOffer.objects.create(
            advertiser=self.entry,
            channel=channel,
            source="CREATOR_PITCHED",
            status="CONFIRMED",
            creator_fee=500000,
            ppl_type="PLANNED",
            share_consented_at=timezone.now(),
            expires_at=timezone.now() + timedelta(days=14),
        )
        Message.objects.create(offer=offer, author=self.cuser, side="creator", text="문의")
        self.offers.append(offer)

    def measured(self, client, path):
        with CaptureQueriesContext(connection) as queries:
            response = client.get(path)
        self.assertEqual(response.status_code, 200, response.content)
        return len(queries), response.json()

    def test_offer_lists_have_constant_query_count(self):
        paths = [
            (self.business_client, "/api/business/offers/?limit=50"),
            (self.creator_client, "/api/matching/offers/?limit=50"),
        ]
        before = [self.measured(client, path)[0] for client, path in paths]
        for index in range(1, 12):
            self.add_offer(index)
        for (client, path), count in zip(paths, before):
            after, data = self.measured(client, path)
            self.assertEqual(after, count)
            self.assertLess(after, 30)
            self.assertEqual(len(data["offers"]), 12)

    def test_advertiser_directory_has_constant_query_count(self):
        count, _ = self.measured(self.creator_client, "/api/matching/advertisers/")
        for index in range(12):
            entry = CompanyDirectoryEntry.objects.create(
                name=f"목록 기업 {index}",
                website=f"https://company-{index}.example.test",
                status="PUBLISHED",
                published_at=timezone.now(),
            )
            from .test_factories import directory_logo

            directory_logo(entry)
            CompanyAdvertisingEvidence.objects.create(
                entry=entry, url="https://youtu.be/ABCDEFGHIJK", title="검수 영상"
            )
        after, data = self.measured(self.creator_client, "/api/matching/advertisers/")
        self.assertEqual(after, count)
        # A catalog change misses the shared discovery cache: the revision check and
        # the shared ID scan add a fixed cost. The next request reuses the cached IDs.
        self.assertLess(after, 18)
        self.assertEqual(data["total"], 13)
        warm, _ = self.measured(self.creator_client, "/api/matching/advertisers/")
        self.assertLess(warm, 16)

    def test_creator_directory_preserves_prices_without_n_plus_one(self):
        count, _ = self.measured(self.business_client, "/api/business/creators/")
        for index in range(1, 12):
            self.add_offer(index)
        after, data = self.measured(self.business_client, "/api/business/creators/")
        self.assertEqual(after, count)
        self.assertEqual(data["total"], 12)
        self.assertTrue(all(row["price"] == 500000 for row in data["creators"]))

    def test_offer_pagination_and_reputation_are_per_collaboration(self):
        for index in range(1, 5):
            self.add_offer(index)
        response = self.business_client.get("/api/business/offers/?limit=2").json()
        self.assertTrue(response["has_more"])
        self.assertEqual(len(response["offers"]), 2)
        tail = self.business_client.get("/api/business/offers/?limit=2&offset=4").json()
        self.assertFalse(tail["has_more"])
        self.assertEqual(len(tail["offers"]), 1)
        self.assertEqual(
            business_reputation(self.business), {"completed_collabs": 0, "active_collabs": 5}
        )
        settled = self.offers[0]
        settled.progress = "SETTLED"
        settled.save()
        self.assertEqual(
            business_reputation(self.business), {"completed_collabs": 1, "active_collabs": 4}
        )
        self.assertEqual(
            creator_reputation(settled.channel), {"completed_collabs": 1, "active_collabs": 0}
        )
        self.assertEqual(MatchOffer.objects.exclude(closed_offer_q()).count(), 4)
