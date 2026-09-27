"""기존 Google 계정이 있는 DB에서 실제 업그레이드 결과를 검증한다."""

from unittest import skipUnless

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from matching.tests_migrations import IsolatedMigrationTests


@skipUnless(connection.vendor == "postgresql", "격리 스키마 마이그레이션 검사")
class AccountUpgradeTests(IsolatedMigrationTests):
    def test_google_upgrade_disables_access_and_collection_but_keeps_records_and_staff(self):
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes()
        try:
            executor.migrate([("creators", "0001_initial")])
            old = executor.loader.project_state([("creators", "0001_initial")]).apps
            user_model = old.get_model("auth", "User")
            user = user_model.objects.create(username="google_upgrade", is_active=True)
            staff = user_model.objects.create(
                username="google_staff_upgrade", is_active=True, is_staff=True
            )
            identity = old.get_model("creators", "GoogleIdentity")
            identity.objects.create(user=user, subject="synthetic-upgrade")
            identity.objects.create(user=staff, subject="synthetic-staff-upgrade")
            grant = old.get_model("creators", "OAuthGrant").objects.create(
                user=user,
                subject="synthetic-upgrade",
                scopes=[],
                access_encrypted="synthetic-encrypted",
                expires_at=timezone.now(),
                active=True,
            )
            channel = old.get_model("creators", "Channel").objects.create(
                user=user,
                grant=grant,
                youtube_id="synthetic-upgrade-channel",
                metadata={"title": "검증 기록"},
                next_sync_at=timezone.now(),
            )
            job = old.get_model("creators", "SyncJob").objects.create(
                channel=channel, run_at=timezone.now()
            )
            executor = MigrationExecutor(connection)
            executor.migrate(latest)
            new = executor.loader.project_state(latest).apps
            self.assertFalse(new.get_model("auth", "User").objects.get(pk=user.pk).is_active)
            self.assertTrue(new.get_model("auth", "User").objects.get(pk=staff.pk).is_active)
            self.assertFalse(
                new.get_model("creators", "OAuthGrant").objects.get(pk=grant.pk).active
            )
            saved = new.get_model("creators", "Channel").objects.get(pk=channel.pk)
            self.assertEqual(saved.status, "REAUTH_REQUIRED")
            self.assertEqual(saved.metadata, {"title": "검증 기록"})
            self.assertEqual(
                new.get_model("creators", "SyncJob").objects.get(pk=job.pk).status, "FAILED"
            )
        finally:
            pass
