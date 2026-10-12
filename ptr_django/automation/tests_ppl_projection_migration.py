from datetime import timedelta

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase, tag
from django.utils import timezone

from .ppl_categories import CLASSIFICATION_VERSION


@tag("migration")
class CategoryProjectionMigrationTests(TransactionTestCase):
    def test_backfill_old_slot_writes_and_schema_round_trip_preserve_sources(self):
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes()
        previous = [
            ("advertiser_research", "0010_youtube_advertiser_sources")
            if node[0] == "advertiser_research"
            else ("matching", "0060_ppl_identity_merge")
            if node[0] == "matching"
            else node
            for node in latest
        ]
        try:
            executor.migrate(previous)
            old = executor.loader.project_state(previous).apps
            Entry = old.get_model("matching", "CompanyDirectoryEntry")
            Candidate = old.get_model("matching", "AdvertisingCandidate")
            Evidence = old.get_model("matching", "CompanyAdvertisingEvidence")
            Brand = old.get_model("advertiser_research", "AutomaticBrand")
            Edge = old.get_model("advertiser_research", "AutomaticEvidence")
            now = timezone.now()
            entry = Entry.objects.create(name="합성 마이그레이션 광고주")
            brand = Brand.objects.create(
                company=entry,
                identity_key="migration-category-fixture",
                brand=entry.name,
                verified_at=now,
                expires_at=now + timedelta(days=30),
            )

            def make_edge(video_id, product, excerpt):
                candidate = Candidate.objects.create(
                    video_id=video_id, url=f"https://www.youtube.com/watch?v={video_id}"
                )
                evidence = Evidence.objects.create(
                    entry=entry, candidate=candidate, source="YOUTUBE", url=candidate.url
                )
                return Edge.objects.create(
                    evidence=evidence,
                    candidate=candidate,
                    brand=brand,
                    product=product,
                    excerpt=excerpt,
                    verified_at=now,
                    expires_at=now + timedelta(days=30),
                )

            first = make_edge("MIGRATE0001", "선크림", "선크림 광고")
            unknown = make_edge("MIGRATE0002", "", "확인된 홍보명만 있습니다")
            source_fields = [
                "pk",
                "evidence_id",
                "brand_id",
                "candidate_id",
                "product",
                "excerpt",
                "keywords",
                "promoted_names",
                "verified_at",
                "expires_at",
                "active",
            ]
            before = list(Edge.objects.order_by("pk").values_list(*source_fields))
            executor = MigrationExecutor(connection)
            executor.migrate(latest)
            current = executor.loader.project_state(latest).apps
            NewEdge = current.get_model("advertiser_research", "AutomaticEvidence")
            Category = current.get_model("advertiser_research", "AutomaticEvidenceCategory")
            self.assertEqual(list(Edge.objects.order_by("pk").values_list(*source_fields)), before)
            self.assertEqual(
                set(
                    Category.objects.filter(evidence_id=first.pk).values_list("category", flat=True)
                ),
                {"beauty"},
            )
            self.assertEqual(
                NewEdge.objects.get(pk=unknown.pk).category_version, CLASSIFICATION_VERSION
            )
            self.assertFalse(Category.objects.filter(evidence_id=unknown.pk).exists())

            # The predecessor model knows neither the new field nor the new table.
            first.product, first.excerpt = "보험", "보험 광고"
            first.save(update_fields=["product", "excerpt"])
            self.assertEqual(NewEdge.objects.get(pk=first.pk).category_version, 0)
            self.assertFalse(Category.objects.filter(evidence_id=first.pk).exists())
            inserted = make_edge("MIGRATE0003", "게임 앱", "게임 앱 광고")
            self.assertEqual(NewEdge.objects.get(pk=inserted.pk).category_version, 0)
            after = list(Edge.objects.order_by("pk").values_list(*source_fields))
            executor = MigrationExecutor(connection)
            executor.migrate(previous)
            self.assertEqual(list(Edge.objects.order_by("pk").values_list(*source_fields)), after)
            executor = MigrationExecutor(connection)
            executor.migrate(latest)
            self.assertEqual(list(Edge.objects.order_by("pk").values_list(*source_fields)), after)
            self.assertEqual(
                set(
                    Category.objects.filter(evidence_id=first.pk).values_list("category", flat=True)
                ),
                {"insurance"},
            )
            self.assertEqual(
                set(
                    Category.objects.filter(evidence_id=inserted.pk).values_list(
                        "category", flat=True
                    )
                ),
                {"games"},
            )
            # The old collector does not know the new reverse FK. Deletion must
            # still clean this disposable child table without an FK violation.
            Edge.objects.filter(pk=inserted.pk).delete()
            self.assertFalse(Category.objects.filter(evidence_id=inserted.pk).exists())
        finally:
            MigrationExecutor(connection).migrate(latest)
