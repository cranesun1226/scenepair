from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, TestCase
from django.utils import timezone

from creators.models import Channel, CreatorProfile

from .directory_services import transition_entries
from .home_candidates import candidate_key
from .models import AdvertisingCandidate, CompanyAdvertisingEvidence, CompanyDirectoryEntry
from .test_factories import directory_logo


class HomeTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="creator")
        cache.delete(candidate_key(self.user))
        self.addCleanup(cache.delete, candidate_key(self.user))
        CreatorProfile.objects.create(user=self.user, consented_at=timezone.now())
        Channel.objects.create(
            user=self.user,
            youtube_id="creator-channel",
            status="CONNECTED",
            metadata={"title": "크리에이터"},
            next_sync_at=timezone.now() + timedelta(days=100),
        )
        from compliance.test_factories import member

        member(self.user)
        self.client = Client(HTTP_HOST="localhost:3100")
        self.client.force_login(self.user)
        self.operator = get_user_model().objects.create_superuser(
            username="operator", password="synthetic-test-password"
        )
        self.today = timezone.localdate()

    def company(self, name, videos=(), publish=True):
        entry = CompanyDirectoryEntry.objects.create(
            name=name, website=f"https://{len(name)}-{abs(hash(name))}.example.com"
        )
        directory_logo(entry)
        created = [
            CompanyAdvertisingEvidence.objects.create(
                entry=entry,
                source="YOUTUBE",
                url=f"https://www.youtube.com/watch?v={video_id}",
                title=f"{name} 영상",
                channel_name=channel,
                published_on=checked - timedelta(days=1),
                checked_on=checked,
            )
            for video_id, channel, checked in videos
        ]
        if not created:
            CompanyAdvertisingEvidence.objects.create(
                entry=entry, source="OTHER", url=f"https://news.example.com/{entry.pk}"
            )
        if publish:
            transition_entries(
                self.operator, CompanyDirectoryEntry.objects.filter(pk=entry.pk), "publish"
            )
        return entry, created

    def test_feed_and_market_keep_all_current_public_ppl(self):
        old = self.today - timedelta(days=30)
        steady, _ = self.company(
            "꾸준한 브랜드",
            [
                ("AAAAAAAAAA1", "채널 가", old),
                ("AAAAAAAAAA2", "채널 가", self.today - timedelta(days=2)),
                ("AAAAAAAAAA3", "채널 나", self.today - timedelta(days=1)),
            ],
        )
        fresh, _ = self.company("새 브랜드", [("BBBBBBBBBB1", "채널 다", self.today)])
        quiet, _ = self.company("근거 없는 기업")
        hidden, _ = self.company("비공개 기업", [("CCCCCCCCCC1", "채널 라", self.today)], False)

        response = self.client.get("/api/matching/home/")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        names = [item["advertiser"]["name"] for item in data["feed"]["items"]]
        self.assertEqual(names, ["새 브랜드", "꾸준한 브랜드", "꾸준한 브랜드", "꾸준한 브랜드"])
        self.assertNotIn("비공개 기업", str(data))
        self.assertNotIn("근거 없는 기업", str(data["feed"]))
        self.assertNotIn("new_24h", data["feed"])
        self.assertEqual(data["window_days"], 7)
        self.assertIsNone(data["updated_at"])
        self.assertEqual(
            [
                (row["advertiser"]["name"], row["videos"])
                for row in data["market"]["rankings"]["videos"]["items"]
            ],
            [("꾸준한 브랜드", 3), ("새 브랜드", 1)],
        )
        self.assertFalse({"brands", "new_brands", "keywords"} & data.keys())
        for private in ["internal_note", "contact", "linked_business"]:
            self.assertNotIn(private, response.content.decode())

    def test_inactive_automatic_evidence_is_not_counted(self):
        from automation.models import AutomaticBrand, AutomaticEvidence

        entry, (evidence,) = self.company("자동 브랜드", [("DDDDDDDDDD1", "채널 마", self.today)])
        candidate = AdvertisingCandidate.objects.create(
            video_id="DDDDDDDDDD1", url="https://www.youtube.com/watch?v=DDDDDDDDDD1"
        )
        brand = AutomaticBrand.objects.create(
            identity_key="auto-brand",
            brand="자동 브랜드",
            company=entry,
            website=entry.website,
            verified_at=timezone.now(),
            expires_at=timezone.now() + timedelta(days=30),
        )
        automatic = AutomaticEvidence.objects.create(
            evidence=evidence,
            candidate=candidate,
            brand=brand,
            product="세럼",
            excerpt="원문",
            verified_at=timezone.now(),
            expires_at=timezone.now() + timedelta(days=30),
        )
        item = self.client.get("/api/matching/home/").json()["feed"]["items"][0]
        self.assertEqual((item["brand"], item["product"]), ("자동 브랜드", "세럼"))
        automatic.active = False
        automatic.save()
        data = self.client.get("/api/matching/home/").json()
        self.assertEqual(data["feed"]["items"], [])
        self.assertEqual(data["market"]["brands"], [])

    def test_requires_creator_session(self):
        self.client.logout()
        self.assertEqual(self.client.get("/api/matching/home/").status_code, 401)

    def test_feed_and_insights_can_load_independently_with_legacy_contract(self):
        self.company("바로 보는 영상", [("QUICK000001", "제작자", self.today)])
        with patch("matching.home.home_insights", side_effect=AssertionError("insights loaded")):
            feed = self.client.get("/api/matching/home/", {"section": "feed"}).json()
        self.assertEqual(feed["total"], 1)
        self.assertEqual(feed["feed"]["items"][0]["video_id"], "QUICK000001")
        with patch("matching.home.home_feed", side_effect=AssertionError("feed loaded")):
            insights = self.client.get("/api/matching/home/", {"section": "insights"}).json()
        self.assertEqual(insights["market"]["videos"], 1)
        combined = self.client.get("/api/matching/home/").json()
        self.assertEqual(
            combined,
            {**{key: value for key, value in feed.items() if key != "has_more"}, **insights},
        )

    def test_topics_are_independent_and_match_filtered_video_counts(self):
        _, automatic = self.observed_company()
        automatic.product = "선크림"
        automatic.excerpt = "영상에서 나온 이름 선크림 광고"
        automatic.keywords = ["선크림"]
        automatic.save()
        with (
            patch("matching.home.market_data", side_effect=AssertionError("market loaded")),
            patch("matching.home.home_feed", side_effect=AssertionError("feed loaded")),
            patch("matching.home.visible_briefs", side_effect=AssertionError("ranking loaded")),
        ):
            response = self.client.get("/api/matching/home/topics/")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(set(data), {"categories", "category_version"})
        self.assertEqual(len(data["categories"]), 28)
        beauty = next(row for row in data["categories"] if row["id"] == "beauty")
        self.assertEqual((beauty["videos"], beauty["channels"]), (1, 1))
        result = self.client.get("/api/matching/videos/?topic=category:beauty").json()
        self.assertEqual(result["total"], beauty["videos"])
        automatic.active = False
        automatic.save()
        counts = self.client.get("/api/matching/home/topics/").json()["categories"]
        self.assertEqual(next(row for row in counts if row["id"] == "beauty")["videos"], 0)
        self.client.logout()
        self.assertEqual(self.client.get("/api/matching/home/topics/").status_code, 401)

    def test_topic_and_analysis_computations_are_shared_between_viewers(self):
        from .home import home_data

        _, automatic = self.observed_company()
        automatic.product = "선크림"
        automatic.excerpt = "영상에서 나온 이름 선크림 광고"
        automatic.save()
        topics = home_data(self.user, "topics")
        analysis = home_data(self.user, "analysis")
        with (
            patch("matching.home.home_entries", side_effect=AssertionError("full public policy")),
            patch("matching.home.category_counts", side_effect=AssertionError("topic aggregation")),
            patch("matching.home.market_data", side_effect=AssertionError("market aggregation")),
        ):
            self.assertEqual(home_data(self.operator, "topics"), topics)
            self.assertEqual(home_data(self.operator, "analysis"), analysis)

    def test_cached_video_pages_reuse_selection_and_read_current_card_content(self):
        entry, (evidence,) = self.company("캐시 광고주", [("SHAREDVID01", "제작자", self.today)])
        first = self.client.get("/api/matching/videos/?limit=1").json()
        with (
            patch("matching.home.home_entries", side_effect=AssertionError("full public policy")),
            patch(
                "matching.home.video_membership_plan", side_effect=AssertionError("full selection")
            ),
        ):
            self.assertEqual(self.client.get("/api/matching/videos/?limit=1").json(), first)
        CompanyAdvertisingEvidence.objects.filter(pk=evidence.pk).update(title="바뀐 영상 제목")
        CompanyDirectoryEntry.objects.filter(pk=entry.pk).update(name="바뀐 광고주")
        updated = self.client.get("/api/matching/videos/?limit=1").json()
        self.assertEqual(updated["videos"][0]["title"], "바뀐 영상 제목")
        self.assertEqual(updated["videos"][0]["advertiser"]["name"], "바뀐 광고주")

    def test_current_metadata_renewal_reuses_topics_analysis_and_video_selection(self):
        from automation.models import VideoSnapshot

        _, automatic = self.observed_company()
        automatic.product = "선크림"
        automatic.excerpt = "영상에서 나온 이름 선크림 광고"
        automatic.save()
        AdvertisingCandidate.objects.filter(pk=automatic.candidate_id).update(
            collected_at=timezone.now() - timedelta(days=1)
        )
        urls = (
            "/api/matching/home/topics/",
            "/api/matching/home/?section=analysis",
            "/api/matching/videos/?topic=category:beauty",
            "/api/matching/home/rankings/?sort=videos",
        )
        before = [self.client.get(url).json() for url in urls]
        now = timezone.now()
        # Bulk/previous-slot writes renew already-current metadata and raw data.
        # NEW -> REVIEWED is also unchanged for public discovery (only IGNORED hides it).
        AdvertisingCandidate.objects.filter(pk=automatic.candidate_id).update(
            collected_at=now, status="REVIEWED", title="후보의 최신 제목"
        )
        VideoSnapshot.objects.filter(candidate_id=automatic.candidate_id).update(
            fetched_at=now,
            expires_at=now + timedelta(days=30),
            payload={"description": "갱신된 원문", "views": 999},
            changed=True,
            automatic_created=True,
        )
        # Re-verification renews confirmation/expiry without changing membership.
        from automation.models import AutomaticBrand, AutomaticEvidence

        AutomaticEvidence.objects.filter(pk=automatic.pk).update(
            verified_at=now,
            expires_at=now + timedelta(days=30),
            source_links=[{"url": "https://latest.example/source", "source": "DESCRIPTION"}],
        )
        AutomaticBrand.objects.filter(pk=automatic.brand_id).update(
            verified_at=now, expires_at=now + timedelta(days=30), payload={"refreshed": True}
        )
        CompanyAdvertisingEvidence.objects.filter(pk=automatic.evidence_id).update(
            checked_on=self.today
        )
        with (
            patch("matching.home.category_counts", side_effect=AssertionError("topics rebuilt")),
            patch("matching.home.market_data", side_effect=AssertionError("analysis rebuilt")),
            patch(
                "matching.home.video_membership_plan",
                side_effect=AssertionError("membership rebuilt"),
            ),
            patch("matching.home.ranking_page", side_effect=AssertionError("ranking rebuilt")),
        ):
            after = [self.client.get(url).json() for url in urls]
            self.assertEqual(after[0], before[0])
            self.assertEqual(after[1], before[1])
            self.assertEqual(after[2]["total"], before[2]["total"])
            self.assertEqual(after[2]["videos"][0]["video_id"], before[2]["videos"][0]["video_id"])
            self.assertEqual(after[3], before[3])
            self.assertIn("https://latest.example/source", str(after[2]["videos"][0]))

    def test_cached_video_membership_orders_by_latest_confirmation_each_request(self):
        from automation.models import AutomaticBrand, AutomaticEvidence

        from .ppl import video_membership_plan

        entry, relations = self.company(
            "재확인 정렬", [(f"REFRESH{i:04d}", "채널", self.today) for i in range(3)]
        )
        first = self.client.get("/api/matching/videos/?limit=1").json()
        self.assertEqual(first["videos"][0]["video_id"], "REFRESH0002")
        # A manual checked date change reorders within the same publication date.
        CompanyAdvertisingEvidence.objects.filter(pk=relations[0].pk).update(
            checked_on=self.today + timedelta(days=1)
        )
        with patch("matching.home.video_membership_plan", side_effect=AssertionError("rebuilt")):
            second = self.client.get("/api/matching/videos/?limit=1").json()
            self.assertEqual(second["videos"][0]["video_id"], "REFRESH0000")
            next_page = self.client.get("/api/matching/videos/?limit=1&offset=1").json()
            self.assertEqual(next_page["videos"][0]["video_id"], "REFRESH0002")
        now = timezone.now()
        candidate = AdvertisingCandidate.objects.create(
            video_id="REFRESH0001", url=relations[1].url
        )
        brand = AutomaticBrand.objects.create(
            company=entry,
            identity_key="refresh-order",
            brand=entry.name,
            verified_at=now,
            expires_at=now + timedelta(days=30),
        )
        automatic = AutomaticEvidence.objects.create(
            evidence=relations[1],
            candidate=candidate,
            brand=brand,
            excerpt="재확인 정렬",
            verified_at=now,
            expires_at=now + timedelta(days=30),
        )
        self.client.get("/api/matching/videos/?limit=1")
        AutomaticEvidence.objects.filter(pk=automatic.pk).update(
            verified_at=now + timedelta(days=2)
        )
        with patch("matching.home.video_membership_plan", wraps=video_membership_plan) as rebuild:
            updated = self.client.get("/api/matching/videos/?limit=1").json()
            self.assertEqual(updated["videos"][0]["video_id"], "REFRESH0001")
            rebuild.assert_not_called()

    def test_search_cache_tracks_changed_products_names_titles_and_keywords(self):
        from automation.models import AutomaticEvidence

        _, automatic = self.observed_company()
        automatic.product = "선크림"
        automatic.excerpt = "영상에서 나온 이름 선크림 광고"
        automatic.keywords = ["선크림"]
        automatic.save()
        product_url = "/api/matching/videos/?q=선크림"
        keyword_url = "/api/matching/videos/?topic=선크림"
        self.assertEqual(self.client.get(product_url).json()["total"], 1)
        self.assertEqual(self.client.get(keyword_url).json()["total"], 1)
        AutomaticEvidence.objects.filter(pk=automatic.pk).update(
            product="커피", excerpt="영상에서 나온 이름 커피 광고", keywords=["커피"]
        )
        self.assertEqual(self.client.get(product_url).json()["total"], 0)
        self.assertEqual(self.client.get(keyword_url).json()["total"], 0)
        CompanyAdvertisingEvidence.objects.filter(pk=automatic.evidence_id).update(title="선크림")
        self.assertEqual(self.client.get(product_url).json()["total"], 1)
        CompanyAdvertisingEvidence.objects.filter(pk=automatic.evidence_id).update(
            title="바뀐 제목", channel_name="선크림"
        )
        self.assertEqual(self.client.get(product_url).json()["total"], 1)
        CompanyAdvertisingEvidence.objects.filter(pk=automatic.evidence_id).update(
            channel_name="다른 채널"
        )
        self.assertEqual(self.client.get(product_url).json()["total"], 0)

    def test_unlinked_collection_data_and_its_expiry_do_not_discard_topic_cache(self):
        from automation.models import VideoSnapshot

        _, automatic = self.observed_company()
        automatic.product = "선크림"
        automatic.excerpt = "영상에서 나온 이름 선크림 광고"
        automatic.save()
        now = timezone.now()
        candidate = AdvertisingCandidate.objects.create(
            video_id="UNLINKED001", url="https://youtu.be/UNLINKED001", collected_at=now
        )
        snapshot = VideoSnapshot.objects.create(
            candidate=candidate,
            fetched_at=now,
            expires_at=now + timedelta(seconds=1),
            paid_promotion=True,
        )
        first = self.client.get("/api/matching/home/topics/").json()
        snapshot.delete()
        VideoSnapshot.objects.create(
            candidate=candidate,
            fetched_at=now,
            expires_at=now + timedelta(seconds=1),
            channel_id="new-unlinked-channel",
            paid_promotion=False,
        )
        AdvertisingCandidate.objects.filter(pk=candidate.pk).update(status="IGNORED")
        with (
            patch("django.utils.timezone.now", return_value=now + timedelta(seconds=2)),
            patch("matching.home.category_counts", side_effect=AssertionError("unrelated expiry")),
        ):
            self.assertEqual(self.client.get("/api/matching/home/topics/").json(), first)

    def test_cached_topics_follow_shortened_candidate_metadata_deadline(self):
        _, automatic = self.observed_company()
        automatic.product = "선크림"
        automatic.excerpt = "영상에서 나온 이름 선크림 광고"
        automatic.save()
        url = "/api/matching/home/topics/"
        before = self.client.get(url).json()
        self.assertEqual(next(r for r in before["categories"] if r["id"] == "beauty")["videos"], 1)
        now = timezone.now()
        # NULL -> still-current date keeps membership, but introduces an earlier
        # time boundary. No further DB write is needed to hide expired metadata.
        AdvertisingCandidate.objects.filter(pk=automatic.candidate_id).update(
            collected_at=now - timedelta(days=30) + timedelta(seconds=5)
        )
        self.assertEqual(self.client.get(url).json(), before)
        with patch("django.utils.timezone.now", return_value=now + timedelta(seconds=6)):
            after = self.client.get(url).json()
            self.assertEqual(
                next(r for r in after["categories"] if r["id"] == "beauty")["videos"], 0
            )
            videos = self.client.get("/api/matching/videos/?topic=category:beauty").json()
            self.assertEqual((videos["total"], videos["videos"]), (0, []))

    def test_snapshot_policy_changes_and_renewal_update_cached_public_results(self):
        from automation.models import VideoSnapshot

        _, automatic = self.observed_company()
        automatic.product = "선크림"
        automatic.excerpt = "영상에서 나온 이름 선크림 광고"
        automatic.save()
        snapshot = VideoSnapshot.objects.filter(candidate_id=automatic.candidate_id)
        urls = ("/api/matching/home/topics/", "/api/matching/videos/?topic=category:beauty")
        now = timezone.now()
        for changes in (
            {"paid_promotion": False},
            {"paid_promotion": None},
            {"expires_at": now - timedelta(seconds=1)},
            {"fetched_at": now - timedelta(days=31)},
            {"fetched_at": now + timedelta(minutes=6)},
        ):
            with self.subTest(changes=changes):
                self.assertEqual(self.client.get(urls[1]).json()["total"], 1)
                self.client.get(urls[0])
                original = snapshot.values(*changes).get()
                snapshot.update(**changes)
                try:
                    topics = self.client.get(urls[0]).json()["categories"]
                    self.assertEqual(next(r for r in topics if r["id"] == "beauty")["videos"], 0)
                    result = self.client.get(urls[1]).json()
                    self.assertEqual((result["total"], result["videos"]), (0, []))
                finally:
                    snapshot.update(**original)
                self.assertEqual(self.client.get(urls[1]).json()["total"], 1)

    def test_cache_tracks_both_display_and_automatic_source_candidates(self):
        from automation.models import VideoSnapshot

        _, automatic = self.observed_company()
        automatic.product = "선크림"
        automatic.excerpt = "영상에서 나온 이름 선크림 광고"
        automatic.save()
        now = timezone.now()
        display = AdvertisingCandidate.objects.create(
            video_id="DISPLAY0001", url="https://youtu.be/DISPLAY0001", collected_at=now
        )
        VideoSnapshot.objects.create(
            candidate=display,
            fetched_at=now,
            expires_at=now + timedelta(days=30),
            available=True,
            paid_promotion=True,
            channel_id="display-channel",
        )
        CompanyAdvertisingEvidence.objects.filter(pk=automatic.evidence_id).update(
            candidate=display
        )
        url = "/api/matching/videos/?topic=category:beauty"
        self.assertEqual(self.client.get(url).json()["total"], 1)
        source = AdvertisingCandidate.objects.filter(pk=automatic.candidate_id)
        source.update(status="IGNORED")
        self.assertEqual(self.client.get(url).json()["total"], 0)
        source.update(status="NEW")
        self.assertEqual(self.client.get(url).json()["total"], 1)
        AdvertisingCandidate.objects.filter(pk=display.pk).update(
            collected_at=now - timedelta(days=31)
        )
        self.assertEqual(self.client.get(url).json()["total"], 0)

    def test_snapshot_channel_changes_refresh_distinct_topic_and_ranking_counts(self):
        from automation.models import AutomaticEvidence, VideoSnapshot

        entry, automatic = self.observed_company()
        automatic.product = "선크림"
        automatic.excerpt = "영상에서 나온 이름 선크림 광고"
        automatic.save()
        now = timezone.now()
        second = AdvertisingCandidate.objects.create(
            video_id="CHANNEL0002", url="https://youtu.be/CHANNEL0002", collected_at=now
        )
        snapshot = VideoSnapshot.objects.create(
            candidate=second,
            fetched_at=now,
            expires_at=now + timedelta(days=30),
            available=True,
            paid_promotion=True,
            channel_id="observed-channel",
        )
        evidence = CompanyAdvertisingEvidence.objects.create(
            entry=entry,
            candidate=second,
            source="YOUTUBE",
            url=second.url,
            checked_on=self.today,
        )
        AutomaticEvidence.objects.create(
            evidence=evidence,
            candidate=second,
            brand=automatic.brand,
            product="선크림",
            excerpt=automatic.excerpt,
            source_field="description",
            policy_version=automatic.policy_version,
            verified_at=now,
            expires_at=now + timedelta(days=30),
        )

        def counts():
            topics = self.client.get("/api/matching/home/topics/").json()["categories"]
            beauty = next(r for r in topics if r["id"] == "beauty")
            analysis = self.client.get("/api/matching/home/?section=analysis").json()["market"]
            return (
                beauty["videos"],
                beauty["channels"],
                analysis["channels"],
                analysis["rankings"]["channels"]["items"][0]["channels"],
            )

        self.assertEqual(counts(), (2, 1, 1, 1))
        VideoSnapshot.objects.filter(pk=snapshot.pk).update(channel_id="changed-channel")
        self.assertEqual(counts(), (2, 2, 2, 2))

    def test_shared_cache_rechecks_bulk_publication_and_relation_changes(self):
        entry, automatic = self.observed_company()
        automatic.product = "선크림"
        automatic.excerpt = "영상에서 나온 이름 선크림 광고"
        automatic.save()
        snapshot = automatic.candidate.research_snapshot
        endpoints = (
            "/api/matching/home/topics/",
            "/api/matching/home/?section=analysis",
            "/api/matching/videos/?topic=category:beauty",
            "/api/matching/home/rankings/?sort=videos",
        )
        for instance, changes in (
            (entry, {"status": "HIDDEN"}),
            (automatic, {"active": False}),
            (automatic.brand, {"expires_at": timezone.now() - timedelta(seconds=1)}),
            (snapshot, {"available": False}),
            (automatic.candidate, {"status": "IGNORED"}),
        ):
            with self.subTest(changes=changes):
                before = [self.client.get(url).json() for url in endpoints]
                self.assertEqual(before[1]["market"]["videos"], 1)
                query = type(instance).objects.filter(pk=instance.pk)
                original = query.values(*changes).get()
                query.update(**changes)
                try:
                    after = [self.client.get(url).json() for url in endpoints]
                    self.assertEqual(
                        next(row for row in after[0]["categories"] if row["id"] == "beauty")[
                            "videos"
                        ],
                        0,
                    )
                    self.assertEqual(after[1]["market"]["videos"], 0)
                    self.assertEqual(after[2]["total"], 0)
                    self.assertEqual(after[2]["videos"], [])
                    self.assertEqual(after[3]["items"], [])
                finally:
                    query.update(**original)

    def test_discovery_views_reuse_one_time_boundary_scan(self):
        from .home_cache import catalog_deadline

        _, automatic = self.observed_company()
        automatic.product = "선크림"
        automatic.excerpt = "영상에서 나온 이름 선크림 광고"
        automatic.save()
        with patch("matching.home_cache.catalog_deadline", wraps=catalog_deadline) as scan:
            for url in (
                "/api/matching/home/topics/",
                "/api/matching/home/?section=analysis",
                "/api/matching/videos/?topic=category:beauty",
                "/api/matching/home/rankings/?sort=videos",
            ):
                with self.subTest(url=url):
                    self.assertEqual(self.client.get(url).status_code, 200)
            scan.assert_called_once()

    def test_shared_cache_expires_at_policy_boundary_without_a_db_write(self):
        _, automatic = self.observed_company()
        now = timezone.now()
        automatic.product = "선크림"
        automatic.excerpt = "영상에서 나온 이름 선크림 광고"
        automatic.expires_at = now + timedelta(seconds=5)
        automatic.save()
        topics = self.client.get("/api/matching/home/topics/").json()["categories"]
        self.assertEqual(next(row for row in topics if row["id"] == "beauty")["videos"], 1)
        for url in ("/api/matching/home/?section=analysis", "/api/matching/videos/"):
            before = self.client.get(url).json()
            self.assertEqual(before.get("total", before.get("market", {}).get("videos")), 1)
        with patch("django.utils.timezone.now", return_value=now + timedelta(seconds=6)):
            topics = self.client.get("/api/matching/home/topics/").json()["categories"]
            self.assertEqual(next(row for row in topics if row["id"] == "beauty")["videos"], 0)
            self.assertEqual(
                self.client.get("/api/matching/home/?section=analysis").json()["market"]["videos"],
                0,
            )
            self.assertEqual(self.client.get("/api/matching/videos/").json()["total"], 0)

    def test_cached_hidden_source_becomes_current_at_its_time_boundary(self):
        _, automatic = self.observed_company()
        automatic.product = "선크림"
        automatic.excerpt = "영상에서 나온 이름 선크림 광고"
        automatic.save()
        now = timezone.now()
        snapshot = automatic.candidate.research_snapshot
        snapshot.fetched_at = now + timedelta(minutes=5, seconds=5)
        snapshot.save()
        self.assertEqual(
            self.client.get("/api/matching/home/?section=analysis").json()["market"]["videos"], 0
        )
        with patch("django.utils.timezone.now", return_value=now + timedelta(seconds=6)):
            self.assertEqual(
                self.client.get("/api/matching/home/?section=analysis").json()["market"]["videos"],
                1,
            )

    def test_shared_cache_rechecks_linked_business_account_activation(self):
        from .home import home_data
        from .models import BusinessAccount

        entry, _ = self.company("가입한 광고주", [("ACTIVECACHE", "제작자", self.today)])
        business = BusinessAccount.objects.create(user=self.operator)
        CompanyDirectoryEntry.objects.filter(pk=entry.pk).update(linked_business=business)
        self.assertEqual(home_data(self.user, "analysis")["market"]["videos"], 1)
        get_user_model().objects.filter(pk=self.operator.pk).update(is_active=False)
        self.assertEqual(home_data(self.user, "analysis")["market"]["videos"], 0)

    def test_unchanged_analysis_reuses_work_after_thirty_seconds_but_honors_exact_expiry(self):
        from .home import home_data, market_data

        _, automatic = self.observed_company()
        now = timezone.now()
        automatic.expires_at = now + timedelta(seconds=90)
        automatic.save()
        with patch("matching.home.market_data", wraps=market_data) as compute:
            self.assertEqual(home_data(self.user, "analysis")["market"]["videos"], 1)
            with patch("django.utils.timezone.now", return_value=now + timedelta(seconds=45)):
                self.assertEqual(home_data(self.user, "analysis")["market"]["videos"], 1)
            self.assertEqual(compute.call_count, 1)
            with patch("django.utils.timezone.now", return_value=now + timedelta(seconds=91)):
                self.assertEqual(home_data(self.user, "analysis")["market"]["videos"], 0)

    def test_harmless_renewal_keeps_original_cache_boundary_conservative(self):
        from .home import home_data, market_data
        from .home_cache import catalog_revision

        _, automatic = self.observed_company()
        now = timezone.now()
        automatic.expires_at = now + timedelta(seconds=90)
        automatic.save()
        with patch("matching.home.market_data", wraps=market_data) as compute:
            self.assertEqual(home_data(self.user, "analysis")["market"]["videos"], 1)
            revision = catalog_revision()[0]
            automatic.expires_at = now + timedelta(seconds=600)
            automatic.save(update_fields=["expires_at"])
            self.assertEqual(catalog_revision()[0], revision)
            with patch("django.utils.timezone.now", return_value=now + timedelta(seconds=45)):
                self.assertEqual(home_data(self.user, "analysis")["market"]["videos"], 1)
            self.assertEqual(compute.call_count, 1)
            # The original boundary still forces re-evaluation, even though the
            # renewal could safely have kept these IDs alive for longer.
            with patch("django.utils.timezone.now", return_value=now + timedelta(seconds=91)):
                self.assertEqual(home_data(self.user, "analysis")["market"]["videos"], 1)
            self.assertEqual(compute.call_count, 2)
            with patch("django.utils.timezone.now", return_value=now + timedelta(seconds=601)):
                self.assertEqual(home_data(self.user, "analysis")["market"]["videos"], 0)

    def test_stable_analysis_reuses_work_for_fifteen_minutes_and_still_expires_exactly(self):
        from .home import home_data, market_data

        now = timezone.now().replace(hour=3, minute=0, second=0, microsecond=0)
        with patch("django.utils.timezone.now", return_value=now):
            _, automatic = self.observed_company()
            automatic.expires_at = now + timedelta(minutes=20)
            automatic.save()
            with patch("matching.home.market_data", wraps=market_data) as compute:
                self.assertEqual(home_data(self.user, "analysis")["market"]["videos"], 1)
                with patch("django.utils.timezone.now", return_value=now + timedelta(minutes=15)):
                    self.assertEqual(home_data(self.user, "analysis")["market"]["videos"], 1)
                self.assertEqual(compute.call_count, 1)
                with patch("django.utils.timezone.now", return_value=now + timedelta(minutes=21)):
                    self.assertEqual(home_data(self.user, "analysis")["market"]["videos"], 0)

    def test_concurrent_shared_cache_misses_reuse_the_first_computation(self):
        import uuid
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event

        from django.core.cache import caches
        from django.db import connections

        from .home_cache import shared_discovery

        entered, waiting, release = Event(), Event(), Event()
        calls = []
        backend = caches["default"]
        original_add = backend.add

        def acquire(*args, **kwargs):
            acquired = original_add(*args, **kwargs)
            if not acquired:
                waiting.set()
            return acquired

        def compute():
            calls.append(True)
            entered.set()
            release.wait(3)
            return {"total": 9}

        def read():
            try:
                return shared_discovery(self.user, "concurrent", {}, compute)
            finally:
                connections.close_all()

        revision = (str(uuid.uuid4()), timezone.now().timestamp() + 30)
        with (
            patch("matching.home_cache.catalog_revision", return_value=revision),
            patch("matching.home_cache.cache", wraps=backend) as observed,
            ThreadPoolExecutor(max_workers=2) as workers,
        ):
            observed.add.side_effect = acquire
            first = workers.submit(read)
            try:
                self.assertTrue(entered.wait(2))
                second = workers.submit(read)
                self.assertTrue(waiting.wait(2))
            finally:
                release.set()
            self.assertEqual(first.result(timeout=2), {"total": 9})
            self.assertEqual(second.result(timeout=2), {"total": 9})
        self.assertEqual(len(calls), 1)

    def test_shared_cache_keeps_viewer_owned_advertisers_separate(self):
        from .home import home_data
        from .models import BusinessAccount

        entry, _ = self.company("내 광고주", [("OWNCACHE001", "제작자", self.today)])
        other, _ = self.company("다른 광고주", [("OWNCACHE002", "제작자", self.today)])
        business = BusinessAccount.objects.create(user=self.user)
        CompanyDirectoryEntry.objects.filter(pk=entry.pk).update(linked_business=business)
        public = home_data(self.operator, "analysis")["market"]
        personal = home_data(self.user, "analysis")["market"]
        self.assertEqual((public["videos"], personal["videos"]), (2, 1))
        self.assertEqual(
            personal["rankings"]["videos"]["items"][0]["advertiser"]["id"], str(other.pk)
        )
        self.assertEqual(home_data(self.operator, "analysis")["market"], public)

    def test_shared_cache_failure_falls_back_to_current_db_data(self):
        self.company("장애 중 조회", [("FAILCACHE01", "제작자", self.today)])
        with patch("matching.home_cache.cache") as unavailable:
            unavailable.get.side_effect = OSError("offline")
            data = self.client.get("/api/matching/home/?section=analysis").json()
        self.assertEqual(data["market"]["videos"], 1)

    def test_shared_cache_ignored_connection_failure_does_not_wait_or_write(self):
        self.company("캐시 연결 실패", [("NOREDIS0001", "제작자", self.today)])
        with patch("matching.home_cache.cache") as unavailable:
            unavailable.get.return_value = None
            unavailable.add.return_value = None
            data = self.client.get("/api/matching/home/?section=analysis").json()
            unavailable.get.assert_called_once()
            unavailable.set.assert_not_called()
        self.assertEqual(data["market"]["videos"], 1)

    def test_db_computation_failure_is_not_retried_as_a_cache_failure(self):
        from unittest.mock import Mock

        from .home_cache import shared_discovery

        compute = Mock(side_effect=ValueError("failed computation"))
        with patch("matching.home_cache.cache") as unavailable:
            unavailable.get.return_value = None
            unavailable.add.return_value = None
            with self.assertRaises(ValueError):
                shared_discovery(self.user, "topics", {}, compute)
        compute.assert_called_once()

    def test_cache_does_not_store_card_content_or_advertiser_identity(self):
        from .discovery_lease import DiscoveryLease

        self.company("캐시 외부 광고주명", [("RAWCONTENT1", "제작자", self.today)])
        with patch.object(
            DiscoveryLease, "publish", autospec=True, side_effect=DiscoveryLease.publish
        ) as stored:
            self.client.get("/api/matching/home/?section=analysis")
            self.client.get("/api/matching/videos/")
        snapshots = [
            call.args[2]
            for call in stored.call_args_list
            if call.args[1].startswith("matching:discovery:")
        ]
        self.assertEqual(len(snapshots), 2)
        self.assertNotIn("캐시 외부 광고주명", str(snapshots))
        self.assertNotIn("캐시 외부 광고주명 영상", str(snapshots))

    def test_cache_rebuilds_after_previous_slot_url_and_category_writes(self):
        _, automatic = self.observed_company()
        automatic.product = "선크림"
        automatic.excerpt = "영상에서 나온 이름 선크림 광고"
        automatic.save()
        self.client.get("/api/matching/home/topics/")
        self.client.get("/api/matching/videos/?topic=category:beauty")
        from automation.models import AutomaticEvidence

        AutomaticEvidence.objects.filter(pk=automatic.pk).update(
            product="커피", excerpt="영상에서 나온 이름 커피 광고", keywords=["커피"]
        )
        CompanyAdvertisingEvidence.objects.filter(pk=automatic.evidence_id).update(
            url="https://youtu.be/NEWCACHE001"
        )
        topics = self.client.get("/api/matching/home/topics/").json()["categories"]
        self.assertEqual(next(row for row in topics if row["id"] == "beauty")["videos"], 0)
        result = self.client.get("/api/matching/videos/?topic=category:beverages").json()
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["videos"][0]["video_id"], "NEWCACHE001")

    def test_analysis_returns_only_current_totals_and_rankings(self):
        self.company("분석 광고주", [("ANALYSIS001", "제작자", self.today)])
        with (
            patch("matching.home_market.category_counts", side_effect=AssertionError("topics")),
            patch("matching.home_market.keyword_key", side_effect=AssertionError("keywords")),
            patch("matching.search.weekly_keywords", side_effect=AssertionError("weekly")),
        ):
            response = self.client.get("/api/matching/home/?section=analysis")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(set(data), {"market"})
        market = data["market"]
        self.assertEqual(set(market), {"videos", "advertisers", "channels", "rankings"})
        self.assertEqual((market["videos"], market["advertisers"]), (1, 1))
        for sort in ("channels", "videos"):
            page = self.client.get("/api/matching/home/rankings/", {"sort": sort}).json()
            self.assertEqual(market["rankings"][sort], page)

    def test_topics_exclude_hidden_or_viewer_owned_advertisers(self):
        from automation.models import AutomaticBrand, AutomaticEvidence

        from .models import BusinessAccount

        entry, (evidence,) = self.company("분야 광고주", [("OWNBEAUTY01", "채널", self.today)])
        now = timezone.now()
        candidate = AdvertisingCandidate.objects.create(video_id="OWNBEAUTY01", url=evidence.url)
        brand = AutomaticBrand.objects.create(
            identity_key="topics-advertiser",
            brand=entry.name,
            company=entry,
            website=entry.website,
            verified_at=now,
            expires_at=now + timedelta(days=30),
        )
        AutomaticEvidence.objects.create(
            evidence=evidence,
            candidate=candidate,
            brand=brand,
            product="선크림",
            excerpt="분야 광고주 선크림 광고",
            verified_at=now,
            expires_at=now + timedelta(days=30),
        )
        counts = self.client.get("/api/matching/home/topics/").json()["categories"]
        self.assertEqual(next(row for row in counts if row["id"] == "beauty")["videos"], 1)
        business = BusinessAccount.objects.create(user=self.user)
        query = CompanyDirectoryEntry.objects.filter(pk=entry.pk)
        for changes in ({"status": "HIDDEN"}, {"linked_business": business}):
            with self.subTest(changes=changes):
                original = query.values(*changes).get()
                query.update(**changes)
                try:
                    counts = self.client.get("/api/matching/home/topics/").json()["categories"]
                    self.assertEqual(
                        next(row for row in counts if row["id"] == "beauty")["videos"], 0
                    )
                finally:
                    query.update(**original)

    def test_feed_and_video_pages_materialize_only_selected_video_evidence(self):
        entry, _ = self.company("많은 영상", [("BOUNDED0000", "제작자", self.today)])
        CompanyAdvertisingEvidence.objects.bulk_create(
            [
                CompanyAdvertisingEvidence(
                    entry=entry,
                    source="YOUTUBE",
                    video_id=f"BOUNDED{index:04d}",
                    url=f"https://www.youtube.com/watch?v=BOUNDED{index:04d}",
                    title=f"영상 {index}",
                    published_on=self.today,
                    checked_on=self.today,
                )
                for index in range(1, 40)
            ]
        )
        with patch.object(
            CompanyAdvertisingEvidence, "from_db", wraps=CompanyAdvertisingEvidence.from_db
        ) as loaded:
            home = self.client.get("/api/matching/home/").json()
        self.assertEqual(home["total"], 40)
        self.assertEqual(home["market"]["videos"], 40)
        self.assertEqual(len(home["feed"]["items"]), 12)
        self.assertEqual(loaded.call_count, 12)
        with patch.object(
            CompanyAdvertisingEvidence, "from_db", wraps=CompanyAdvertisingEvidence.from_db
        ) as loaded:
            page = self.client.get("/api/matching/videos/", {"limit": 3, "offset": 12}).json()
        self.assertEqual(page["total"], 40)
        self.assertEqual(len(page["videos"]), 3)
        self.assertEqual(loaded.call_count, 3)
        self.assertFalse(
            {item["video_id"] for item in home["feed"]["items"]}
            & {item["video_id"] for item in page["videos"]}
        )

    def test_public_ids_stay_in_the_database_and_match_visible_profiles(self):
        from .advertisers import public_advertiser_ids, visible_advertisers
        from .home import home_entries
        from .models import BusinessAccount

        manual, _ = self.company("수동 공개", [("MANUALPUB01", "채널", self.today)])
        observed, _ = self.observed_company()
        self.company("수동 비공개", [("HIDDENPUB01", "채널", self.today)], False)
        with self.assertNumQueries(0):
            eligible = home_entries(self.user)
        expected = set(visible_advertisers().values_list("pk", flat=True))
        self.assertEqual(expected, {manual.pk, observed.pk})
        self.assertEqual(set(eligible.values_list("pk", flat=True)), expected)
        business = BusinessAccount.objects.create(user=self.user)
        CompanyDirectoryEntry.objects.filter(pk=manual.pk).update(linked_business=business)
        self.assertEqual(
            set(public_advertiser_ids(user=self.user).values_list("pk", flat=True)), {observed.pk}
        )
        self.assertEqual(
            set(public_advertiser_ids(entry_ids=[manual.pk]).values_list("pk", flat=True)),
            {manual.pk},
        )

    def test_combined_video_plan_preserves_counts_order_duplicates_and_empty_pages(self):
        from .home import feed_evidence, home_entries
        from .ppl import (
            canonical_evidence,
            current_video_page_ids,
            video_count,
            video_membership_plan,
            video_page_ids,
            video_page_plan,
        )

        old = self.today - timedelta(days=50)
        self.company("첫 광고주", [(f"PLANVID{i:04d}", "채널", old) for i in range(12)])
        _, (alias,) = self.company("함께 나오는 광고주", [("PLANVID0001", "같은 채널", self.today)])
        CompanyAdvertisingEvidence.objects.filter(pk=alias.pk).update(
            url="https://youtu.be/PLANVID0001", video_id=""
        )
        evidence = canonical_evidence(feed_evidence(home_entries(self.user)))
        self.assertEqual(video_count(evidence), 12)
        membership = video_membership_plan(evidence)
        self.assertEqual(membership["total"], 12)
        for offset in (0, 3, 9, 12, 50):
            with self.subTest(offset=offset):
                expected = video_page_ids(evidence, offset=offset, limit=3)
                with self.assertNumQueries(1):
                    plan = video_page_plan(evidence, offset=offset, limit=3)
                self.assertEqual(plan, {"total": 12, "video_ids": expected})
                self.assertEqual(
                    current_video_page_ids(membership, offset=offset, limit=3), expected
                )
        self.assertEqual(video_page_plan(evidence.none()), {"total": 0, "video_ids": []})
        result = self.client.get("/api/matching/videos/?limit=3").json()
        self.assertEqual(result["total"], 12)
        self.assertEqual(result["videos"][0]["video_id"], "PLANVID0001")
        self.assertEqual(len(result["videos"][0]["advertisers"]), 2)

    def test_membership_filters_keep_latest_relations_and_undated_videos(self):
        from django.db.models import Q

        from .home import feed_evidence, home_entries
        from .ppl import current_video_page_ids, video_membership_plan, video_page_plan

        search, search_rows = self.company(
            "검색 일치", [(f"WINDOW{i:05d}", "채널", self.today) for i in (1, 2)]
        )
        topic, topic_rows = self.company(
            "분야 일치", [(f"WINDOW{i:05d}", "채널", self.today) for i in (1, 3)]
        )
        _, neutral_rows = self.company(
            "다른 관계", [(f"WINDOW{i:05d}", "채널", self.today) for i in (1, 2, 4)]
        )
        CompanyAdvertisingEvidence.objects.filter(pk=search_rows[0].pk).update(
            published_on=self.today - timedelta(days=5)
        )
        CompanyAdvertisingEvidence.objects.filter(
            pk__in=[topic_rows[0].pk, search_rows[1].pk, neutral_rows[1].pk]
        ).update(published_on=None)
        evidence = feed_evidence(home_entries(self.user))
        expected_relations = {
            1: {neutral_rows[0].pk},
            2: {search_rows[1].pk, neutral_rows[1].pk},
            3: {topic_rows[1].pk},
            4: {neutral_rows[2].pk},
        }
        search_match = Q(entry_id=search.pk)
        topic_match = Q(entry_id=topic.pk)
        for matches, selected in (
            ({}, {1, 2, 3, 4}),
            ({"search_match": search_match}, {1, 2}),
            ({"topic_match": topic_match}, {1, 3}),
            ({"search_match": search_match, "topic_match": topic_match}, {1}),
            ({"search_match": Q(pk__in=[])}, set()),
        ):
            with self.subTest(matches=matches):
                plan = video_membership_plan(evidence, matches=matches)
                self.assertEqual(plan["total"], len(selected))
                self.assertEqual(
                    {pk for bucket in plan["buckets"] for pk in bucket["relations"]},
                    set().union(*(expected_relations[index] for index in selected)),
                )
                for offset in range(len(selected) + 1):
                    expected = video_page_plan(evidence, matches=matches, offset=offset, limit=1)
                    self.assertEqual(
                        current_video_page_ids(plan, offset=offset, limit=1),
                        expected["video_ids"],
                    )
                if 2 in selected:
                    self.assertEqual(plan["buckets"][-1]["size"], 1)
                    self.assertEqual(set(plan["buckets"][-1]["relations"]), expected_relations[2])
        self.assertEqual(video_membership_plan(evidence.none()), {"total": 0, "buckets": []})

    def test_search_and_topic_can_match_different_public_relations_of_one_video(self):
        entry, automatic = self.observed_company()
        automatic.product = "선크림"
        automatic.excerpt = "영상에서 나온 이름 선크림 광고"
        automatic.save()
        other, _ = self.company("별도로 찾는 광고주", [("OBSERVE0001", "다른 채널", self.today)])
        result = self.client.get(
            "/api/matching/videos/", {"q": "별도로 찾는", "topic": "category:beauty"}
        ).json()
        self.assertEqual(result["total"], 1)
        self.assertEqual(
            {row["id"] for row in result["videos"][0]["advertisers"]},
            {str(entry.pk), str(other.pk)},
        )
        CompanyDirectoryEntry.objects.filter(pk=entry.pk).update(status="HIDDEN")
        hidden = self.client.get(
            "/api/matching/videos/", {"q": "별도로 찾는", "topic": "category:beauty"}
        ).json()
        self.assertEqual(hidden["total"], 0)

    def test_warm_feed_reloads_content_without_recomputing_the_whole_catalog(self):
        entry, (evidence,) = self.company("현재 이름", [("CACHEVIDEO1", "제작자", self.today)])
        self.client.get("/api/matching/home/", {"section": "feed"})
        snapshot = cache.get(candidate_key(self.user))
        self.assertEqual(set(snapshot), {"groups", "metadata"})
        self.assertEqual(snapshot["groups"], [("CACHEVIDEO1", (evidence.pk,))])
        self.assertEqual(
            set(snapshot["metadata"]), {"updated_at", "window_days", "total", "has_more"}
        )
        CompanyAdvertisingEvidence.objects.filter(pk=evidence.pk).update(title="방금 바뀐 제목")
        CompanyDirectoryEntry.objects.filter(pk=entry.pk).update(name="바뀐 이름")
        with patch("matching.home.home_entries", side_effect=AssertionError("full catalog")):
            response = self.client.get("/api/matching/home/", {"section": "feed"})
        self.assertEqual(response.status_code, 200)
        item = response.json()["feed"]["items"][0]
        self.assertEqual(item["title"], "방금 바뀐 제목")
        self.assertEqual(item["advertiser"]["name"], "바뀐 이름")

    def test_warm_feed_revalidates_publication_and_automatic_expiry(self):
        entry, automatic = self.observed_company()
        snapshot = automatic.candidate.research_snapshot
        past = timezone.now() - timedelta(seconds=1)
        for instance, changes in (
            (entry, {"status": "HIDDEN"}),
            (automatic, {"active": False}),
            (automatic, {"expires_at": past}),
            (automatic.brand, {"expires_at": past}),
            (snapshot, {"available": False}),
            (snapshot, {"expires_at": past}),
        ):
            with self.subTest(model=type(instance).__name__, changes=changes):
                cache.delete(candidate_key(self.user))
                before = self.client.get("/api/matching/home/", {"section": "feed"}).json()
                self.assertEqual(before["total"], 1)
                query = type(instance).objects.filter(pk=instance.pk)
                original = query.values(*changes).get()
                query.update(**changes)
                after = self.client.get("/api/matching/home/", {"section": "feed"}).json()
                self.assertEqual(after["feed"]["items"], [])
                self.assertEqual(after["total"], 0)
                query.update(**original)

    def test_warm_feed_rebuilds_for_new_relations_and_previous_slot_url_changes(self):
        _, (evidence,) = self.company("첫 광고주", [("CACHEVIDEO1", "제작자", self.today)])
        self.client.get("/api/matching/home/", {"section": "feed"})
        self.company("새 광고주", [("CACHEVIDEO1", "제작자", self.today)])
        updated = self.client.get("/api/matching/home/", {"section": "feed"}).json()
        self.assertEqual(updated["total"], 1)
        self.assertEqual(len(updated["feed"]["items"][0]["advertisers"]), 2)
        CompanyAdvertisingEvidence.objects.filter(pk=evidence.pk).update(
            url="https://youtu.be/CACHEVIDEO2", video_id="CACHEVIDEO1"
        )
        updated = self.client.get("/api/matching/home/", {"section": "feed"}).json()
        self.assertEqual(updated["total"], 2)
        self.assertEqual(
            {item["video_id"] for item in updated["feed"]["items"]},
            {"CACHEVIDEO1", "CACHEVIDEO2"},
        )

    def test_warm_feed_rechecks_viewer_exclusion_and_cache_is_user_scoped(self):
        from .home import home_data
        from .models import BusinessAccount

        entry, _ = self.company("가입한 광고주", [("CACHEVIDEO1", "제작자", self.today)])
        self.client.get("/api/matching/home/", {"section": "feed"})
        business = BusinessAccount.objects.create(user=self.user)
        CompanyDirectoryEntry.objects.filter(pk=entry.pk).update(linked_business=business)
        own = self.client.get("/api/matching/home/", {"section": "feed"}).json()
        self.assertEqual(own["feed"]["items"], [])
        self.assertIsNone(cache.get(candidate_key(self.operator)))
        self.addCleanup(cache.delete, candidate_key(self.operator))
        other = home_data(self.operator, section="feed")
        self.assertEqual(other["total"], 1)
        self.assertEqual(other["feed"]["items"][0]["advertiser"]["id"], str(entry.pk))

    def test_feed_remains_available_when_candidate_cache_fails(self):
        self.company("캐시 없이 조회", [("CACHEVIDEO1", "제작자", self.today)])
        # 후보 캐시의 장애만 주입한다. 같은 기본 캐시를 쓰는 세션 백엔드는 정상 유지한다.
        with patch("matching.home_candidates.cache") as unavailable:
            unavailable.get.side_effect = OSError("offline")
            unavailable.set.side_effect = OSError("offline")
            response = self.client.get("/api/matching/home/", {"section": "feed"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["total"], 1)

    def test_cold_recent_feed_matches_full_order_and_keeps_older_advertiser_relations(self):
        from .models import BusinessAccount

        self.company(
            "최근 영상",
            [(f"FASTVID{index:04d}", "제작자", self.today) for index in range(14)],
        )
        old = self.today - timedelta(days=60)
        older_brand, _ = self.company("이전부터 확인된 관계", [("FASTVID0013", "제작자", old)])
        self.company("비공개 최신 영상", [("HIDDENVID01", "제작자", self.today)], False)
        own, _ = self.company("내 기업", [("OWNRECENT01", "제작자", self.today)])
        CompanyDirectoryEntry.objects.filter(pk=own.pk).update(
            linked_business=BusinessAccount.objects.create(user=self.user)
        )
        inactive_user = get_user_model().objects.create_user(username="inactive", is_active=False)
        inactive, _ = self.company("탈퇴 기업", [("INACTIVE001", "제작자", self.today)])
        CompanyDirectoryEntry.objects.filter(pk=inactive.pk).update(
            linked_business=BusinessAccount.objects.create(user=inactive_user)
        )
        observed, automatic = self.observed_company()
        automatic.expires_at = timezone.now() - timedelta(seconds=1)
        automatic.save(update_fields=["expires_at"])
        # 원문 기업에 남은 수동 관계가 만료된 자동 근거를 대신해서 공개되면 안 된다.
        CompanyAdvertisingEvidence.objects.create(
            entry=observed,
            source="YOUTUBE",
            url="https://youtu.be/OBSERVE0001",
            checked_on=self.today,
            published_on=self.today,
        )
        complete = self.client.get("/api/matching/home/").json()
        with patch("matching.home.home_entries", side_effect=AssertionError("full catalog")):
            response = self.client.get("/api/matching/home/", {"section": "feed"})
        self.assertEqual(response.status_code, 200)
        fast = response.json()
        self.assertTrue(fast["has_more"])
        self.assertNotIn("total", fast)
        self.assertNotIn("new_24h", fast["feed"])
        self.assertEqual(fast["feed"]["items"], complete["feed"]["items"])
        visible = {row["id"] for item in fast["feed"]["items"] for row in item["advertisers"]}
        self.assertFalse(visible & {str(entry.pk) for entry in (own, inactive, observed)})
        shared = next(item for item in fast["feed"]["items"] if item["video_id"] == "FASTVID0013")
        self.assertIn(str(older_brand.pk), {item["id"] for item in shared["advertisers"]})

    def test_cold_feed_checks_visibility_again_after_selecting_video_ids(self):
        from .ppl import video_page_plan

        entry, _ = self.company("조회 중 비공개", [("CACHEVIDEO1", "제작자", self.today)])

        def select_then_hide(*args, **kwargs):
            selected = video_page_plan(*args, **kwargs)
            CompanyDirectoryEntry.objects.filter(pk=entry.pk).update(status="HIDDEN")
            return selected

        with patch("matching.home.video_page_plan", side_effect=select_then_hide):
            response = self.client.get("/api/matching/home/", {"section": "feed"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["feed"]["items"], [])

    def test_video_search_checks_visibility_again_after_selecting_video_ids(self):
        from .ppl import current_video_page_ids

        entry, _ = self.company("선택 후 비공개", [("CACHEVIDEO1", "제작자", self.today)])

        def select_then_hide(*args, **kwargs):
            selected = current_video_page_ids(*args, **kwargs)
            CompanyDirectoryEntry.objects.filter(pk=entry.pk).update(status="HIDDEN")
            return selected

        with patch("matching.home.current_video_page_ids", side_effect=select_then_hide):
            response = self.client.get("/api/matching/videos/", {"q": "선택 후"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["videos"], [])

    def test_page_hydration_rechecks_url_changes_after_selection(self):
        from .ppl import current_video_page_ids

        _, (evidence,) = self.company("조회 중 영상 이동", [("MOVEAFTER01", "채널", self.today)])

        def select_then_move(*args, **kwargs):
            plan = current_video_page_ids(*args, **kwargs)
            CompanyAdvertisingEvidence.objects.filter(pk=evidence.pk).update(
                url="https://youtu.be/MOVEAFTER02"
            )
            return plan

        with patch("matching.home.current_video_page_ids", side_effect=select_then_move):
            result = self.client.get("/api/matching/videos/").json()
        self.assertEqual(result["videos"], [])

    def test_page_hydration_includes_old_slot_relations_added_after_selection(self):
        from .ppl import current_video_page_ids

        first, _ = self.company("기존 광고주", [("LATEWRITE01", "채널", self.today)])
        added, _ = self.company("새로 등장한 광고주")

        def select_then_add(*args, **kwargs):
            plan = current_video_page_ids(*args, **kwargs)
            CompanyAdvertisingEvidence.objects.bulk_create(
                [
                    CompanyAdvertisingEvidence(
                        entry=added,
                        source="YOUTUBE",
                        url="https://youtu.be/LATEWRITE01",
                        video_id="",
                        checked_on=self.today,
                    )
                ]
            )
            return plan

        with patch("matching.home.current_video_page_ids", side_effect=select_then_add):
            result = self.client.get("/api/matching/videos/").json()
        self.assertEqual(len(result["videos"]), 1)
        self.assertEqual(
            {row["id"] for row in result["videos"][0]["advertisers"]},
            {str(first.pk), str(added.pk)},
        )

    def test_insight_briefs_recheck_hidden_and_viewer_owned_entries_after_ranking(self):
        from .home import visible_briefs
        from .models import BusinessAccount

        entry, _ = self.company("집계 후 바뀐 기업", [("CACHEVIDEO1", "제작자", self.today)])
        business = BusinessAccount.objects.create(user=self.user)
        query = CompanyDirectoryEntry.objects.filter(pk=entry.pk)
        for changes in ({"status": "HIDDEN"}, {"linked_business_id": business.pk}):
            with self.subTest(changes=changes):
                initial = query.values(*changes).get()
                hydrated = []

                def change_before_brief(user, entry_ids):
                    self.assertIn(entry.pk, entry_ids)
                    hydrated.append(set(entry_ids))
                    query.update(**changes)
                    return visible_briefs(user, entry_ids)

                try:
                    with patch("matching.home.visible_briefs", side_effect=change_before_brief):
                        response = self.client.get("/api/matching/home/", {"section": "insights"})
                    self.assertEqual(response.status_code, 200)
                    result = response.json()
                    self.assertEqual(len(hydrated), 1, "사용 중인 누적 시장 순위만 확인한다")
                    self.assertEqual(result["market"]["brands"], [])
                    self.assertEqual(result["market"]["brands_by_videos"], [])
                    self.assertNotIn(str(entry.pk), str(result))
                    self.assertNotIn(entry.name, str(result))
                finally:
                    query.update(**initial)

    def test_video_groups_keep_all_advertisers_before_paging(self):
        from .models import CompanyAdvertisingEvidence

        first, (evidence,) = self.company("홍보명 가", [("MULTI000001", "제작자", self.today)])
        second, _ = self.company("홍보명 나", [("MULTI000001", "제작자", self.today)])
        self.company("숨긴 홍보명", [("MULTI000001", "제작자", self.today)], False)
        self.company("다른 영상", [("OTHER000001", "제작자", self.today)])
        # 같은 영상의 다른 URL과 이전 슬롯의 빈 파생 필드도 별도 편수로 늘리지 않는다.
        duplicate = CompanyAdvertisingEvidence.objects.create(
            entry=first,
            source="YOUTUBE",
            url="https://youtu.be/MULTI000001?t=42",
            checked_on=self.today,
        )
        CompanyAdvertisingEvidence.objects.filter(pk__in=[evidence.pk, duplicate.pk]).update(
            video_id=""
        )
        data = self.client.get("/api/matching/videos/", {"limit": 1}).json()
        self.assertEqual(data["total"], 2)
        first_page = data["videos"][0]
        second_page = self.client.get("/api/matching/videos/", {"limit": 1, "offset": 1}).json()[
            "videos"
        ][0]
        shared = next(row for row in (first_page, second_page) if row["video_id"] == "MULTI000001")
        self.assertEqual(
            {row["id"] for row in shared["advertisers"]}, {str(first.pk), str(second.pk)}
        )
        home = self.client.get("/api/matching/home/").json()
        self.assertEqual(len(home["feed"]["items"]), 2)
        self.assertNotIn("new_24h", home["feed"])
        first_rank = next(
            row for row in home["market"]["brands"] if row["advertiser"]["id"] == str(first.pk)
        )
        self.assertEqual(first_rank["videos"], 1)
        detail = self.client.get(f"/api/matching/advertisers/{first.pk}/").json()["advertiser"]
        self.assertEqual(len(detail["evidence"]), 1)
        listed = self.client.get("/api/matching/advertisers/").json()["advertisers"]
        self.assertEqual(next(row for row in listed if row["id"] == str(first.pk))["ppl_videos"], 1)

    def test_search_matches_one_relation_and_returns_whole_visible_video(self):
        first, _ = self.company("이름 검색 대상", [("SEARCH00001", "제작자", self.today)])
        second, _ = self.company("다른 광고주", [("SEARCH00001", "제작자", self.today)])
        self.company("비공개 광고주", [("SEARCH00001", "제작자", self.today)], False)
        result = self.client.get("/api/matching/videos/", {"q": "이름 검색 대상"}).json()
        self.assertEqual(result["total"], 1)
        self.assertEqual(
            {row["id"] for row in result["videos"][0]["advertisers"]},
            {str(first.pk), str(second.pk)},
        )

    def test_previous_slot_url_edit_overrides_stale_nonempty_video_id(self):
        first, (evidence,) = self.company("수정된 관계", [("OLDVIDEO001", "제작자", self.today)])
        second, _ = self.company("같은 실제 영상", [("NEWVIDEO001", "제작자", self.today)])
        # 파생 video_id를 모르는 이전 슬롯이 기존 URL만 수정한 경우.
        CompanyAdvertisingEvidence.objects.filter(pk=evidence.pk).update(
            url="https://www.youtube.com/watch?v=NEWVIDEO001"
        )
        for parameters in ({}, {"q": "수정된 관계"}):
            with self.subTest(parameters=parameters):
                result = self.client.get("/api/matching/videos/", parameters).json()
                self.assertEqual(result["total"], 1)
                self.assertEqual(result["videos"][0]["video_id"], "NEWVIDEO001")
                self.assertEqual(
                    {row["id"] for row in result["videos"][0]["advertisers"]},
                    {str(first.pk), str(second.pk)},
                )
        home = self.client.get("/api/matching/home/").json()
        self.assertEqual(home["total"], 1)
        self.assertEqual(home["market"]["videos"], 1)
        self.assertEqual(len(home["feed"]["items"][0]["advertisers"]), 2)

        # 정규식의 뒤쪽 v 값이 맞더라도 canonical parser가 거부하는 주소는 집계하지 않는다.
        CompanyAdvertisingEvidence.objects.filter(pk=evidence.pk).update(
            url="https://www.youtube.com/watch?v=invalid&v=OLDVIDEO001"
        )
        result = self.client.get("/api/matching/videos/").json()
        self.assertEqual(result["total"], 1)
        self.assertEqual(len(result["videos"][0]["advertisers"]), 1)

    def test_spoof_hosts_are_not_public_video_evidence(self):
        entry, _ = self.company("실제 영상", [("VALID000001", "제작자", self.today)])
        CompanyAdvertisingEvidence.objects.create(
            entry=entry,
            source="YOUTUBE",
            url="https://www.youtube.com.attacker.example/watch?v=SPOOF000001",
            checked_on=self.today,
        )
        CompanyAdvertisingEvidence.objects.create(
            entry=entry,
            source="YOUTUBE",
            url="https://www.youtube.com/channel/SPOOF000001",
            checked_on=self.today,
        )
        self.assertEqual(self.client.get("/api/matching/videos/").json()["total"], 1)
        detail = self.client.get(f"/api/matching/advertisers/{entry.pk}/").json()["advertiser"]
        self.assertEqual(len(detail["evidence"]), 1)

    def test_multiple_brand_edges_for_one_company_are_one_history_video(self):
        from automation.models import AutomaticBrand, AutomaticEvidence

        entry, (evidence,) = self.company("운영 기업", [("BRAND000001", "제작자", self.today)])
        candidate = AdvertisingCandidate.objects.create(video_id="BRAND000001", url=evidence.url)
        for index, name in enumerate(("아정당", "아정당 모바일")):
            related = (
                evidence
                if index == 0
                else CompanyAdvertisingEvidence.objects.create(
                    entry=entry, source="YOUTUBE", url=candidate.url, checked_on=self.today
                )
            )
            brand = AutomaticBrand.objects.create(
                identity_key=f"test-brand-{index}",
                brand=name,
                company=entry,
                website="",
                verified_at=timezone.now(),
                expires_at=timezone.now() + timedelta(days=30),
            )
            AutomaticEvidence.objects.create(
                evidence=related,
                candidate=candidate,
                brand=brand,
                product=f"상품 {index}",
                promoted_names=[name],
                source_links=[{"url": f"https://link.example/{index}", "source": "DESCRIPTION"}],
                excerpt="영상의 홍보 근거",
                verified_at=timezone.now(),
                expires_at=timezone.now() + timedelta(days=30),
            )
        video = self.client.get("/api/matching/videos/").json()["videos"][0]
        self.assertEqual(len(video["advertisers"]), 1)
        self.assertEqual(
            set(video["advertisers"][0]["promoted_names"]), {"아정당", "아정당 모바일"}
        )
        self.assertEqual(set(video["advertisers"][0]["products"]), {"상품 0", "상품 1"})
        self.assertEqual(len(video["advertisers"][0]["source_links"]), 2)
        detail = self.client.get(f"/api/matching/advertisers/{entry.pk}/").json()["advertiser"]
        self.assertEqual(len(detail["evidence"]), 1)
        self.assertEqual(set(detail["evidence"][0]["promoted_names"]), {"아정당", "아정당 모바일"})

    def test_home_update_time_is_public_receipt_even_when_job_failed(self):
        import uuid

        from django.utils.dateparse import parse_datetime

        from automation.models import CollectionBatch, CollectionJob

        job = CollectionJob.objects.create(
            kind="automatic", status="FAILED", reason="api_error", requested_by=self.operator
        )
        receipt = CollectionBatch.objects.create(
            job=job, key=uuid.uuid4(), digest="synthetic", counts={"updated_public_videos": 1}
        )
        # A later heartbeat and a held/preserved result do not refresh public data.
        CollectionJob.objects.create(
            kind="automatic", status="RUNNING", requested_by=self.operator, active_key=None
        )
        CollectionBatch.objects.create(
            job=job, key=uuid.uuid4(), digest="held", counts={"held": 1, "preserved": 1}
        )
        for section in ("", "feed"):
            updated = parse_datetime(
                self.client.get("/api/matching/home/", {"section": section}).json()["updated_at"]
            )
            self.assertAlmostEqual(updated.timestamp(), receipt.received_at.timestamp(), places=2)

    def test_running_collection_without_public_receipt_has_no_update_time(self):
        from automation.models import CollectionJob

        CollectionJob.objects.create(kind="automatic", status="RUNNING", requested_by=self.operator)
        self.assertIsNone(self.client.get("/api/matching/home/").json()["updated_at"])

    def observed_company(self):
        from automation.models import AutomaticBrand, AutomaticEvidence, VideoSnapshot
        from automation.youtube_advertiser_contract import VERSION, observed_identity

        now = timezone.now()
        identity_key = observed_identity("영상에서 나온 이름", [], "observed-channel")
        entry = CompanyDirectoryEntry.objects.create(
            name="영상에서 나온 이름",
            origin="YOUTUBE",
            observed_identity_key=identity_key,
            website="",
            logo_required=False,
        )
        candidate = AdvertisingCandidate.objects.create(
            video_id="OBSERVE0001", url="https://www.youtube.com/watch?v=OBSERVE0001"
        )
        excerpt = "영상에서 나온 이름을 홍보합니다."
        VideoSnapshot.objects.create(
            candidate=candidate,
            channel_id="observed-channel",
            available=True,
            paid_promotion=True,
            fetched_at=now,
            expires_at=now + timedelta(days=30),
            payload={"description": excerpt},
        )
        evidence = CompanyAdvertisingEvidence.objects.create(
            entry=entry,
            candidate=candidate,
            source="YOUTUBE",
            url=candidate.url,
            channel_name="제작자",
            checked_on=self.today,
        )
        brand = AutomaticBrand.objects.create(
            identity_key=identity_key,
            brand=entry.name,
            company=entry,
            website="",
            verified_at=now,
            expires_at=now + timedelta(days=30),
        )
        automatic = AutomaticEvidence.objects.create(
            evidence=evidence,
            candidate=candidate,
            brand=brand,
            excerpt=excerpt,
            source_field="description",
            policy_version=VERSION,
            verified_at=now,
            expires_at=now + timedelta(days=30),
        )
        transition_entries(
            self.operator, CompanyDirectoryEntry.objects.filter(pk=entry.pk), "publish"
        )
        return entry, automatic

    def test_observed_profile_without_website_disappears_with_expired_evidence(self):
        entry, automatic = self.observed_company()
        result = self.client.get(f"/api/matching/advertisers/{entry.pk}/")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["advertiser"]["origin"], "YOUTUBE")
        self.assertEqual(result.json()["advertiser"]["website"], "")
        self.assertIsNone(result.json()["advertiser"]["logo_url"])
        automatic.expires_at = timezone.now() - timedelta(seconds=1)
        automatic.save()
        self.assertEqual(self.client.get(f"/api/matching/advertisers/{entry.pk}/").status_code, 404)
        self.assertEqual(self.client.get("/api/matching/videos/").json()["total"], 0)

    def test_observed_profile_manual_evidence_cannot_replace_current_automatic_source(self):
        entry, automatic = self.observed_company()
        CompanyAdvertisingEvidence.objects.create(
            entry=entry,
            source="YOUTUBE",
            url="https://www.youtube.com/watch?v=MANUAL00001",
            title="사람이 추가한 영상",
            channel_name="제작자",
            checked_on=self.today,
        )
        manual, _ = self.company("정상 수동 광고주", [("NORMAL00001", "제작자", self.today)])

        def hidden():
            self.assertEqual(
                self.client.get(f"/api/matching/advertisers/{entry.pk}/").status_code, 404
            )
            listed = self.client.get("/api/matching/advertisers/").json()["advertisers"]
            self.assertEqual([row["id"] for row in listed], [str(manual.pk)])
            videos = self.client.get("/api/matching/videos/").json()
            self.assertEqual(videos["total"], 1)
            self.assertEqual(videos["videos"][0]["video_id"], "NORMAL00001")
            home = self.client.get("/api/matching/home/").json()
            self.assertEqual(
                [row["advertiser"]["id"] for row in home["feed"]["items"]], [str(manual.pk)]
            )
            self.assertEqual(
                [row["advertiser"]["id"] for row in home["market"]["brands"]], [str(manual.pk)]
            )
            self.assertNotIn(str(entry.pk), str(home))
            self.assertEqual(
                self.client.get(f"/api/matching/advertisers/{manual.pk}/").status_code, 200
            )

        with self.subTest(state="rejected"):
            automatic.active = False
            automatic.save(update_fields=["active"])
            hidden()
        with self.subTest(state="expired"):
            automatic.active, automatic.expires_at = True, timezone.now() - timedelta(seconds=1)
            automatic.save(update_fields=["active", "expires_at"])
            hidden()
        automatic.expires_at = timezone.now() + timedelta(days=30)
        automatic.save(update_fields=["expires_at"])
        with self.subTest(state="legacy_contract"):
            automatic.policy_version = 1
            automatic.save(update_fields=["policy_version"])
            hidden()
        automatic.policy_version = 2
        automatic.save(update_fields=["policy_version"])
        with self.subTest(state="brand_expired"):
            automatic.brand.expires_at = timezone.now() - timedelta(seconds=1)
            automatic.brand.save(update_fields=["expires_at"])
            hidden()
        automatic.brand.expires_at = timezone.now() + timedelta(days=30)
        automatic.brand.save(update_fields=["expires_at"])
        snapshot = automatic.candidate.research_snapshot
        for field, invalid in (
            ("available", False),
            ("paid_promotion", False),
            ("expires_at", timezone.now() - timedelta(seconds=1)),
        ):
            with self.subTest(state="snapshot_" + field):
                original = getattr(snapshot, field)
                setattr(snapshot, field, invalid)
                snapshot.save(update_fields=[field])
                hidden()
                setattr(snapshot, field, original)
                snapshot.save(update_fields=[field])
        self.assertEqual(self.client.get(f"/api/matching/advertisers/{entry.pk}/").status_code, 200)

    def test_market_uses_all_public_videos_with_dates_and_unknown_channels(self):
        old = self.today - timedelta(days=60)
        _, old_items = self.company(
            "누적 브랜드",
            [("MARKET00001", "같은 이름", old), ("MARKET00002", "같은 이름", self.today)],
        )
        self.company("비공개", [("MARKET00003", "비공개", self.today)], False)
        old_items[1].published_on = None
        old_items[1].save()
        data = self.client.get("/api/matching/home/").json()
        market = data["market"]
        self.assertEqual(market["videos"], 2)
        self.assertEqual(market["advertisers"], 1)
        self.assertEqual(market["channels"], 0)
        self.assertEqual(market["brands"][0]["channels"], 0)
        self.assertEqual(market["brands"][0]["unknown_channel_videos"], 2)
        self.assertFalse(
            {"activity", "published_from", "published_to", "undated_videos", "keyword_videos"}
            & market.keys()
        )
        self.assertEqual(data["feed"]["items"][0]["video_id"], "MARKET00001")

    def test_market_channel_ids_survive_renames_and_do_not_merge_same_names(self):
        from automation.models import VideoSnapshot

        _, items = self.company(
            "채널 관계",
            [
                ("CHANNEL0001", "이름 A", self.today),
                ("CHANNEL0002", "이름 B", self.today),
                ("CHANNEL0003", "이름 A", self.today),
            ],
        )
        for item, channel_id in zip(items, ["channel-a", "channel-a", "channel-b"], strict=True):
            candidate = AdvertisingCandidate.objects.create(
                video_id=item.url.rsplit("=", 1)[-1], url=item.url
            )
            VideoSnapshot.objects.create(
                candidate=candidate,
                channel_id=channel_id,
                fetched_at=timezone.now(),
                expires_at=timezone.now() + timedelta(days=30),
            )
            item.candidate = candidate
            item.save()
        # 채널명이 없어도 유효한 ID는 센다. 이름을 ID의 대리값으로 쓰지 않는다.
        items[2].channel_name = ""
        items[2].save()
        market = self.client.get("/api/matching/home/").json()["market"]
        self.assertEqual(market["brands"][0]["channels"], 2)
        self.assertEqual(market["brands"][0]["videos"], 3)
        self.assertEqual(market["brands"][0]["unknown_channel_videos"], 0)
        self.assertEqual(market["channels"], 2)
        self.assertEqual(
            self.client.get("/api/matching/videos/", {"q": "이름 B"}).json()["total"], 1
        )

    def test_market_summary_deduplicates_entities_beyond_the_top_five(self):
        from automation.models import VideoSnapshot

        entries = []
        snapshots = []
        for index in range(7):
            video_id = f"SUMMARY000{index}"
            entry, (item,) = self.company(
                f"집계 광고주 {index}", [(video_id, "같은 채널명", self.today)]
            )
            entries.append(entry)
            if index == 6:
                continue  # ID 없는 채널은 이름만으로 세지 않는다.
            candidate = AdvertisingCandidate.objects.create(video_id=video_id, url=item.url)
            snapshots.append(
                VideoSnapshot.objects.create(
                    candidate=candidate,
                    channel_id=f"summary-channel-{index % 3}",
                    fetched_at=timezone.now(),
                    expires_at=timezone.now() + timedelta(days=30),
                )
            )
            item.candidate = candidate
            item.save()
        # 여러 광고주가 같은 영상을 쓰거나 URL 형태가 달라도 영상·채널은 한 번만 센다.
        CompanyAdvertisingEvidence.objects.create(
            entry=entries[-1],
            candidate=snapshots[0].candidate,
            source="YOUTUBE",
            url="https://youtu.be/SUMMARY0000",
            title="함께 등장",
            published_on=self.today,
            checked_on=self.today,
        )
        self.company("비공개 광고주", [("SUMMARY0007", "비공개", self.today)], False)
        self.company("영상 없는 광고주")
        market = self.client.get("/api/matching/home/?section=insights").json()["market"]
        self.assertEqual(len(market["brands"]), 5)
        self.assertEqual((market["videos"], market["advertisers"], market["channels"]), (7, 7, 3))
        for sort in ["channels", "videos"]:
            self.assertEqual(
                self.client.get("/api/matching/home/rankings/", {"sort": sort}).json(),
                market["rankings"][sort],
            )
        self.assertEqual(
            self.client.get("/api/matching/home/?section=analysis").json()["market"],
            {key: market[key] for key in ("videos", "advertisers", "channels", "rankings")},
        )
        # 만료된 ID는 전체 집계에서도 빠지고 수동 공개 이력의 영상 수는 유지된다.
        VideoSnapshot.objects.filter(channel_id="summary-channel-0").update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )
        market = self.client.get("/api/matching/home/?section=insights").json()["market"]
        self.assertEqual((market["videos"], market["advertisers"], market["channels"]), (7, 7, 2))
        for sort in ["channels", "videos"]:
            self.assertEqual(
                self.client.get("/api/matching/home/rankings/", {"sort": sort}).json(),
                market["rankings"][sort],
            )

        self.assertEqual(
            self.client.get("/api/matching/home/?section=analysis").json()["market"],
            {key: market[key] for key in ("videos", "advertisers", "channels", "rankings")},
        )

    def test_analysis_counts_duplicate_video_as_known_when_one_relation_has_channel(self):
        from automation.models import VideoSnapshot

        from .home import feed_evidence, home_entries
        from .home_market import market_data

        entry, (known,) = self.company("중복 관계", [("OBSERVE0001", "채널", self.today)])
        candidate = AdvertisingCandidate.objects.create(video_id="OBSERVE0001", url=known.url)
        VideoSnapshot.objects.create(
            candidate=candidate,
            channel_id="known-channel",
            fetched_at=timezone.now(),
            expires_at=timezone.now() + timedelta(days=30),
        )
        known.candidate = candidate
        known.save()
        CompanyAdvertisingEvidence.objects.create(
            entry=entry,
            source="YOUTUBE",
            url="https://youtu.be/OBSERVE0001",
            checked_on=self.today,
        )
        evidence = feed_evidence(home_entries(self.user))
        self.assertEqual(evidence.count(), 2)
        result = market_data(evidence, user=self.user, include_topics=False, hydrate=False)
        self.assertEqual((result["videos"], result["advertisers"], result["channels"]), (1, 1, 1))
        self.assertEqual(
            result["rankings"]["channels"]["items"],
            [
                {
                    "entry_id": entry.pk,
                    "videos": 1,
                    "channels": 1,
                    "unknown_channel_videos": 0,
                }
            ],
        )
        for label, empty in (
            ("none", evidence.none()),
            ("no matches", evidence.filter(entry_id__isnull=True)),
        ):
            with self.subTest(query=label):
                result = market_data(empty, user=self.user, include_topics=False)
                self.assertEqual(
                    result,
                    {
                        "videos": 0,
                        "advertisers": 0,
                        "channels": 0,
                        "rankings": {
                            sort: {"items": [], "total": 0, "next_offset": None}
                            for sort in ("channels", "videos")
                        },
                    },
                )

    def test_rankings_page_matches_summary_and_skips_classification(self):
        from .home import feed_evidence, home_entries
        from .home_market import market_data

        for index in range(23):
            self.company(f"페이지 광고주 {index}", [(f"RANKPAGE{index:03}", "채널", self.today)])
        self.company("숨긴 광고주", [("HIDDEN00001", "채널", self.today)], False)
        self.company("영상 없는 광고주")
        # 첫 20개는 기존 집계에 포함되고 이전 클라이언트용 TOP 5 계약도 유지한다.
        market = market_data(feed_evidence(home_entries(self.user)), user=self.user)
        self.assertEqual(len(market["brands"]), 5)
        with patch("matching.home_market.category_counts", side_effect=AssertionError("분류 호출")):
            analysis = market_data(
                feed_evidence(home_entries(self.user)), user=self.user, include_topics=False
            )
        self.assertEqual(
            analysis,
            {key: market[key] for key in ("videos", "advertisers", "channels", "rankings")},
        )
        for sort in ["channels", "videos"]:
            initial = market["rankings"][sort]
            self.assertEqual(
                (len(initial["items"]), initial["total"], initial["next_offset"]), (20, 23, 20)
            )
            with patch(
                "matching.home_market.category_counts", side_effect=AssertionError("분류 호출")
            ):
                first = self.client.get("/api/matching/home/rankings/", {"sort": sort}).json()
                second = self.client.get(
                    "/api/matching/home/rankings/", {"sort": sort, "offset": 20}
                ).json()
            self.assertEqual(first, initial)
            self.assertEqual(
                (len(second["items"]), second["total"], second["next_offset"]), (3, 23, None)
            )
            first_ids = {row["advertiser"]["id"] for row in first["items"]}
            self.assertFalse(first_ids & {row["advertiser"]["id"] for row in second["items"]})
            self.assertTrue(all(row["unknown_channel_videos"] == 1 for row in first["items"]))
        empty = self.client.get("/api/matching/home/rankings/", {"offset": 100}).json()
        self.assertEqual(empty, {"items": [], "total": 23, "next_offset": None})
        self.assertEqual(
            self.client.get("/api/matching/home/rankings/", {"sort": "bad"}).status_code, 400
        )
        self.assertEqual(
            self.client.get("/api/matching/home/rankings/", {"offset": "bad"}).status_code, 400
        )
        self.client.logout()
        self.assertEqual(self.client.get("/api/matching/home/rankings/").status_code, 401)

    def test_topic_results_match_normalized_counts_and_keep_other_brands(self):
        _, automatic = self.observed_company()
        automatic.keywords = ["선 크림", "선크림", "SPF"]
        automatic.save()
        self.company("함께 나온 브랜드", [("OBSERVE0001", "제작자", self.today)])
        self.company("제목에만 선크림", [("TITLE000001", "선크림 채널", self.today)])
        market = self.client.get("/api/matching/home/").json()["market"]
        topic = next(row for row in market["topics"] if row["keyword"].replace(" ", "") == "선크림")
        result = self.client.get("/api/matching/videos/", {"topic": topic["keyword"]}).json()
        self.assertEqual(result["total"], topic["videos"])
        self.assertEqual(result["total"], 1)
        self.assertEqual(len(result["videos"][0]["advertisers"]), 2)
        automatic.active = False
        automatic.save()
        self.assertEqual(
            self.client.get("/api/matching/videos/", {"topic": topic["keyword"]}).json()["total"], 0
        )
        self.assertEqual(self.client.get("/api/matching/home/").json()["market"]["topics"], [])

    def test_category_counts_filter_and_search_share_current_relation_classification(self):
        entry, automatic = self.observed_company()
        automatic.product = "맞춤형 보험 리모델링"
        automatic.excerpt = "영상에서 나온 이름 맞춤형 보험 리모델링 광고"
        automatic.keywords = ["보험", "리모델링", "할인"]
        automatic.save()
        snapshot = automatic.candidate.research_snapshot
        snapshot.payload = {"description": automatic.excerpt}
        snapshot.save()
        other, _ = self.company("다른 광고주", [("OBSERVE0001", "제작자", self.today)])
        categories = self.client.get("/api/matching/home/?section=insights").json()["market"][
            "categories"
        ]
        self.assertEqual(len(categories), 28)
        fields = {row["id"]: row for row in categories}
        self.assertEqual(fields["insurance"]["videos"], 1)
        self.assertEqual(fields["insurance"]["channels"], 1)
        self.assertEqual(fields["interiors"]["videos"], 0)
        for query, count in [
            ("category:insurance", 1),
            ("category:interiors", 0),
            ("category:unknown", 0),
            ("보험", 1),
        ]:
            result = self.client.get("/api/matching/videos/", {"topic": query}).json()
            self.assertEqual(result["total"], count)
            if query == "category:insurance":
                self.assertEqual(result["videos"][0]["advertiser"]["id"], str(entry.pk))
                self.assertEqual(
                    {row["id"] for row in result["videos"][0]["advertisers"]},
                    {str(entry.pk), str(other.pk)},
                )
        self.assertEqual(
            self.client.get(
                "/api/matching/videos/", {"topic": "category:insurance", "q": "없는 검색어"}
            ).json()["total"],
            0,
        )
        self.assertEqual(
            self.client.get(
                "/api/matching/videos/", {"topic": "category:insurance", "q": "제작자"}
            ).json()["total"],
            1,
        )
        automatic.active = False
        automatic.save()
        categories = self.client.get("/api/matching/home/?section=insights").json()["market"][
            "categories"
        ]
        self.assertEqual(next(row for row in categories if row["id"] == "insurance")["videos"], 0)
        self.assertEqual(
            self.client.get("/api/matching/videos/?topic=category:insurance").json()["total"], 0
        )

    def test_ready_category_results_and_next_page_do_not_call_the_classifier(self):
        entry, automatic = self.observed_company()
        automatic.product = "선크림"
        automatic.excerpt = "영상에서 나온 이름 선크림 광고"
        automatic.keywords = ["선크림"]
        automatic.save()
        self.company("함께 등장한 광고주", [("OBSERVE0001", "제작자", self.today)])
        with (
            patch("matching.home_market.classify_relation", side_effect=AssertionError),
            patch("matching.home.classify_relation", side_effect=AssertionError),
        ):
            counts = self.client.get("/api/matching/home/?section=insights").json()["market"][
                "categories"
            ]
            self.assertEqual(next(row for row in counts if row["id"] == "beauty")["videos"], 1)
            first = self.client.get("/api/matching/videos/?topic=category:beauty&limit=1").json()
            self.assertEqual((first["total"], len(first["videos"])), (1, 1))
            self.assertEqual(first["videos"][0]["advertiser"]["id"], str(entry.pk))
            self.assertEqual(len(first["videos"][0]["advertisers"]), 2)
            last = self.client.get(
                "/api/matching/videos/?topic=category:beauty&limit=1&offset=1"
            ).json()
            self.assertEqual((last["total"], last["videos"]), (1, []))

    def test_changed_relation_fallback_only_classifies_the_changed_inputs(self):
        from automation.models import AutomaticEvidence
        from automation.ppl_categories import classify_relation

        _, automatic = self.observed_company()
        automatic.product = " 선크림"
        automatic.excerpt = "영상에서 나온 이름 선크림 광고"
        automatic.save()
        AutomaticEvidence.objects.filter(pk=automatic.pk).update(
            product="맞춤형 보험", excerpt="영상에서 나온 이름 맞춤형 보험 광고"
        )
        with patch("matching.home_market.classify_relation", wraps=classify_relation) as classify:
            response = self.client.get("/api/matching/videos/?topic=category:insurance")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["total"], 1)
            self.assertEqual(classify.call_count, 1)
        self.assertEqual(
            self.client.get("/api/matching/videos/?topic=category:beauty").json()["total"], 0
        )

    def test_category_counts_merge_pending_and_ready_relations_without_duplicates(self):
        from automation.models import AutomaticBrand, AutomaticEvidence

        from .home import feed_evidence, home_entries
        from .home_market import category_counts

        entry, automatic = self.observed_company()
        automatic.product = "선크림"
        automatic.excerpt = "영상에서 나온 이름 선크림 광고"
        automatic.save()
        other_entry, other = self.company("별도 광고주", [("OBSERVE0001", "제작자", self.today)])
        other[0].candidate = automatic.candidate
        other[0].save(update_fields=["candidate"])
        brand = AutomaticBrand.objects.create(
            company=other_entry,
            identity_key="independent-category-fixture",
            brand=other_entry.name,
            verified_at=automatic.verified_at,
            expires_at=automatic.expires_at,
        )
        AutomaticEvidence.objects.create(
            evidence=other[0],
            candidate=automatic.candidate,
            brand=brand,
            product="세럼",
            excerpt="영상에서 나온 이름 세럼 광고",
            verified_at=automatic.verified_at,
            expires_at=automatic.expires_at,
        )
        # The video/channel overlaps, but this relation has an independent source input.
        AutomaticEvidence.objects.filter(pk=automatic.pk).update(product="선 크림")
        rows = category_counts(feed_evidence(home_entries(self.user)))
        beauty = next(row for row in rows if row["id"] == "beauty")
        self.assertEqual((beauty["videos"], beauty["channels"]), (1, 1))
