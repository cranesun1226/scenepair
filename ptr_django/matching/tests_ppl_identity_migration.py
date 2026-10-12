"""Additive schema compatibility with the preceding branch checkpoint."""

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase, tag


@tag("migration")
class PplIdentityMigrationTests(TransactionTestCase):
    def test_sources_survive_expansion_old_slot_writes_and_schema_rollback(self):
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes()
        previous = [
            ("matching", "0058_chat_stage_merge") if node[0] == "matching" else node
            for node in latest
        ]
        try:
            executor.migrate(previous)
            old = executor.loader.project_state(previous).apps
            Entry = old.get_model("matching", "CompanyDirectoryEntry")
            Evidence = old.get_model("matching", "CompanyAdvertisingEvidence")
            entry = Entry.objects.create(name="합성 이전 슬롯")
            first = Evidence.objects.create(
                entry=entry,
                source="YOUTUBE",
                url="https://www.youtube.com/watch?v=OLDWRITE001",
                video_id="OLDWRITE001",
                title="원본 제목",
            )
            variant = Evidence.objects.create(
                entry=entry, source="YOUTUBE", url="https://youtu.be/OLDWRITE002", video_id=""
            )
            fields = ("pk", "entry_id", "source", "url", "video_id", "title", "checked_on")
            before = list(Evidence.objects.order_by("pk").values_list(*fields))
            executor = MigrationExecutor(connection)
            executor.migrate(latest)
            NewEvidence = executor.loader.project_state(latest).apps.get_model(
                "matching", "CompanyAdvertisingEvidence"
            )
            self.assertEqual(list(Evidence.objects.order_by("pk").values_list(*fields)), before)
            self.assertTrue(NewEvidence.objects.get(pk=first.pk).video_identity_current)
            self.assertFalse(NewEvidence.objects.get(pk=variant.pk).video_identity_current)
            # The old model knows nothing about the generated column or new index.
            inserted = Evidence.objects.create(
                entry=entry,
                source="YOUTUBE",
                url="https://www.youtube.com/watch?v=OLDWRITE003",
                video_id="OLDWRITE003",
            )
            self.assertTrue(NewEvidence.objects.get(pk=inserted.pk).video_identity_current)
            Evidence.objects.filter(pk=first.pk).update(
                url="https://www.youtube.com/watch?v=NEWWRITE001"
            )
            self.assertFalse(NewEvidence.objects.get(pk=first.pk).video_identity_current)
            from .ppl import canonical_evidence

            self.assertEqual(
                canonical_evidence(NewEvidence.objects.filter(pk=first.pk))
                .values_list("_video_id", flat=True)
                .get(),
                "NEWWRITE001",
            )
            Evidence.objects.filter(pk=first.pk).update(video_id="NEWWRITE001")
            self.assertTrue(NewEvidence.objects.get(pk=first.pk).video_identity_current)
            after_writes = list(Evidence.objects.order_by("pk").values_list(*fields))
            MigrationExecutor(connection).migrate(previous)
            self.assertEqual(
                list(Evidence.objects.order_by("pk").values_list(*fields)), after_writes
            )
            MigrationExecutor(connection).migrate(latest)
            self.assertEqual(
                list(Evidence.objects.order_by("pk").values_list(*fields)), after_writes
            )
        finally:
            MigrationExecutor(connection).migrate(latest)
