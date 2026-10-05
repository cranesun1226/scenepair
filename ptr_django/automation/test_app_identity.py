"""Package consolidation must not change existing database or permission identities."""

from django.apps import apps
from django.db.migrations.loader import MigrationLoader
from django.test import SimpleTestCase

from .models import BrandSuggestion, CollectionJob


class AutomationIdentityTests(SimpleTestCase):
    def test_renamed_package_preserves_historical_app_and_tables(self):
        config = apps.get_app_config("advertiser_research")
        self.assertEqual(config.name, "automation")
        self.assertEqual(config.label, "advertiser_research")
        self.assertEqual(BrandSuggestion._meta.app_label, "advertiser_research")
        self.assertEqual(BrandSuggestion._meta.db_table, "advertiser_research_brandsuggestion")
        self.assertEqual(CollectionJob._meta.db_table, "advertiser_research_collectionjob")

    def test_existing_migrations_load_under_the_historical_label(self):
        loader = MigrationLoader(None, load=False)
        loader.load_disk()
        self.assertIn(("advertiser_research", "0001_initial"), loader.disk_migrations)
        self.assertIn(
            ("advertiser_research", "0005_deleted_company_archive"), loader.disk_migrations
        )
        self.assertFalse(any(label == "automation" for label, name in loader.disk_migrations))
