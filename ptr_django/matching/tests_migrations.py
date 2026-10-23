"""main 스키마의 실제 데이터를 보존하고 구·신 슬롯의 PostgreSQL 쓰기를 검증한다."""

import json
import uuid
from datetime import timedelta
from io import StringIO
from unittest import skipUnless

from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase, tag
from django.utils import timezone


@tag("migration")
class IsolatedMigrationTests(TransactionTestCase):
    """최신 테스트 스키마를 역마이그레이션하지 않고 빈 전용 스키마에서 검증한다."""

    def setUp(self):
        self.schema = "advertiser_migration_" + uuid.uuid4().hex
        with connection.cursor() as cursor:
            cursor.execute(f'CREATE SCHEMA "{self.schema}"')
            cursor.execute(f'SET search_path TO "{self.schema}"')

    def tearDown(self):
        with connection.cursor() as cursor:
            cursor.execute("SET search_path TO public")
            cursor.execute(f'DROP SCHEMA "{self.schema}" CASCADE')
        super().tearDown()

    def migrate(self, name):
        executor = MigrationExecutor(connection)
        target = [("matching", name), ("accounts", "0006_alter_kakaoattempt_options_and_more")]
        executor.migrate(target)
        return executor.loader.project_state(target).apps


@skipUnless(connection.vendor == "postgresql", "운영 PostgreSQL 권한 검증")
class AdvertiserSchemaPermissionTests(IsolatedMigrationTests):
    def test_each_stage_creates_admin_permissions_and_keeps_operator_membership(self):
        from django.contrib.auth import get_user_model
        from django.contrib.auth.models import Group, Permission
        from django.contrib.contenttypes.models import ContentType

        from accounts.operator_roles import OPERATIONS_MANAGER, OPERATIONS_VIEWER

        ContentType.objects.clear_cache()
        user = None
        try:
            for stage in ("expansion", "transition", "contract", "contract"):
                output = StringIO()
                call_command("advertiser_schema", migrate_stage=stage, stdout=output)
                self.assertEqual(json.loads(output.getvalue())["stage"], stage)
                from django.db.migrations.recorder import MigrationRecorder

                applied = MigrationRecorder(connection).applied_migrations()
                if stage == "expansion":
                    self.assertNotIn(("matching", "0046_required_advertiser_logos"), applied)
                    self.assertNotIn(("matching", "0048_directory_deletion_archive"), applied)
                    self.assertNotIn(
                        ("advertiser_research", "0005_deleted_company_archive"), applied
                    )
                else:
                    self.assertIn(("matching", "0048_directory_deletion_archive"), applied)
                    self.assertIn(("advertiser_research", "0005_deleted_company_archive"), applied)
                    self.assertIn(("matching", "0051_youtube_advertiser_identity"), applied)
                    self.assertIn(("matching", "0052_canonical_evidence_video"), applied)
                    self.assertIn(("matching", "0054_reviewed_youtube_signup_handoff"), applied)
                    self.assertIn(("matching", "0056_message_reply_to"), applied)
                    self.assertIn(("matching", "0057_chatarchive"), applied)
                    self.assertIn(("matching", "0066_link_existing_chat_sessions"), applied)
                    self.assertIn(("matching", "0068_discovery_transaction_revision"), applied)
                    from .home_cache import catalog_revision

                    # The runtime cache protocol must be usable after the real
                    # staged deploy, including before legacy contract approval.
                    self.assertTrue(catalog_revision()[0])
                    from matching.models import ChatArchive, ChatSession, ChatSessionMember, Message

                    self.assertEqual(list(Message.objects.select_related("reply_to")), [])
                    self.assertFalse(ChatArchive.objects.exists())
                    self.assertFalse(ChatSession.objects.exists())
                    self.assertFalse(ChatSessionMember.objects.exists())
                    self.assertIn(
                        ("advertiser_research", "0010_youtube_advertiser_sources"), applied
                    )
                    if stage == "transition":
                        self.assertNotIn(("matching", "0040_advertiser_contract"), applied)
                        self.assertNotIn(("matching", "0053_youtube_identity_merge"), applied)
                        self.assertNotIn(("matching", "0055_source_handoff_merge"), applied)
                        self.assertNotIn(("matching", "0058_chat_stage_merge"), applied)
                        self.assertNotIn(("matching", "0067_chat_session_merge"), applied)
                    else:
                        self.assertIn(("matching", "0067_chat_session_merge"), applied)
                        self.assertIn(("matching", "0053_youtube_identity_merge"), applied)
                        self.assertIn(("matching", "0055_source_handoff_merge"), applied)
                        self.assertIn(("matching", "0058_chat_stage_merge"), applied)
                contact = Permission.objects.get(
                    content_type__app_label="matching", codename="view_outreachrecord"
                )
                manager = Group.objects.get(name=OPERATIONS_MANAGER)
                viewer = Group.objects.get(name=OPERATIONS_VIEWER)
                self.assertTrue(manager.permissions.filter(pk=contact.pk).exists())
                self.assertTrue(viewer.permissions.filter(pk=contact.pk).exists())
                self.assertTrue(manager.permissions.filter(codename="add_outreachrecord").exists())
                self.assertFalse(viewer.permissions.exclude(codename__startswith="view_").exists())
                self.assertFalse(
                    manager.permissions.filter(codename__startswith="delete_").exists()
                )
                self.assertFalse(
                    manager.permissions.filter(content_type__model="campaign").exists()
                )
                if stage != "expansion":
                    self.assertTrue(
                        manager.permissions.filter(codename="change_companylogocandidate").exists()
                    )
                    self.assertTrue(
                        viewer.permissions.filter(codename="view_companylogocandidate").exists()
                    )
                    self.assertTrue(
                        viewer.permissions.filter(codename="view_companylogoreview").exists()
                    )
                    self.assertFalse(
                        manager.permissions.filter(codename="change_companylogoreview").exists()
                    )
                if user is None:
                    user = get_user_model().objects.create(username="stage-operator")
                    user.groups.add(manager)
                self.assertEqual(list(user.groups.values_list("pk", flat=True)), [manager.pk])
        finally:
            ContentType.objects.clear_cache()


@skipUnless(connection.vendor == "postgresql", "운영 PostgreSQL 호환성 검증")
class RollingMigrationTests(IsolatedMigrationTests):
    def test_previous_message_model_can_delete_original_without_deleting_peer_reply(self):
        old = self.migrate("0054_reviewed_youtube_signup_handoff")
        User = old.get_model("auth", "User")
        author = User.objects.create(username="old-message-author")
        peer = User.objects.create(username="new-reply-author")
        channel = old.get_model("creators", "Channel").objects.create(
            user_id=author.pk, youtube_id="rollback-reply-channel", next_sync_at=timezone.now()
        )
        company = old.get_model("matching", "CompanyDirectoryEntry").objects.create(
            name="Rollback reply company"
        )
        inquiry = old.get_model("matching", "InquiryThread").objects.create(
            channel_id=channel.pk, advertiser_id=company.pk, status="CLOSED"
        )
        OldMessage = old.get_model("matching", "Message")
        original = OldMessage.objects.create(
            inquiry_id=inquiry.pk, author_id=author.pk, side="creator", kind="TEXT", text="original"
        )
        new = self.migrate("0057_chatarchive")
        NewMessage = new.get_model("matching", "Message")
        reply = NewMessage.objects.create(
            inquiry_id=inquiry.pk,
            author_id=peer.pk,
            side="business",
            kind="TEXT",
            text="peer reply",
            reply_to_id=original.pk,
        )
        # The previous withdrawal ORM has no knowledge of the new self-FK.
        OldMessage.objects.filter(author_id=author.pk, kind="TEXT").delete()
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        reply.refresh_from_db()
        self.assertIsNone(reply.reply_to_id)
        self.assertEqual(reply.text, "peer reply")
        self.assertFalse(NewMessage.objects.filter(pk=original.pk).exists())

    def test_existing_collaboration_prices_mark_creator_as_previously_onboarded(self):
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes()
        before_onboarding = [
            ("matching", "0021_protect_pitch_privacy"),
            ("creators", "0007_backfill_avg_views"),
        ]
        configured_at = timezone.now() - timedelta(days=30)
        try:
            executor.migrate(
                before_onboarding + [("accounts", "0006_alter_kakaoattempt_options_and_more")]
            )
            old = executor.loader.project_state(before_onboarding).apps
            User = old.get_model("auth", "User")
            Channel = old.get_model("creators", "Channel")
            Profile = old.get_model("matching", "CollaborationProfile")
            Price = old.get_model("matching", "CollaborationPrice")

            user = User.objects.create(username="legacy-paused-matching")
            channel = Channel.objects.create(
                user_id=user.pk,
                youtube_id="legacy-paused-matching",
                next_sync_at=timezone.now(),
            )
            paused_profile = Profile.objects.create(
                channel_id=channel.pk,
                consented_at=None,
            )
            Price.objects.create(
                profile_id=paused_profile.pk,
                ppl_type="SHORTS",
                amount=250000,
            )
            Price.objects.filter(profile_id=paused_profile.pk).update(updated_at=configured_at)
            untouched = Profile.objects.create(
                channel_id=Channel.objects.create(
                    user_id=User.objects.create(username="new-matching-user").pk,
                    youtube_id="new-matching-user",
                    next_sync_at=timezone.now(),
                ).pk
            )

            executor = MigrationExecutor(connection)
            executor = MigrationExecutor(connection)
            executor.migrate(latest)
            new = executor.loader.project_state(latest).apps
            NewProfile = new.get_model("matching", "CollaborationProfile")

            self.assertEqual(
                NewProfile.objects.get(pk=paused_profile.pk).onboarded_at,
                configured_at,
            )
            self.assertIsNone(NewProfile.objects.get(pk=untouched.pk).onboarded_at)
        finally:
            pass

    def test_main_data_and_old_slot_remain_usable_after_upgrade(self):
        executor = MigrationExecutor(connection)
        latest = [("matching", "0038_advertiser_expansion")]
        before = [
            ("matching", "0013_alter_contactpreference_options_and_more"),
            ("creators", "0005_alter_channel_options_alter_creatorprofile_options_and_more"),
        ]
        try:
            executor.migrate(before + [("accounts", "0006_alter_kakaoattempt_options_and_more")])
            old = executor.loader.project_state(before).apps
            user = old.get_model("auth", "User").objects.create(username="rolling-old")
            channel = old.get_model("creators", "Channel").objects.create(
                user_id=user.pk, youtube_id="rolling-test", next_sync_at=timezone.now()
            )
            old.get_model("creators", "Video").objects.create(
                channel_id=channel.pk,
                youtube_id="rolling-video",
                metadata={"view_count": "123"},
                fetched_at=timezone.now(),
            )
            business = old.get_model("matching", "BusinessAccount").objects.create(
                user_id=user.pk, name="광고주"
            )
            campaign = old.get_model("matching", "Campaign").objects.create(
                business_id=business.pk,
                brand="브랜드",
                category="생활·리빙",
                format="Shorts",
                budget_min=100000,
                budget_max=200000,
            )
            profile = old.get_model("matching", "CollaborationProfile").objects.create(
                channel_id=channel.pk,
                categories="생활·리빙",
                formats="Shorts",
                notes="보존할 조건",
            )
            OldOffer = old.get_model("matching", "MatchOffer")
            offer = OldOffer.objects.create(
                campaign_id=campaign.pk,
                channel_id=channel.pk,
                proposed_fee=150000,
                creator_fee=170000,
                expires_at=timezone.now() + timedelta(days=14),
            )
            executor = MigrationExecutor(connection)
            executor = MigrationExecutor(connection)
            executor.migrate(latest)
            new = executor.loader.project_state(latest).apps
            self.assertEqual(
                new.get_model("creators", "Channel").objects.get(pk=channel.pk).avg_views, 123
            )
            NewOffer = new.get_model("matching", "MatchOffer")
            migrated = NewOffer.objects.get(pk=offer.pk)
            self.assertEqual(
                (migrated.proposed_fee_min, migrated.proposed_fee_max, migrated.creator_fee),
                (150000, 150000, 170000),
            )
            campaign.refresh_from_db()
            profile.refresh_from_db()
            self.assertEqual(
                (campaign.category, campaign.format, profile.notes),
                ("생활·리빙", "Shorts", "보존할 조건"),
            )
            # 구 슬롯의 UPDATE와 INSERT가 새 필수 컬럼 때문에 실패하거나 보수를 유실하지 않는다.
            offer.proposed_fee = 180000
            offer.creator_fee = 190000
            offer.save()
            migrated.refresh_from_db()
            self.assertEqual(
                (migrated.proposed_fee_min, migrated.proposed_fee_max, migrated.creator_fee),
                (180000, 180000, 190000),
            )
            old_campaign = old.get_model("matching", "Campaign").objects.create(
                business_id=business.pk,
                budget_min=1,
                budget_max=2,
            )
            old_offer = OldOffer.objects.create(
                campaign_id=old_campaign.pk,
                channel_id=channel.pk,
                proposed_fee=250000,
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
                business_id=business.pk,
                origin="PITCH",
                mode="DIRECT",
                budget_min=1,
                budget_max=2,
            )
            # 기능을 모르는 구 슬롯으로 롤백해도 원 역제안의 내용은 공개·재전송하지 못한다.
            with self.assertRaises(IntegrityError), transaction.atomic():
                old.get_model("matching", "Campaign").objects.filter(pk=private_campaign.pk).update(
                    published_at=timezone.now()
                )
            with self.assertRaises(IntegrityError), transaction.atomic():
                OldOffer.objects.create(
                    campaign_id=private_campaign.pk,
                    channel_id=channel.pk,
                    source="BUSINESS_SOURCED",
                    expires_at=timezone.now(),
                )
            with self.assertRaisesRegex(RuntimeError, "기존 캠페인"):
                self.migrate("0039_advertiser_transition")
        finally:
            pass


@skipUnless(connection.vendor == "postgresql", "운영 PostgreSQL 호환성 검증")
class DirectoryRegistrationMigrationTests(IsolatedMigrationTests):
    def test_backfill_preserves_registration_and_only_restores_submitted_campaigns(self):
        executor = MigrationExecutor(connection)
        latest = [("matching", "0037_operationlog_reason_companydirectoryentry_and_more")]
        before = [("matching", "0035_remove_report_report_needs_context_and_more")]
        now = timezone.now()
        try:
            executor.migrate(before + [("accounts", "0006_alter_kakaoattempt_options_and_more")])
            old = executor.loader.project_state(before).apps
            User = old.get_model("auth", "User")
            Business = old.get_model("matching", "BusinessAccount")
            Campaign = old.get_model("matching", "Campaign")
            Log = old.get_model("matching", "OperationLog")
            Profile = old.get_model("matching", "CollaborationProfile")
            Channel = old.get_model("creators", "Channel")
            approved = Business.objects.create(
                user=User.objects.create(username="approval-policy"), status="NEEDS_INFO"
            )
            Log.objects.create(business=approved, action="광고주 검수: REVIEW_APPROVED")
            pending = Business.objects.create(
                user=User.objects.create(username="pending-policy"), status="WAITLIST"
            )
            channel = Channel.objects.create(
                user=User.objects.create(username="hidden-policy"),
                status="REAUTH_REQUIRED",
                next_sync_at=now,
            )
            profile = Profile.objects.create(
                channel=channel, onboarded_at=now, discovery_paused_at=now
            )
            campaign_ids = {}
            for origin, mode, status in [
                ("BUSINESS", "DIRECT", "RECEIVED"),
                ("BUSINESS", "DIRECT", "DRAFT"),
                ("BUSINESS", "DIRECT", "NEEDS_INFO"),
                ("BUSINESS", "DIRECT", "CLOSED"),
                ("BUSINESS", "OPERATOR", "RECEIVED"),
                ("PITCH", "DIRECT", "RECEIVED"),
            ]:
                campaign_ids[(origin, mode, status)] = Campaign.objects.create(
                    business=approved,
                    origin=origin,
                    mode=mode,
                    status=status,
                    budget_min=100000,
                    budget_max=200000,
                ).pk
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
            pass


@skipUnless(connection.vendor == "postgresql", "운영 PostgreSQL 스키마 검증")
class AdvertiserSchemaTests(IsolatedMigrationTests):
    def test_expansion_transition_contract_preserve_accounts_prices_and_new_work(self):
        old = self.migrate("0037_operationlog_reason_companydirectoryentry_and_more")
        now = timezone.now()
        User = old.get_model("auth", "User")
        account = old.get_model("matching", "BusinessAccount").objects.create(
            user=User.objects.create(username="approved"),
            name="보존 광고주",
            website="https://brand.example.test",
            status="REVIEW_APPROVED",
            directory_registered_at=now,
            consented_at=now,
        )
        old.get_model("matching", "BusinessAccount").objects.create(
            user=User.objects.create(username="unverified"), name="미인증", status="UNVERIFIED"
        )
        retired = old.get_model("matching", "BusinessAccount").objects.create(
            user=User.objects.create(username="retired", is_active=False),
            name="탈퇴",
            website="https://retired.example.test",
            status="REVIEW_APPROVED",
            directory_registered_at=now,
        )
        old.get_model("matching", "BusinessLogo").objects.create(
            business=account, content=b"logo-bytes"
        )
        creator = User.objects.create(username="channel-owner")
        old.get_model("creators", "CreatorProfile").objects.create(user=creator, consented_at=now)
        channel = old.get_model("creators", "Channel").objects.create(
            user=creator,
            youtube_id="preserve-channel",
            status="CONNECTED",
            metadata={"title": "보존 채널"},
            avg_views=10000,
            next_sync_at=now,
        )
        profile = old.get_model("matching", "CollaborationProfile").objects.create(
            channel=channel,
            consented_at=now,
            analytics_consent_version="audience-v1",
            analytics_consented_at=now,
        )
        amounts = {"BRANDED": 2000000, "PLANNED": 1000000, "SIMPLE": 500000, "SHORTS": 300000}
        for code, amount in amounts.items():
            old.get_model("matching", "CollaborationPrice").objects.create(
                profile=profile, ppl_type=code, amount=amount
            )
        snapshot = old.get_model("creators", "MetricSnapshot").objects.create(
            channel=channel,
            report="summary",
            period=90,
            payload={"status": "AVAILABLE", "rows": [{"views": 12345}]},
            collected_at=now,
        )
        self.migrate("0038_advertiser_expansion")
        with connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM matching_campaign")
            self.assertEqual(cursor.fetchone()[0], 0)
        canonical = self.migrate("0039_advertiser_transition")
        Entry = canonical.get_model("matching", "CompanyDirectoryEntry")
        entry = Entry.objects.get(linked_business_id=account.pk)
        self.assertEqual(entry.status, "PUBLISHED")
        self.assertEqual(Entry.objects.get(linked_business_id=retired.pk).status, "HIDDEN")
        self.assertEqual(Entry.objects.count(), 2)
        self.assertEqual(
            bytes(
                canonical.get_model("matching", "CompanyDirectoryLogo")
                .objects.get(entry=entry)
                .content
            ),
            b"logo-bytes",
        )
        with self.assertRaises(LookupError):
            canonical.get_model("matching", "Campaign")
        self.assertIn("matching_campaign", connection.introspection.table_names())
        Offer = canonical.get_model("matching", "MatchOffer")
        offer = Offer.objects.create(
            advertiser=entry,
            channel_id=channel.pk,
            status="APPLIED",
            source="CREATOR_PITCHED",
            creator_fee=700000,
            ppl_type="SIMPLE",
            delivery_consented_at=now,
            share_consented_at=now,
        )
        message = canonical.get_model("matching", "Message").objects.create(
            offer=offer, author_id=creator.pk, side="creator", text="보존할 대화"
        )
        reader = canonical.get_model("matching", "RoomReadCursor").objects.create(
            offer=offer, user_id=creator.pk, last_read_id=message.pk
        )
        final = self.migrate("0040_advertiser_contract")
        self.assertNotIn("matching_campaign", connection.introspection.table_names())
        self.assertEqual(
            final.get_model("matching", "MatchOffer").objects.get(pk=offer.pk).advertiser_id,
            entry.pk,
        )
        self.assertEqual(
            final.get_model("matching", "RoomReadCursor").objects.get(pk=reader.pk).last_read_id,
            message.pk,
        )
        self.assertEqual(
            dict(
                final.get_model("matching", "CollaborationPrice")
                .objects.filter(profile_id=profile.pk)
                .values_list("ppl_type", "amount")
            ),
            amounts,
        )
        saved = final.get_model("matching", "CollaborationProfile").objects.get(pk=profile.pk)
        self.assertEqual(
            (saved.consented_at, saved.analytics_consented_at, saved.analytics_consent_version),
            (now, now, "audience-v1"),
        )
        self.assertEqual(
            final.get_model("creators", "Channel").objects.get(pk=channel.pk).avg_views, 10000
        )
        self.assertEqual(
            final.get_model("creators", "MetricSnapshot").objects.get(pk=snapshot.pk).payload,
            snapshot.payload,
        )
        # 무관한 개별 보수 호환 트리거는 제거 이후에도 같은 동작을 유지한다.
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE matching_matchoffer SET proposed_fee = 900000 WHERE id = %s", [offer.pk]
            )
        offer = final.get_model("matching", "MatchOffer").objects.get(pk=offer.pk)
        self.assertEqual((offer.proposed_fee_min, offer.proposed_fee_max), (900000, 900000))


@skipUnless(connection.vendor == "postgresql", "운영 PostgreSQL 단계별 확장 검증")
class ProposalAlertMigrationTests(IsolatedMigrationTests):
    def test_source_expansion_backfills_and_keeps_previous_slot_writes_before_contract(self):
        from django.db.migrations.recorder import MigrationRecorder

        from matching.models import CompanyAdvertisingEvidence, CompanyDirectoryEntry

        old = self.migrate("0048_directory_deletion_archive")
        Entry = old.get_model("matching", "CompanyDirectoryEntry")
        Evidence = old.get_model("matching", "CompanyAdvertisingEvidence")
        existing = Entry.objects.create(name="이전 슬롯 기업", website="https://manual.example")
        proof = Evidence.objects.create(
            entry=existing,
            source="YOUTUBE",
            url="https://youtu.be/ABCDEFGHIJK?t=12",
            title="보존할 원문 제목",
        )
        call_command("advertiser_schema", migrate_stage="transition", stdout=StringIO())
        applied = MigrationRecorder(connection).applied_migrations()
        self.assertNotIn(("matching", "0040_advertiser_contract"), applied)
        self.assertIn("matching_campaign", connection.introspection.table_names())
        updated = CompanyDirectoryEntry.objects.get(pk=existing.pk)
        self.assertEqual((updated.origin, updated.observed_identity_key), ("MANUAL", None))
        updated_proof = CompanyAdvertisingEvidence.objects.get(pk=proof.pk)
        self.assertEqual(updated_proof.video_id, "ABCDEFGHIJK")
        self.assertEqual((updated_proof.url, updated_proof.title), (proof.url, proof.title))
        # A previous slot omits the new fields. DB defaults accept the same old write shape.
        another = Entry.objects.create(name="이전 슬롯 신규 기업", website="https://other.example")
        self.assertEqual(CompanyDirectoryEntry.objects.get(pk=another.pk).origin, "MANUAL")
        old_write = Evidence.objects.create(
            entry=another, source="YOUTUBE", url="https://youtu.be/LMNOPQRSTUV"
        )
        current = CompanyAdvertisingEvidence.objects.get(pk=old_write.pk)
        self.assertEqual((current.video_id, current.url), ("", old_write.url))
        from matching.ppl import video_index

        self.assertIn(
            "LMNOPQRSTUV", video_index(CompanyAdvertisingEvidence.objects.filter(pk=current.pk))
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            Entry.objects.create(name="이전 슬롯 무로고 우회", logo_required=False)
        source = CompanyDirectoryEntry.objects.create(
            name="원문 광고주",
            origin="YOUTUBE",
            observed_identity_key="f" * 64,
            website="",
            logo_required=False,
        )
        self.assertEqual(Entry.objects.get(pk=source.pk).name, "원문 광고주")
        Entry.objects.filter(pk=source.pk).update(description="이전 슬롯의 다른 필드 쓰기")
        self.assertEqual(CompanyDirectoryEntry.objects.get(pk=source.pk).origin, "YOUTUBE")
        with self.assertRaises(IntegrityError), transaction.atomic():
            CompanyDirectoryEntry.objects.filter(pk=source.pk).update(origin="MANUAL")
        call_command("advertiser_schema", migrate_stage="contract", stdout=StringIO())
        self.assertNotIn("matching_campaign", connection.introspection.table_names())
        self.assertIn(
            ("matching", "0055_source_handoff_merge"),
            MigrationRecorder(connection).applied_migrations(),
        )
        self.assertEqual(
            CompanyAdvertisingEvidence.objects.get(pk=proof.pk).video_id, "ABCDEFGHIJK"
        )

    def assert_alert_expansion(self):
        from django.db.migrations.recorder import MigrationRecorder

        from matching.models import CompanyLogoCandidate, CompanyLogoReview, OperatorAlert

        self.assertTrue(
            MigrationRecorder(connection)
            .migration_qs.filter(
                app="matching",
                name="0041_unlinked_pitch_alerts",
            )
            .exists()
        )
        with connection.cursor() as cursor:
            columns = {
                column.name
                for column in connection.introspection.get_table_description(
                    cursor,
                    "matching_operatoralert",
                )
            }
        self.assertIn("offer_id", columns)
        # The real worker ORM projection must work at this deployment stage.
        self.assertEqual(list(OperatorAlert.objects.select_related("business")), [])
        self.assertEqual(list(CompanyLogoCandidate.objects.select_related("entry")), [])
        self.assertEqual(list(CompanyLogoReview.objects.select_related("candidate")), [])
        self.assertTrue(
            MigrationRecorder(connection)
            .migration_qs.filter(app="matching", name="0043_company_logo_candidates")
            .exists()
        )

    def test_fresh_transition_expands_alerts_without_legacy_contract(self):
        from django.db.migrations.recorder import MigrationRecorder

        call_command("advertiser_schema", migrate_stage="transition", stdout=StringIO())
        self.assert_alert_expansion()
        self.assertIn("matching_campaign", connection.introspection.table_names())
        self.assertFalse(
            MigrationRecorder(connection)
            .migration_qs.filter(
                app="matching",
                name="0040_advertiser_contract",
            )
            .exists()
        )
        call_command("advertiser_schema", migrate_stage="contract", stdout=StringIO())
        self.assertNotIn("matching_campaign", connection.introspection.table_names())
        self.assert_alert_expansion()

    def test_existing_transition_adds_logo_candidates_without_contract_or_backfill(self):
        from django.db.migrations.recorder import MigrationRecorder

        from matching.models import BusinessAccount, CompanyDirectoryLogo, CompanyLogoCandidate

        apps = self.migrate("0041_unlinked_pitch_alerts")
        User = apps.get_model("auth", "User")
        Business = apps.get_model("matching", "BusinessAccount")
        Entry = apps.get_model("matching", "CompanyDirectoryEntry")
        Logo = apps.get_model("matching", "CompanyDirectoryLogo")
        user = User.objects.create(username="existing-transition-member")
        accepted_at = timezone.now()
        business = Business.objects.create(
            user=user, name="기존 승인 기업", consented_at=accepted_at
        )
        entry = Entry.objects.create(
            name="기존 기업", website="https://existing.example.test", status="PUBLISHED"
        )
        from .test_factories import synthetic_logo_content

        original_content = synthetic_logo_content()
        logo = Logo.objects.create(entry=entry, content=original_content)
        self.assertNotIn("matching_companylogocandidate", connection.introspection.table_names())
        for _ in range(2):
            call_command("advertiser_schema", migrate_stage="transition", stdout=StringIO())
        applied = MigrationRecorder(connection).applied_migrations()
        self.assertIn(("matching", "0043_company_logo_candidates"), applied)
        for name in (
            "0040_advertiser_contract",
            "0042_operator_alert_merge",
            "0044_logo_candidate_merge",
        ):
            self.assertNotIn(("matching", name), applied)
        self.assertIn("matching_campaign", connection.introspection.table_names())
        self.assertFalse(CompanyLogoCandidate.objects.exists())
        saved_logo = CompanyDirectoryLogo.objects.get(entry_id=entry.pk)
        self.assertEqual(
            (bytes(saved_logo.content), saved_logo.version), (original_content, logo.version)
        )
        self.assertEqual(BusinessAccount.objects.get(pk=business.pk).consented_at, accepted_at)

    def test_existing_contract_default_transition_preserves_signup_event(self):
        from django.db.migrations.recorder import MigrationRecorder

        from matching.models import OperatorAlert

        apps = self.migrate("0040_advertiser_contract")
        User = apps.get_model("auth", "User")
        Business = apps.get_model("matching", "BusinessAccount")
        Alert = apps.get_model("matching", "OperatorAlert")
        user = User.objects.create(username="synthetic-existing-member")
        business = Business.objects.create(user=user, name="synthetic business")
        old = Alert.objects.create(
            event_key="existing-signup",
            thread_key="existing-signup",
            kind="BUSINESS_WAITLIST",
            business=business,
            occurred_at=timezone.now(),
        )
        for _ in range(2):
            call_command("advertiser_schema", migrate_stage="transition", stdout=StringIO())
        self.assertTrue(
            MigrationRecorder(connection)
            .migration_qs.filter(
                app="matching",
                name="0042_operator_alert_merge",
            )
            .exists()
        )
        alert = OperatorAlert.objects.get(pk=old.pk)
        self.assertEqual(alert.business_id, business.pk)
        self.assertIsNone(alert.offer_id)
        self.assertEqual(alert.status, "PENDING")
        self.assertEqual(OperatorAlert.objects.count(), 1)
