"""구형 QA 정리는 복원 DB만 대상으로 하며 실제 계정·가격·채널을 보존한다."""

import io
from unittest import skipUnless

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import SimpleTestCase, override_settings
from django.utils import timezone

from matching.management.commands.prepare_local_advertisers import (
    legacy_qa_plan,
    preservation_report,
    prune_legacy_qa,
    stage_incomplete_advertisers,
)
from matching.tests_migrations import IsolatedMigrationTests


class LocalUpgradeGuardTests(SimpleTestCase):
    @override_settings(DEBUG=False)
    def test_production_is_rejected_before_database_access(self):
        with self.assertRaisesMessage(CommandError, "로컬 PostgreSQL"):
            call_command("prepare_local_advertisers", stdout=io.StringIO())

    @override_settings(DEBUG=True)
    def test_original_database_cannot_be_pruned(self):
        with self.assertRaisesMessage(CommandError, "다른 복원 DB"):
            call_command(
                "prepare_local_advertisers",
                apply=True,
                target_database=connection.settings_dict["NAME"],
                stdout=io.StringIO(),
            )


@skipUnless(connection.vendor == "postgresql", "로컬 PostgreSQL 복원 스키마 검증")
class LocalUpgradePreservationTests(IsolatedMigrationTests):
    def fixture(self, stage="0038_advertiser_expansion", title="QA 이전 협업"):
        apps = self.migrate(stage)
        User = apps.get_model("auth", "User")
        now = timezone.now()
        owner = User.objects.create(username="existing-business", password="preserved-hash")
        creator = User.objects.create(username="existing-creator")
        business = apps.get_model("matching", "BusinessAccount").objects.create(
            user=owner,
            name="보존 기업",
            website="https://brand.example.test",
            status="REVIEW_APPROVED",
            directory_registered_at=now,
            consented_at=now,
        )
        channel = apps.get_model("creators", "Channel").objects.create(
            user=creator,
            youtube_id="existing-channel",
            metadata={"title": "기존 채널"},
            status="CONNECTED",
            avg_views=23456,
            next_sync_at=now,
        )
        profile = apps.get_model("matching", "CollaborationProfile").objects.create(
            channel=channel,
            consented_at=now,
            analytics_consent_version="audience-v1",
            analytics_consented_at=now,
        )
        for index, code in enumerate(["BRANDED", "PLANNED", "SIMPLE", "SHORTS"]):
            apps.get_model("matching", "CollaborationPrice").objects.create(
                profile=profile,
                ppl_type=code,
                amount=(index + 1) * 100000,
            )
        campaign = apps.get_model("matching", "Campaign").objects.create(
            business=business,
            title=title,
            budget_min=100000,
            budget_max=200000,
        )
        offer = apps.get_model("matching", "MatchOffer").objects.create(
            campaign=campaign,
            channel=channel,
            source="BUSINESS_SOURCED",
            status="SENT",
            expires_at=now,
        )
        message = apps.get_model("matching", "Message").objects.create(
            offer=offer,
            author=creator,
            side="creator",
            text="QA 대화",
        )
        apps.get_model("matching", "RoomReadCursor").objects.create(
            offer=offer,
            user=creator,
            last_read_id=message.pk,
        )
        apps.get_model("matching", "RoomFile").objects.create(
            offer=offer,
            uploader=creator,
            message=message,
            filename="qa.txt",
            content_type="text/plain",
            content=b"QA file",
            size=7,
        )
        apps.get_model("matching", "Notification").objects.create(
            user=creator,
            surface="creator",
            text="QA 알림",
            target=f"offer:{offer.pk}",
        )
        apps.get_model("matching", "Notification").objects.create(
            user=creator,
            surface="creator",
            text="보존할 일반 알림",
        )
        return apps

    def test_qa_cleanup_and_contract_preserve_users_accounts_prices_and_channels(self):
        apps = self.fixture()
        baseline = preservation_report()
        deleted = prune_legacy_qa(apps, baseline)
        self.assertEqual(deleted["matching.MatchOffer"], 1)
        self.assertEqual(deleted["matching.RoomFile"], 1)
        self.assertEqual(apps.get_model("matching", "Notification").objects.count(), 1)
        self.assertEqual(preservation_report()["preserve"], baseline["preserve"])
        self.migrate("0040_advertiser_contract")
        self.assertEqual(preservation_report()["preserve"], baseline["preserve"])
        self.assertNotIn("matching_campaign", connection.introspection.table_names())

    def test_non_qa_campaign_keeps_every_record(self):
        apps = self.fixture(title="실제 협업")
        baseline = preservation_report()
        with self.assertRaisesMessage(CommandError, "QA 외 기록"):
            prune_legacy_qa(apps, baseline)
        self.assertEqual(apps.get_model("matching", "MatchOffer").objects.count(), 1)
        self.assertEqual(apps.get_model("matching", "RoomFile").objects.count(), 1)

    def test_preservation_failure_rolls_back_all_deletions(self):
        apps = self.fixture()
        baseline = preservation_report()
        baseline["preserve"]["channel"]["sha256"] = "mismatch"
        with self.assertRaisesMessage(CommandError, "보존 검사"):
            prune_legacy_qa(apps, baseline)
        self.assertEqual(apps.get_model("matching", "Campaign").objects.count(), 1)
        self.assertEqual(apps.get_model("matching", "Notification").objects.count(), 2)

    def test_0037_can_be_inspected_without_new_columns(self):
        apps = self.fixture(stage="0037_operationlog_reason_companydirectoryentry_and_more")
        self.assertEqual(legacy_qa_plan(apps), {"campaigns": 1, "offers": 1, "blockers": []})

    def test_unmigrated_inquiry_blocks_cleanup(self):
        apps = self.fixture()
        offer = apps.get_model("matching", "MatchOffer").objects.get()
        apps.get_model("matching", "InquiryThread").objects.create(
            business_id=offer.campaign.business_id,
            channel_id=offer.channel_id,
            started_by_id=offer.channel.user_id,
            expires_at=timezone.now(),
        )
        with self.assertRaisesMessage(CommandError, "미이관 문의"):
            prune_legacy_qa(apps, preservation_report())

    def test_incomplete_approved_profile_is_preserved_and_kept_hidden(self):
        apps = self.fixture()
        Business = apps.get_model("matching", "BusinessAccount")
        business = Business.objects.get()
        Business.objects.filter(pk=business.pk).update(website="")
        baseline = preservation_report()
        self.assertEqual(stage_incomplete_advertisers(apps), 1)
        self.assertEqual(stage_incomplete_advertisers(apps), 0)
        prune_legacy_qa(apps, baseline)
        final = self.migrate("0040_advertiser_contract")
        entry = final.get_model("matching", "CompanyDirectoryEntry").objects.get()
        self.assertEqual((entry.name, entry.website, entry.status), (business.name, "", "HIDDEN"))
        self.assertEqual(entry.linked_business_id, business.pk)
        self.assertEqual(preservation_report()["preserve"], baseline["preserve"])
