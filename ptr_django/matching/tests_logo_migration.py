"""Before/after migration in a fresh isolated child-process default DB."""

import os
import subprocess
import sys
import unittest
import uuid
from unittest import skipUnless
from urllib.parse import urlsplit

if __name__ == "__main__":
    import django

    django.setup()

from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase, tag
from django.utils import timezone
from psycopg import sql

from .logo_integrity import validate_stored_logo, validation_seal
from .test_factories import synthetic_logo_content


def verify_fixture():
    # Historical migrations correctly use their original default DB in this child.
    assert connection.settings_dict["NAME"].startswith("test_logo_migration_")
    db, alias, checks = connection, "default", unittest.TestCase()
    executor = MigrationExecutor(db)
    targets = [
        ("advertiser_research", "0004_officialsourcecandidate_officialsourcereview_and_more")
        if node[0] == "advertiser_research"
        else node
        for node in executor.loader.graph.leaf_nodes()
        if node[0] != "matching"
    ] + [("matching", "0045_logo_validation_expansion")]
    executor.migrate(targets)
    old = executor.loader.project_state(targets).apps
    User = old.get_model("auth", "User")
    Business = old.get_model("matching", "BusinessAccount")
    Entry = old.get_model("matching", "CompanyDirectoryEntry")
    Logo = old.get_model("matching", "CompanyDirectoryLogo")
    placeholder = Business.objects.using(alias).create(
        user=User.objects.using(alias).create(username="placeholder")
    )
    waiting = Business.objects.using(alias).create(
        user=User.objects.using(alias).create(username="waiting"),
        status="WAITLIST",
        consented_at=timezone.now(),
    )
    draft = Entry.objects.using(alias).create(name="unsubmitted research", status="DRAFT")
    entries = [
        Entry.objects.using(alias).create(
            name=f"old-text-{i}", status="PUBLISHED", website=f"https://old{i}.example.test"
        )
        for i in range(99)
    ]
    originals = [
        Entry.objects.using(alias).create(
            name=f"original-{i}", status="PUBLISHED", website=f"https://original{i}.example.test"
        )
        for i in range(8)
    ]
    content = synthetic_logo_content()
    for entry in originals[:7]:
        Logo.objects.using(alias).create(entry=entry, content=content)
    before = list(
        Entry.objects.using(alias).order_by("id").values_list("id", "name", "status", "website")
    )
    bytes_before = list(
        Logo.objects.using(alias).order_by("entry_id").values_list("entry_id", "version", "content")
    )
    executor = MigrationExecutor(db)
    targets = executor.loader.graph.leaf_nodes()
    executor.migrate(targets)
    new = executor.loader.project_state(targets).apps
    Entry = new.get_model("matching", "CompanyDirectoryEntry")
    Business = new.get_model("matching", "BusinessAccount")
    Logo = new.get_model("matching", "CompanyDirectoryLogo")
    checks.assertEqual(
        before,
        list(
            Entry.objects.using(alias).order_by("id").values_list("id", "name", "status", "website")
        ),
    )
    checks.assertEqual(
        bytes_before,
        list(
            Logo.objects.using(alias)
            .order_by("entry_id")
            .values_list("entry_id", "version", "content")
        ),
    )
    checks.assertEqual(Entry.objects.using(alias).filter(status="PUBLISHED").count(), 107)
    checks.assertEqual(
        Entry.objects.using(alias).filter(status="PUBLISHED", logo_required=False).count(), 100
    )
    checks.assertTrue(Business.objects.using(alias).get(pk=placeholder.pk).logo_required)
    checks.assertFalse(Business.objects.using(alias).get(pk=waiting.pk).logo_required)
    checks.assertTrue(Entry.objects.using(alias).get(pk=draft.pk).logo_required)
    with checks.assertRaises(IntegrityError), transaction.atomic(using=alias):
        Entry.objects.using(alias).filter(pk=draft.pk).update(status="PUBLISHED")
    with checks.assertRaises(IntegrityError), transaction.atomic(using=alias):
        Business.objects.using(alias).filter(pk=placeholder.pk).update(status="WAITLIST")
    # Applying a genuinely decoded fixture consumes only that old row's exception.
    target = entries[0]
    version = uuid.uuid4()
    digest = validate_stored_logo(content)
    Logo.objects.using(alias).create(
        entry_id=target.pk,
        content=content,
        version=version,
        content_sha256=digest,
        validation_seal=validation_seal(Logo._meta.db_table, target.pk, version, digest),
    )
    checks.assertTrue(Entry.objects.using(alias).get(pk=target.pk).logo_required)
    with checks.assertRaises(IntegrityError), transaction.atomic(using=alias):
        Logo.objects.using(alias).filter(entry_id=target.pk).delete()
    checks.assertEqual(Entry.objects.using(alias).filter(status="PUBLISHED").count(), 107)
    print("ACTUAL_MIGRATION_CLEAR: public107 legacy_missing100 exact_pixels_versions_preserved")


@skipUnless(connection.vendor == "postgresql", "PostgreSQL migration contract")
@tag("migration")
class LogoMigrationTests(TransactionTestCase):
    def test_99_text_plus_original8_preserved_exactly_and_new_drafts_not_exempted(self):
        name = "test_logo_migration_" + uuid.uuid4().hex[:12]
        with connection.cursor() as cursor:
            cursor.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        try:
            database_url = urlsplit(os.environ["DATABASE_URL"])._replace(path="/" + name).geturl()
            result = subprocess.run(
                [sys.executable, "-m", "matching.tests_logo_migration"],
                env={**os.environ, "DATABASE_URL": database_url},
                capture_output=True,
                text=True,
                timeout=90,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("ACTUAL_MIGRATION_CLEAR", result.stdout)
        finally:
            with connection.cursor() as cursor:
                cursor.execute(
                    sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name))
                )


if __name__ == "__main__":
    verify_fixture()
