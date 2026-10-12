import io
from datetime import timedelta
from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from matching.models import AdvertisingCandidate, CompanyAdvertisingEvidence, CompanyDirectoryEntry

from .models import AutomaticBrand, AutomaticEvidence
from .ppl_categories import CLASSIFICATION_VERSION


class CategoryProjectionTests(TestCase):
    def setUp(self):
        now = timezone.now()
        self.entry = CompanyDirectoryEntry.objects.create(name="봄날뷰티")
        candidate = AdvertisingCandidate.objects.create(
            video_id="CATEGORY001", url="https://www.youtube.com/watch?v=CATEGORY001"
        )
        evidence = CompanyAdvertisingEvidence.objects.create(
            entry=self.entry, candidate=candidate, source="YOUTUBE", url=candidate.url
        )
        self.brand = AutomaticBrand.objects.create(
            identity_key="category-projection-fixture",
            brand="봄날뷰티",
            company=self.entry,
            verified_at=now,
            expires_at=now + timedelta(days=30),
        )
        self.edge = AutomaticEvidence.objects.create(
            evidence=evidence,
            candidate=candidate,
            brand=self.brand,
            product="선크림",
            excerpt="봄날뷰티 선크림 광고",
            keywords=["선크림"],
            verified_at=now,
            expires_at=now + timedelta(days=30),
        )

    def categories(self):
        return set(self.edge.category_rows.values_list("category", flat=True))

    def test_create_and_source_update_store_the_current_product_fields(self):
        self.assertEqual(self.categories(), {"beauty"})
        self.edge.product = "반려동물 간식"
        self.edge.excerpt = "봄날 반려동물 간식 광고"
        self.edge.save(update_fields=["product", "excerpt"])
        self.assertEqual(self.categories(), {"pets"})
        self.edge.refresh_from_db()
        self.assertEqual(self.edge.category_version, CLASSIFICATION_VERSION)

    def test_empty_update_fields_keeps_an_unsaved_relation_unclassified(self):
        edge = AutomaticEvidence()
        edge.save(update_fields=[])
        self.assertIsNone(edge.pk)
        self.assertEqual(edge.category_version, 0)

    def test_unknown_and_unrelated_updates_do_not_reclassify_ready_inputs(self):
        self.edge.excerpt = ""
        self.edge.save(update_fields=["excerpt"])
        self.assertEqual(self.categories(), set())
        with patch("automation.ppl_projection.classify_relation", side_effect=AssertionError):
            self.edge.product = "저장하지 않은 보험"
            self.edge.active = False
            self.edge.save(update_fields=["active"])
            call_command("refresh_ppl_categories", stdout=io.StringIO())
        self.edge.refresh_from_db()
        self.assertEqual(self.edge.product, "선크림")
        self.assertEqual(self.edge.category_version, CLASSIFICATION_VERSION)

    def test_brand_rename_reclassifies_only_its_relations(self):
        self.edge.product = ""
        self.edge.promoted_names = []
        self.edge.save(update_fields=["product", "promoted_names"])
        self.assertEqual(self.categories(), {"beauty"})
        self.brand.brand = "다른 광고주"
        self.brand.save(update_fields=["brand"])
        self.assertEqual(self.categories(), set())

    def test_bulk_source_write_invalidates_and_command_rebuilds(self):
        AutomaticEvidence.objects.filter(pk=self.edge.pk).update(
            product="게임 앱", excerpt="봄날 게임 앱 광고", keywords=["게임"]
        )
        self.edge.refresh_from_db()
        self.assertEqual(self.edge.category_version, 0)
        self.assertEqual(self.categories(), set())
        output = io.StringIO()
        call_command("refresh_ppl_categories", batch_size=1, stdout=output)
        self.assertEqual(self.categories(), {"games"})
        self.assertIn("Refreshed 1", output.getvalue())

    def test_bulk_brand_write_invalidates_without_retaining_wrong_category(self):
        AutomaticBrand.objects.filter(pk=self.brand.pk).update(brand="다른 광고주")
        self.edge.refresh_from_db()
        self.assertEqual(self.edge.category_version, 0)
        self.assertEqual(self.categories(), set())

    def test_reading_categories_does_not_retain_deleted_source(self):
        AutomaticEvidence.objects.filter(pk=self.edge.pk).update(excerpt="", active=False)
        self.assertEqual(self.categories(), set())
        call_command("refresh_ppl_categories", stdout=io.StringIO())
        self.assertEqual(self.categories(), set())
