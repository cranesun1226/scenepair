"""main 스키마의 실제 데이터를 보존하고 구·신 슬롯의 PostgreSQL 쓰기를 검증한다."""

from datetime import timedelta
from unittest import skipUnless

from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from django.utils import timezone


@skipUnless(connection.vendor == "postgresql", "운영 PostgreSQL 호환성 검증")
class RollingMigrationTests(TransactionTestCase):
    def test_main_data_and_old_slot_remain_usable_after_upgrade(self):
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes()
        before = [("matching", "0013_alter_contactpreference_options_and_more"), ("creators", "0005_alter_channel_options_alter_creatorprofile_options_and_more")]
        try:
            executor.migrate(before)
            old = executor.loader.project_state(before).apps
            user = old.get_model("auth", "User").objects.create(username="rolling-old")
            channel = old.get_model("creators", "Channel").objects.create(user_id=user.pk, youtube_id="rolling-test", next_sync_at=timezone.now())
            old.get_model("creators", "Video").objects.create(channel_id=channel.pk, youtube_id="rolling-video", metadata={"view_count": "123"}, fetched_at=timezone.now())
            business = old.get_model("matching", "BusinessAccount").objects.create(user_id=user.pk, name="기업")
            campaign = old.get_model("matching", "Campaign").objects.create(
                business_id=business.pk, brand="브랜드", category="생활·리빙", format="Shorts",
                budget_min=100000, budget_max=200000,
            )
            profile = old.get_model("matching", "CollaborationProfile").objects.create(
                channel_id=channel.pk, categories="생활·리빙", formats="Shorts", notes="보존할 조건",
            )
            OldOffer = old.get_model("matching", "MatchOffer")
            offer = OldOffer.objects.create(
                campaign_id=campaign.pk, channel_id=channel.pk, proposed_fee=150000, creator_fee=170000,
                expires_at=timezone.now() + timedelta(days=14),
            )
            executor = MigrationExecutor(connection)
            executor.migrate(latest)
            new = executor.loader.project_state(latest).apps
            self.assertEqual(new.get_model("creators", "Channel").objects.get(pk=channel.pk).avg_views, 123)
            NewOffer = new.get_model("matching", "MatchOffer")
            migrated = NewOffer.objects.get(pk=offer.pk)
            self.assertEqual((migrated.proposed_fee_min, migrated.proposed_fee_max, migrated.creator_fee), (150000, 150000, 170000))
            campaign.refresh_from_db()
            profile.refresh_from_db()
            self.assertEqual((campaign.category, campaign.format, profile.notes), ("생활·리빙", "Shorts", "보존할 조건"))
            # 구 슬롯의 UPDATE와 INSERT가 새 필수 컬럼 때문에 실패하거나 보수를 유실하지 않는다.
            offer.proposed_fee = 180000
            offer.creator_fee = 190000
            offer.save()
            migrated.refresh_from_db()
            self.assertEqual((migrated.proposed_fee_min, migrated.proposed_fee_max, migrated.creator_fee), (180000, 180000, 190000))
            old_campaign = old.get_model("matching", "Campaign").objects.create(
                business_id=business.pk, budget_min=1, budget_max=2,
            )
            old_offer = OldOffer.objects.create(
                campaign_id=old_campaign.pk, channel_id=channel.pk, proposed_fee=250000,
                expires_at=timezone.now() + timedelta(days=1),
            )
            self.assertEqual(NewOffer.objects.get(pk=old_offer.pk).proposed_fee_min, 250000)
            # 롤백된 구 슬롯도 신 슬롯의 금액을 읽을 수 있다. 전체 범위는 DB에 남는다.
            migrated.proposed_fee_min, migrated.proposed_fee_max = 200000, 300000
            migrated.save()
            offer.refresh_from_db()
            self.assertEqual(offer.proposed_fee, 300000)
            migrated.proposed_fee_max = None
            migrated.save()
            offer.refresh_from_db()
            self.assertEqual(offer.proposed_fee, 200000)
            private_campaign = new.get_model("matching", "Campaign").objects.create(
                business_id=business.pk, origin="PITCH", mode="DIRECT", budget_min=1, budget_max=2,
            )
            # 기능을 모르는 구 슬롯으로 롤백해도 원 역제안의 내용은 공개·재전송하지 못한다.
            with self.assertRaises(IntegrityError), transaction.atomic():
                old.get_model("matching", "Campaign").objects.filter(pk=private_campaign.pk).update(published_at=timezone.now())
            with self.assertRaises(IntegrityError), transaction.atomic():
                OldOffer.objects.create(campaign_id=private_campaign.pk, channel_id=channel.pk,
                                        source="BUSINESS_SOURCED", expires_at=timezone.now())
        finally:
            MigrationExecutor(connection).migrate(latest)
