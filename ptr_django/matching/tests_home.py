from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.utils import timezone

from creators.models import Channel, CreatorProfile

from .directory_services import transition_entries
from .models import AdvertisingCandidate, CompanyAdvertisingEvidence, CompanyDirectoryEntry
from .test_factories import directory_logo


class HomeTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="creator")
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

    def test_feed_ranks_and_newcomers_follow_confirmed_ppl(self):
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
        self.assertEqual(data["feed"]["new_24h"], 1)
        self.assertEqual(data["window_days"], 7)
        self.assertIsNone(data["updated_at"])
        # 최근 7일 확인 편수로 순위를 정하고, 30일 전 근거는 순위에 넣지 않는다.
        self.assertEqual(
            [(row["advertiser"]["name"], row["videos"], row["channels"]) for row in data["brands"]],
            [("꾸준한 브랜드", 2, 2), ("새 브랜드", 1, 1)],
        )
        # 포투런이 처음 확인한 시점이 최근인 기업만 새로 등장한 브랜드다.
        self.assertEqual(
            [row["advertiser"]["name"] for row in data["new_brands"]],
            ["새 브랜드"],
        )
        self.assertEqual(data["new_brands"][0]["first_checked_on"], self.today.isoformat())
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
        self.assertEqual(data["brands"], [])

    def test_requires_creator_session(self):
        self.client.logout()
        self.assertEqual(self.client.get("/api/matching/home/").status_code, 401)
