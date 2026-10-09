import io
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.db.migrations.recorder import MigrationRecorder
from django.test import TestCase, override_settings


@override_settings(
    ADVERTISER_RESEARCH_ENABLED=False,
)
class OfficialFloorTests(TestCase):
    def check(self, **mode):
        output = io.StringIO()
        call_command("official_source_check", stdout=output, **mode)
        return output.getvalue().strip()

    def test_code_and_schema_contracts_remain_required_with_collection_off(self):
        self.assertEqual(self.check(compatible=True), "official-review-v5")
        self.assertEqual(self.check(schema_compatible=True), "official-review-schema-v3")

    def test_code_contract_is_available_before_migration_but_schema_contract_fails(self):
        MigrationRecorder(connection).migration_qs.filter(
            app="advertiser_research",
            name="0004_officialsourcecandidate_officialsourcereview_and_more",
        ).delete()
        self.assertEqual(self.check(compatible=True), "official-review-v5")
        with self.assertRaises(CommandError):
            self.check(schema_compatible=True)

    def test_recorded_migration_with_missing_tables_does_not_pass_schema(self):
        with patch.object(connection.introspection, "table_names", return_value=[]):
            with self.assertRaises(CommandError):
                self.check(schema_compatible=True)

    def test_missing_columns_fail_closed(self):
        with patch.object(connection.introspection, "get_table_description", return_value=[]):
            with self.assertRaises(CommandError):
                self.check(schema_compatible=True)

    def test_automatic_evidence_schema_is_required_even_when_collection_is_off(self):
        MigrationRecorder(connection).migration_qs.filter(
            app="advertiser_research", name="0007_automatic_decision_audit"
        ).delete()
        self.assertEqual(self.check(compatible=True), "official-review-v5")
        with self.assertRaises(CommandError):
            self.check(schema_compatible=True)

    def test_source_identity_migration_is_required_even_when_collection_is_off(self):
        MigrationRecorder(connection).migration_qs.filter(
            app="advertiser_research", name="0010_youtube_advertiser_sources"
        ).delete()
        self.assertEqual(self.check(compatible=True), "official-review-v5")
        with self.assertRaises(CommandError):
            self.check(schema_compatible=True)

    def test_identity_anchor_table_missing_fails_schema(self):
        from automation.models import AutomaticIdentityAnchor

        table_names = connection.introspection.table_names

        def without_anchors(cursor=None, **kwargs):
            return [
                name
                for name in table_names(cursor, **kwargs)
                if name != AutomaticIdentityAnchor._meta.db_table
            ]

        with patch.object(connection.introspection, "table_names", side_effect=without_anchors):
            with self.assertRaises(CommandError):
                self.check(schema_compatible=True)

    def test_handoff_migration_is_required_when_collection_is_disabled(self):
        MigrationRecorder(connection).migration_qs.filter(
            app="matching", name="0054_reviewed_youtube_signup_handoff"
        ).delete()
        with self.assertRaises(CommandError):
            self.check(schema_compatible=True)

    def test_handoff_review_table_missing_fails_schema(self):
        from matching.models import CompanyIdentityHandoffReview

        table_names = connection.introspection.table_names

        def without_reviews(cursor=None, **kwargs):
            return [
                name
                for name in table_names(cursor, **kwargs)
                if name != CompanyIdentityHandoffReview._meta.db_table
            ]

        with patch.object(connection.introspection, "table_names", side_effect=without_reviews):
            with self.assertRaises(CommandError):
                self.check(schema_compatible=True)

    def test_handoff_review_immutable_trigger_disabled_fails_schema(self):
        with connection.cursor() as cursor:
            cursor.execute(
                "ALTER TABLE matching_companyidentityhandoffreview DISABLE TRIGGER identity_handoff_immutable"
            )
        with self.assertRaises(CommandError):
            self.check(schema_compatible=True)

    def test_automatic_schema_readiness_does_not_skip_disabled_collection(self):
        MigrationRecorder(connection).migration_qs.filter(
            app="matching", name="0054_reviewed_youtube_signup_handoff"
        ).delete()
        with override_settings(ADVERTISER_AUTOMATIC_ENABLED=False), self.assertRaises(CommandError):
            call_command("automatic_collection_check", schema_compatible=True)

    def test_missing_canonical_video_column_blocks_schema_and_migrated_release(self):
        from matching.models import CompanyAdvertisingEvidence

        # The normal migrated PostgreSQL schema passes before only one column is hidden.
        self.assertEqual(self.check(schema_compatible=True), "official-review-schema-v3")
        describe = connection.introspection.get_table_description

        def without_video_id(cursor, table_name, **kwargs):
            columns = describe(cursor, table_name, **kwargs)
            if table_name == CompanyAdvertisingEvidence._meta.db_table:
                return [column for column in columns if column.name != "video_id"]
            return columns

        with patch.object(
            connection.introspection, "get_table_description", side_effect=without_video_id
        ):
            with self.assertRaisesMessage(CommandError, "공식 검수 컬럼이 확인되지 않았습니다."):
                self.check(schema_compatible=True)
            # Execute the real migrated release path; the same schema failure stops it
            # before the live-readiness command can record advertising history.
            with self.assertRaisesMessage(CommandError, "공식 검수 컬럼이 확인되지 않았습니다."):
                call_command("release_check", "migrated", stdout=io.StringIO())
        self.assertEqual(self.check(schema_compatible=True), "official-review-schema-v3")
