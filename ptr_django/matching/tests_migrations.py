"""main 스키마의 실제 데이터를 보존하고 구·신 슬롯의 PostgreSQL 쓰기를 검증한다."""

from datetime import timedelta
from unittest import skipUnless

from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from django.utils import timezone


@skipUnless(connection.vendor == "postgresql", "운영 PostgreSQL 호환성 검증")
class RollingMigrationTests(TransactionTestCase):
    def test_existing_collaboration_prices_mark_creator_as_previously_onboarded(self):
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes()
        before_onboarding = [
            ('matching', '0021_protect_pitch_privacy'),
            ('creators', '0007_backfill_avg_views'),
        ]
        configured_at = timezone.now() - timedelta(days=30)
        try:
            executor.migrate(before_onboarding)
            old = executor.loader.project_state(before_onboarding).apps
            User = old.get_model('auth', 'User')
            Channel = old.get_model('creators', 'Channel')
            Profile = old.get_model('matching', 'CollaborationProfile')
            Price = old.get_model('matching', 'CollaborationPrice')

            user = User.objects.create(username='legacy-paused-matching')
            channel = Channel.objects.create(
                user_id=user.pk,
                youtube_id='legacy-paused-matching',
                next_sync_at=timezone.now(),
            )
            paused_profile = Profile.objects.create(
                channel_id=channel.pk,
                consented_at=None,
            )
            Price.objects.create(
                profile_id=paused_profile.pk,
                ppl_type='SHORTS',
                amount=250000,
            )
            Price.objects.filter(profile_id=paused_profile.pk).update(
                updated_at=configured_at
            )
            untouched = Profile.objects.create(channel_id=Channel.objects.create(
                user_id=User.objects.create(username='new-matching-user').pk,
                youtube_id='new-matching-user',
                next_sync_at=timezone.now(),
            ).pk)

            executor = MigrationExecutor(connection)
            executor = MigrationExecutor(connection)
            executor.migrate(latest)
            new = executor.loader.project_state(latest).apps
            NewProfile = new.get_model('matching', 'CollaborationProfile')

            self.assertEqual(
                NewProfile.objects.get(pk=paused_profile.pk).onboarded_at,
                configured_at,
            )
            self.assertIsNone(NewProfile.objects.get(pk=untouched.pk).onboarded_at)
        finally:
            MigrationExecutor(connection).migrate(latest)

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
            business = old.get_model("matching", "BusinessAccount").objects.create(user_id=user.pk, name="광고주")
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


@skipUnless(connection.vendor == "postgresql", "운영 PostgreSQL 호환성 검증")
class DirectoryRegistrationMigrationTests(TransactionTestCase):
    def test_backfill_preserves_registration_and_only_restores_submitted_campaigns(self):
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes()
        before = [("matching", "0035_remove_report_report_needs_context_and_more")]
        now = timezone.now()
        try:
            executor.migrate(before)
            old = executor.loader.project_state(before).apps
            User = old.get_model("auth", "User")
            Business = old.get_model("matching", "BusinessAccount")
            Campaign = old.get_model("matching", "Campaign")
            Log = old.get_model("matching", "OperationLog")
            Profile = old.get_model("matching", "CollaborationProfile")
            Channel = old.get_model("creators", "Channel")
            approved = Business.objects.create(user=User.objects.create(username="approval-policy"), status="NEEDS_INFO")
            Log.objects.create(business=approved, action="광고주 검수: REVIEW_APPROVED")
            pending = Business.objects.create(user=User.objects.create(username="pending-policy"), status="WAITLIST")
            channel = Channel.objects.create(user=User.objects.create(username="hidden-policy"), status="REAUTH_REQUIRED", next_sync_at=now)
            profile = Profile.objects.create(channel=channel, onboarded_at=now, discovery_paused_at=now)
            campaign_ids = {}
            for origin, mode, status in [("BUSINESS", "DIRECT", "RECEIVED"), ("BUSINESS", "DIRECT", "DRAFT"), ("BUSINESS", "DIRECT", "NEEDS_INFO"), ("BUSINESS", "DIRECT", "CLOSED"), ("BUSINESS", "OPERATOR", "RECEIVED"), ("PITCH", "DIRECT", "RECEIVED")]:
                campaign_ids[(origin, mode, status)] = Campaign.objects.create(business=approved, origin=origin, mode=mode, status=status, budget_min=100000, budget_max=200000).pk
            executor = MigrationExecutor(connection)
            executor.migrate(latest)
            new = executor.loader.project_state(latest).apps
            Business = new.get_model("matching", "BusinessAccount")
            self.assertIsNotNone(Business.objects.get(pk=approved.pk).directory_registered_at)
            self.assertIsNone(Business.objects.get(pk=pending.pk).directory_registered_at)
            migrated = new.get_model("matching", "CollaborationProfile").objects.get(pk=profile.pk)
            self.assertEqual(migrated.onboarded_at, now)
            self.assertIsNone(migrated.discovery_paused_at)
            for key, pk in campaign_ids.items():
                published = new.get_model("matching", "Campaign").objects.get(pk=pk).published_at
                self.assertEqual(published is not None, key == ("BUSINESS", "DIRECT", "RECEIVED"))
        finally:
            MigrationExecutor(connection).migrate(latest)
