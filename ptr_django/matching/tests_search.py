from datetime import timedelta
from itertools import permutations
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from .models import AdvertisingCandidate, CompanyDirectoryEntry
from .tests_home import HomeTests


class KeywordSpellingTests(SimpleTestCase):
    def test_rankings_choose_stable_observed_spelling_and_unique_video_counts(self):
        from .search import top_keywords, weekly_keywords

        rows = [
            ("first", "https://www.youtube.com/watch?v=KEYWORD0001", ["선 크림", "VPN"]),
            ("first", "https://youtu.be/KEYWORD0001", ["선크림", "vpn"]),
            ("second", "https://www.youtube.com/watch?v=KEYWORD0002", ["  선  크림 ", "ＶＰＮ"]),
        ]
        with patch("automation.models.AutomaticEvidence.objects.filter") as filtered:
            for ordered in permutations(rows):
                with self.subTest(order=[url for _, url, _ in ordered]):
                    filtered.return_value.values_list.return_value = ordered
                    self.assertEqual(
                        top_keywords(["first", "second"]),
                        {"first": ["VPN", "선크림"], "second": ["VPN", "선크림"]},
                    )
                    filtered.return_value.values_list.return_value = [
                        (url, keywords) for _, url, keywords in ordered
                    ]
                    weekly = weekly_keywords(
                        CompanyDirectoryEntry.objects.none(),
                        timezone.now() - timedelta(days=7),
                        minimum=2,
                    )
                    self.assertEqual(weekly["sample"], 2)
                    self.assertEqual(
                        weekly["items"],
                        [{"keyword": "VPN", "videos": 2}, {"keyword": "선크림", "videos": 2}],
                    )


class SearchTests(TestCase):
    def setUp(self):
        HomeTests.setUp(self)

    def company(self, *args, **kwargs):
        return HomeTests.company(self, *args, **kwargs)

    def automatic(self, entry, evidence, keywords, product="", brand=None):
        from automation.models import AutomaticBrand, AutomaticEvidence

        video_id = evidence.url.rsplit("=", 1)[1]
        candidate = AdvertisingCandidate.objects.create(video_id=video_id, url=evidence.url)
        brand = AutomaticBrand.objects.create(
            identity_key=video_id,
            brand=brand or entry.name,
            company=entry,
            website=entry.website,
            verified_at=timezone.now(),
            expires_at=timezone.now() + timedelta(days=30),
        )
        return AutomaticEvidence.objects.create(
            evidence=evidence,
            candidate=candidate,
            brand=brand,
            product=product,
            keywords=keywords,
            excerpt="원문",
            verified_at=timezone.now(),
            expires_at=timezone.now() + timedelta(days=30),
        )

    def search(self, query):
        response = self.client.get("/api/matching/advertisers/", {"keyword": query})
        self.assertEqual(response.status_code, 200)
        return response.json()["advertisers"]

    def test_keywords_products_and_brands_find_advertisers_with_reason(self):
        sun, (sun_video,) = self.company("햇살화장품", [("AAAAAAAAAA1", "채널 가", self.today)])
        self.automatic(sun, sun_video, ["선크림", "자외선 차단제"], product="톤업 크림")
        named, _ = self.company("선크림연구소")
        app, (app_video,) = self.company("머니랩", [("BBBBBBBBBB1", "채널 나", self.today)])
        self.automatic(app, app_video, ["가계부 앱"], product="머니플래너", brand="머니플래너")

        rows = self.search("선 크림")
        self.assertEqual(
            [(row["name"], row["match"]["field"]) for row in rows],
            [("햇살화장품", "keyword")],
        )
        self.assertEqual(rows[0]["match"]["value"], "선크림")
        self.assertEqual(rows[0]["keywords"], ["선크림", "자외선 차단제"])
        # 이름·브랜드 일치가 키워드 일치보다 먼저 온다.
        rows = self.search("선크림")
        self.assertEqual([row["name"] for row in rows], ["선크림연구소", "햇살화장품"])
        self.assertEqual(rows[0]["match"], {"field": "name", "value": "선크림연구소"})
        ranked = self.client.get(
            "/api/matching/advertisers/", {"keyword": "선크림", "ordering": "ppl", "limit": 1}
        ).json()
        self.assertEqual(ranked["total"], 2)
        self.assertEqual(ranked["advertisers"][0]["name"], "선크림연구소")
        self.assertEqual(ranked["advertisers"][0]["ppl_videos"], 0)
        self.assertEqual(self.search("톤업")[0]["match"]["field"], "product")
        self.assertEqual(
            self.search("머니플래너")[0]["match"], {"field": "brand", "value": "머니플래너"}
        )
        self.assertEqual(self.search("가계부")[0]["name"], "머니랩")
        self.assertEqual(self.search("없는 검색어"), [])
        self.assertIsNone(
            self.client.get("/api/matching/advertisers/").json()["advertisers"][0]["match"]
        )
        self.assertEqual(named.evidence.filter(source="YOUTUBE").count(), 0)

    def test_hidden_or_expired_sources_are_not_searchable(self):
        from automation.models import EvidenceContext

        entry, (evidence,) = self.company("조용한 기업", [("CCCCCCCCCC1", "채널 다", self.today)])
        automatic = self.automatic(entry, evidence, ["무선 청소기"])
        self.assertEqual(len(self.search("청소기")), 1)
        automatic.active = False
        automatic.save()
        self.assertEqual(self.search("청소기"), [])
        # 만료된 API 제목은 화면에서 숨기므로 검색 근거로도 쓰지 않는다.
        other, (titled,) = self.company("제목 기업", [("DDDDDDDDDD1", "채널 라", self.today)])
        self.assertEqual(self.search("제목 기업 영상")[0]["match"]["field"], "title")
        candidate = AdvertisingCandidate.objects.create(video_id="DDDDDDDDDD1", url=titled.url)
        titled.candidate = candidate
        titled.save()
        EvidenceContext.objects.create(
            evidence=titled,
            candidate=candidate,
            company=other,
            reviewed_at=timezone.now(),
            api_metadata_expires_at=timezone.now() - timedelta(seconds=1),
        )
        self.assertEqual(self.search("제목 기업 영상"), [])
        hidden = CompanyDirectoryEntry.objects.create(
            name="청소기 비공개", website="https://hidden.example.com"
        )
        self.assertNotIn(str(hidden.pk), str(self.search("청소기 비공개")))

    def test_promoted_alias_names_find_company_and_all_visible_video_advertisers(self):
        entry, (evidence,) = self.company("대표 광고주", [("ALIAS000001", "제작자", self.today)])
        related, _ = self.company("함께 나온 광고주", [("ALIAS000001", "제작자", self.today)])
        self.company("숨긴 광고주", [("ALIAS000001", "제작자", self.today)], False)
        automatic = self.automatic(entry, evidence, [], product="휴대폰", brand="아정당")
        automatic.promoted_names = ["아정당", "아정당 모바일", "Gaon Mobile"]
        automatic.save(update_fields=["promoted_names"])
        for term, matched in (
            ("아정당 모바일", "아정당 모바일"),
            ("아정당모바일", "아정당 모바일"),
            ("아 정 당 모 바 일", "아정당 모바일"),
            ("gaon mobile", "Gaon Mobile"),
            ("GAONMOBILE", "Gaon Mobile"),
        ):
            with self.subTest(term=term):
                rows = self.search(term)
                self.assertEqual([row["id"] for row in rows], [str(entry.pk)])
                self.assertEqual(rows[0]["match"], {"field": "brand", "value": matched})
                result = self.client.get("/api/matching/videos/", {"q": term}).json()
                self.assertEqual(result["total"], 1)
                self.assertEqual(
                    {row["id"] for row in result["videos"][0]["advertisers"]},
                    {str(entry.pk), str(related.pk)},
                )

    def test_brand_search_and_explanation_require_current_public_video_evidence(self):
        from automation.models import AutomaticBrand, AutomaticEvidence, VideoSnapshot

        entry, (evidence,) = self.company("독립 관리 기업", [("BRAND000002", "제작자", self.today)])
        name = "영상에서만 확인한 홍보명"
        automatic = self.automatic(entry, evidence, [], brand=name)
        now, future = timezone.now(), timezone.now() + timedelta(days=30)
        snapshot = VideoSnapshot.objects.create(
            candidate=automatic.candidate,
            available=True,
            paid_promotion=True,
            fetched_at=now,
            expires_at=future,
        )
        self.assertEqual(self.search(name)[0]["match"], {"field": "brand", "value": name})
        self.assertEqual(self.client.get("/api/matching/videos/", {"q": name}).json()["total"], 1)
        for state in (
            "inactive",
            "evidence_expired",
            "brand_expired",
            "ignored",
            "not_sponsored",
            "snapshot_expired",
            "unavailable",
        ):
            with self.subTest(state=state):
                AutomaticEvidence.objects.filter(pk=automatic.pk).update(
                    active=state != "inactive",
                    expires_at=now - timedelta(seconds=1)
                    if state == "evidence_expired"
                    else future,
                )
                AutomaticBrand.objects.filter(pk=automatic.brand_id).update(
                    expires_at=now - timedelta(seconds=1) if state == "brand_expired" else future
                )
                AdvertisingCandidate.objects.filter(pk=automatic.candidate_id).update(
                    status="IGNORED" if state == "ignored" else "NEW"
                )
                VideoSnapshot.objects.filter(pk=snapshot.pk).update(
                    available=state != "unavailable",
                    paid_promotion=state != "not_sponsored",
                    expires_at=now - timedelta(seconds=1)
                    if state == "snapshot_expired"
                    else future,
                )
                self.assertEqual(self.search(name), [])
                self.assertEqual(
                    self.client.get("/api/matching/videos/", {"q": name}).json()["total"], 0
                )
                # 독립 수동 기업의 이름과 소개는 PPL이 없어도 계속 찾을 수 있다.
                manual = self.search(entry.name)[0]
                self.assertEqual(manual["ppl_videos"], 0)
                self.assertEqual(manual["match"], {"field": "name", "value": entry.name})
                CompanyDirectoryEntry.objects.filter(pk=entry.pk).update(
                    description=f"독립적으로 등록한 {name} 안내"
                )
                explained = self.search(name)[0]
                self.assertEqual(explained["id"], str(entry.pk))
                self.assertEqual(explained["match"], {"field": "description", "value": ""})
                self.assertEqual(explained["ppl_videos"], 0)
                CompanyDirectoryEntry.objects.filter(pk=entry.pk).update(description="")

    def test_promoted_alias_names_follow_active_expiry_and_publication_gates(self):
        entry, (evidence,) = self.company("대표 광고주", [("ALIAS000002", "제작자", self.today)])
        automatic = self.automatic(entry, evidence, [])
        automatic.promoted_names = ["독립 서비스명"]
        automatic.save(update_fields=["promoted_names"])

        def absent():
            self.assertEqual(self.search("독립 서비스명"), [])
            self.assertEqual(
                self.client.get("/api/matching/videos/", {"q": "독립 서비스명"}).json()["total"],
                0,
            )

        automatic.active = False
        automatic.save(update_fields=["active"])
        absent()
        automatic.active, automatic.expires_at = True, timezone.now() - timedelta(seconds=1)
        automatic.save(update_fields=["active", "expires_at"])
        absent()
        automatic.expires_at = timezone.now() + timedelta(days=30)
        automatic.save(update_fields=["expires_at"])
        automatic.brand.expires_at = timezone.now() - timedelta(seconds=1)
        automatic.brand.save(update_fields=["expires_at"])
        absent()
        automatic.brand.expires_at = timezone.now() + timedelta(days=30)
        automatic.brand.save(update_fields=["expires_at"])
        CompanyDirectoryEntry.objects.filter(pk=entry.pk).update(status="HIDDEN")
        absent()

    def test_promoted_name_search_only_matches_string_array_members_and_escapes_wildcards(self):
        entry, (evidence,) = self.company("대표 광고주", [("ALIAS000003", "제작자", self.today)])
        automatic = self.automatic(entry, evidence, [])
        automatic.promoted_names = ["Gaon Mobile", {"metadata": "원문 밖 정보"}]
        automatic.save(update_fields=["promoted_names"])
        self.assertEqual(len(self.search("Gaon Mobile")), 1)
        for term in ("metadata", "원문 밖 정보", "[", '"', "%", "_"):
            with self.subTest(term=term):
                self.assertEqual(self.search(term), [])
        automatic.promoted_names = {"metadata": "Gaon Mobile"}
        automatic.save(update_fields=["promoted_names"])
        self.assertEqual(self.search("Gaon Mobile"), [])

    def test_keyword_search_uses_values_and_not_json_syntax(self):
        entry, (evidence,) = self.company("키워드 광고주", [("ALIAS000004", "제작자", self.today)])
        automatic = self.automatic(entry, evidence, ["Gaon Mobile", "상품 20%"])
        self.assertEqual(
            self.search("GaonMobile")[0]["match"], {"field": "keyword", "value": "Gaon Mobile"}
        )
        self.assertEqual(self.search("20%")[0]["match"], {"field": "keyword", "value": "상품 20%"})
        for term in ("[", "]", '"', "_", "metadata"):
            with self.subTest(term=term):
                self.assertEqual(self.search(term), [])
                self.assertEqual(
                    self.client.get("/api/matching/videos/", {"q": term}).json()["total"], 0
                )
        automatic.keywords = {"metadata": "Gaon Mobile"}
        automatic.save(update_fields=["keywords"])
        self.assertEqual(self.search("Gaon Mobile"), [])

    def test_known_invalid_source_is_not_used_for_keyword_rankings(self):
        from automation.models import VideoSnapshot

        from .advertisers import visible_advertisers
        from .search import top_keywords, weekly_keywords

        entry, (evidence,) = self.company("독립 관리 기업", [("ALIAS000005", "제작자", self.today)])
        automatic = self.automatic(entry, evidence, ["확인한제품"])
        snapshot = VideoSnapshot.objects.create(
            candidate=automatic.candidate,
            available=True,
            paid_promotion=True,
            fetched_at=timezone.now(),
            expires_at=timezone.now() + timedelta(days=30),
        )
        entries = visible_advertisers().filter(pk=entry.pk)
        since = timezone.now() - timedelta(days=7)
        self.assertEqual(top_keywords([entry.pk]), {entry.pk: ["확인한제품"]})
        self.assertEqual(weekly_keywords(entries, since)["sample"], 1)
        for changes in [
            {"paid_promotion": False},
            {"paid_promotion": True, "available": False},
            {"available": True, "expires_at": timezone.now() - timedelta(seconds=1)},
        ]:
            with self.subTest(changes=changes):
                VideoSnapshot.objects.filter(pk=snapshot.pk).update(**changes)
                self.assertEqual(top_keywords([entry.pk]), {})
                self.assertEqual(weekly_keywords(entries, since)["sample"], 0)
                self.assertEqual(self.search("확인한제품"), [])
                self.assertTrue(entries.exists())

    def test_video_search_and_weekly_keywords(self):
        from .home import home_data
        from .search import weekly_keywords

        sun, (first,) = self.company("햇살화장품", [("EEEEEEEEEE1", "채널 마", self.today)])
        self.automatic(sun, first, ["선크림", "자외선 차단제", "톤업 크림"])
        app, (second,) = self.company("머니랩", [("FFFFFFFFFF1", "채널 바", self.today)])
        self.automatic(app, second, ["선 크림"])
        response = self.client.get("/api/matching/videos/", {"q": "선크림"})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["total"], 2)
        self.assertEqual(data["videos"][0]["keywords"], ["선 크림"])
        self.assertEqual(
            self.client.get("/api/matching/videos/", {"q": "가계부"}).json()["total"], 0
        )
        self.assertEqual(self.client.get("/api/matching/videos/").json()["total"], 2)
        since = timezone.now() - timedelta(days=7)
        entries = CompanyDirectoryEntry.objects.filter(status="PUBLISHED")
        ranked = weekly_keywords(entries, since, minimum=2)
        self.assertEqual(ranked["sample"], 2)
        self.assertEqual(ranked["items"][0], {"keyword": "선크림", "videos": 2})
        # 표본이 기준보다 적으면 순위를 만들지 않는다.
        self.assertEqual(home_data(self.user)["keywords"]["items"], [])
        self.assertEqual(home_data(self.user)["keywords"]["sample"], 2)
        self.client.logout()
        self.assertEqual(self.client.get("/api/matching/videos/").status_code, 401)
