"""Preserve actual pre-session rows and allow old-schema ORM writes during rollout."""

from django.utils import timezone

from . import tests_migrations


class ChatSessionMigrationTests(tests_migrations.IsolatedMigrationTests):
    def test_existing_history_read_positions_and_old_writes_survive(self):
        old = self.migrate("0064_discovery_summary_merge")
        User = old.get_model("auth", "User")
        creator = User.objects.create(username="migration-session-creator")
        business_user = User.objects.create(username="migration-session-business")
        business = old.get_model("matching", "BusinessAccount").objects.create(
            user_id=business_user.pk, name="Migration brand"
        )
        advertiser = old.get_model("matching", "CompanyDirectoryEntry").objects.create(
            name="Migration brand", linked_business_id=business.pk
        )
        channel = old.get_model("creators", "Channel").objects.create(
            user_id=creator.pk, youtube_id="migration-session-channel", next_sync_at=timezone.now()
        )
        Offer = old.get_model("matching", "MatchOffer")
        first = Offer.objects.create(
            advertiser_id=advertiser.pk,
            channel_id=channel.pk,
            status="DECLINED",
            share_consented_at=timezone.now(),
            closed_at=timezone.now(),
        )
        second = Offer.objects.create(
            advertiser_id=advertiser.pk,
            channel_id=channel.pk,
            status="CONFIRMED",
            share_consented_at=timezone.now(),
        )
        Message = old.get_model("matching", "Message")
        rows = [
            Message.objects.create(
                offer_id=parent.pk,
                author_id=creator.pk,
                side="creator",
                text=f"kept {index}",
                payload={"preserved": index},
                client_key="same-legacy-key",
            )
            for index, parent in enumerate((first, second))
        ]
        before = list(
            Message.objects.order_by("id").values(
                "id", "text", "payload", "created_at", "client_key"
            )
        )
        Read = old.get_model("matching", "RoomReadCursor")
        Read.objects.create(offer_id=first.pk, user_id=business_user.pk, last_read_id=rows[0].pk)
        Archive = old.get_model("matching", "ChatArchive")
        for parent in (first, second):
            Archive.objects.create(offer_id=parent.pk, user_id=business_user.pk, surface="business")
        latest = self.migrate("0066_link_existing_chat_sessions")
        Session = latest.get_model("matching", "ChatSession")
        Member = latest.get_model("matching", "ChatSessionMember")
        session = Session.objects.get()
        self.assertEqual(
            set(
                latest.get_model("matching", "MatchOffer").objects.values_list(
                    "chat_session_id", flat=True
                )
            ),
            {session.pk},
        )
        NewMessage = latest.get_model("matching", "Message")
        self.assertEqual(
            list(
                NewMessage.objects.order_by("id").values(
                    "id", "text", "payload", "created_at", "client_key"
                )
            ),
            before,
        )
        self.assertEqual(set(NewMessage.objects.values_list("session_id", flat=True)), {session.pk})
        self.assertTrue(
            Member.objects.get(session_id=session.pk, user_id=business_user.pk).archived
        )
        self.assertFalse(Member.objects.get(session_id=session.pk, user_id=creator.pk).archived)
        self.assertEqual(
            Read.objects.get(offer_id=first.pk, user_id=business_user.pk).last_read_id, rows[0].pk
        )
        # Use the prior schema's model itself, without any session column in the INSERT.
        late = Message.objects.create(
            offer_id=second.pk, author_id=business_user.pk, side="business", text="old-slot write"
        )
        from .chat_sessions import adopt_legacy_writes
        from .models import ChatSession

        adopt_legacy_writes(ChatSession.objects.get(pk=session.pk))
        self.assertEqual(NewMessage.objects.get(pk=late.pk).session_id, session.pk)
        self.assertEqual(Message.objects.get(pk=late.pk).text, "old-slot write")
