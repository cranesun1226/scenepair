"""One durable room per pair, with workflow history and member-private state preserved."""

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import close_old_connections, connection, connections
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from compliance.test_factories import member
from creators.models import Channel, CreatorProfile

from . import tests_discovery, tests_perf
from .chat_sessions import attach
from .models import (
    ChatSession,
    ChatSessionMember,
    InquiryThread,
    MatchOffer,
    Message,
    Notification,
    RoomReadCursor,
)


@override_settings(MATCHING_EMAIL_ENABLED=False)
class ChatSessionTests(TestCase):
    add_offer = tests_perf.ListQueryBudgetTests.add_offer

    def setUp(self):
        tests_perf.ListQueryBudgetTests.setUp(self)
        self.first = self.offers[0]
        self.first.closed_at = timezone.now()
        self.first.save(update_fields=["closed_at"])
        self.second = MatchOffer.objects.create(
            advertiser=self.entry,
            channel=self.first.channel,
            source="BUSINESS_SOURCED",
            status="CONFIRMED",
            share_consented_at=timezone.now(),
            product_name="두 번째 협업",
        )
        self.session = attach(self.first)
        self.assertEqual(attach(self.second), self.session)
        self.prefix = f"/api/matching/chat-sessions/{self.session.pk}/room/"

    def post(self, suffix, data, client=None, prefix=None):
        return (client or self.creator_client).post(
            (prefix or self.prefix) + suffix, json.dumps(data), content_type="application/json"
        )

    def test_single_room_across_offers_and_inquiry_and_same_display_name_is_not_identity(self):
        inquiry = InquiryThread.objects.create(
            advertiser=self.entry, channel=self.first.channel, started_by=self.cuser, status="OPEN"
        )
        self.assertEqual(attach(inquiry), self.session)
        for parent, text in [
            (self.first, "첫 협업의 대화"),
            (self.second, "두 번째 협업의 대화"),
            (inquiry, "문의에서 시작한 대화"),
        ]:
            field = "inquiry" if isinstance(parent, InquiryThread) else "offer"
            Message.objects.create(
                session=self.session,
                **{field: parent},
                author=self.buser,
                side="business",
                text=text,
            )
        for client, prefix in (
            (self.creator_client, "matching"),
            (self.business_client, "business"),
        ):
            for view in ("sidebar", "overview"):
                response = client.get(f"/api/{prefix}/workspace/?sessions=1&view={view}&queue=1")
                self.assertEqual(response.status_code, 200, response.content)
                self.assertEqual(response.json()["counts"]["queue"], 1)
                self.assertEqual(len(response.json()["groups"]["queue"]["items"]), 1)
        response = self.creator_client.get(self.prefix)
        self.assertEqual(response.status_code, 200, response.content)
        room = response.json()["room"]
        self.assertEqual(
            [row["text"] for row in room["messages"]][-3:],
            ["첫 협업의 대화", "두 번째 협업의 대화", "문의에서 시작한 대화"],
        )
        self.assertEqual(len(room["contexts"]), 3)
        self.assertEqual(ChatSession.objects.count(), 1)
        for parent, kind in ((self.first, "offer"), (inquiry, "inquiry")):
            response = self.creator_client.get(
                "/api/matching/chat-sessions/resolve/", {"thread": f"{kind}:{parent.pk}"}
            )
            self.assertEqual(response.status_code, 200, response.content)
            self.assertEqual(
                response.json(),
                {"session_id": str(self.session.pk), "context_thread": f"{kind}:{parent.pk}"},
            )

    def test_peer_identity_stays_the_same_when_another_channel_has_new_activity(self):
        path = f"/api/business/chat-sessions/{self.session.pk}/room/"
        before = self.business_client.get(path).json()["room"]["identity"]
        other_channel = Channel.objects.create(
            user=self.cuser,
            youtube_id="session-another-channel",
            metadata={"title": "다른 협업 채널", "thumbnail": "https://example.test/other.png"},
            next_sync_at=timezone.now(),
        )
        offer = MatchOffer.objects.create(
            advertiser=self.entry, channel=other_channel, source="BUSINESS_SOURCED", status="SENT"
        )
        self.assertEqual(attach(offer), self.session)
        Message.objects.create(
            offer=offer,
            session=self.session,
            author=self.cuser,
            side="creator",
            text="다른 채널 협업의 최신 대화",
        )
        after = self.business_client.get(path).json()["room"]["identity"]
        self.assertEqual(after["title"], before["title"])
        self.assertEqual(after["image"], before["image"])
        self.assertEqual(after["id"], before["id"])

    def test_legacy_message_also_restores_the_same_session_for_recipient(self):
        ChatSessionMember.objects.filter(session=self.session, user=self.cuser).update(
            archived=True
        )
        response = self.business_client.post(
            f"/api/business/offers/{self.second.pk}/room/messages/",
            json.dumps({"text": "기존 클라이언트의 수신", "client_key": "legacy-revive"}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertFalse(
            ChatSessionMember.objects.get(session=self.session, user=self.cuser).archived
        )

    def test_unshared_draft_is_not_imported_into_the_shared_room(self):
        MatchOffer.objects.filter(pk=self.second.pk).update(closed_at=timezone.now())
        draft = MatchOffer.objects.create(
            advertiser=self.entry, channel=self.first.channel, status="DRAFT"
        )
        self.assertIsNone(attach(draft))
        Message.objects.create(offer=draft, side="operator", text="공유 전 내부 초안")
        response = self.business_client.get(f"/api/business/chat-sessions/{self.session.pk}/room/")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertNotIn("공유 전 내부 초안", str(response.json()))
        self.assertNotIn(f"offer:{draft.pk}", str(response.json()))

    def test_same_display_name_is_separate_and_pagination_is_over_sessions(self):
        from .test_factories import advertiser_for

        path = "/api/matching/workspace/?sessions=1&view=sidebar&queue=1"
        with CaptureQueriesContext(connection) as before:
            self.assertEqual(self.creator_client.get(path).status_code, 200)
        second_user = get_user_model().objects.create_user(username="other-session-business")
        second_business = tests_discovery.make_business(second_user, self.business.name)
        second_business.website = "https://other-session.example.test"
        second_business.save(update_fields=["website"])
        second_entry = advertiser_for(second_business)
        parent = MatchOffer.objects.create(
            advertiser=second_entry,
            channel=self.first.channel,
            source="BUSINESS_SOURCED",
            status="CONFIRMED",
            share_consented_at=timezone.now(),
        )
        other = attach(parent)
        self.assertNotEqual(self.session.pk, other.pk)
        with CaptureQueriesContext(connection) as after:
            response = self.creator_client.get(path + "&limit=1")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertLessEqual(len(after), len(before) + 1)
        page = response.json()["groups"]["queue"]
        self.assertEqual(page["count"], 2)
        first_id = page["items"][0]["id"]
        self.assertTrue(page["next_cursor"])
        response = self.creator_client.get(
            path,
            {
                "sessions": "1",
                "view": "sidebar",
                "queue": "1",
                "limit": "1",
                "group": "queue",
                "cursor": page["next_cursor"],
            },
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertNotEqual(response.json()["groups"]["queue"]["items"][0]["id"], first_id)

    def test_closed_collaboration_does_not_close_session_or_change_message_identity(self):
        MatchOffer.objects.filter(chat_session=self.session).update(
            status="CLOSED", closed_at=timezone.now()
        )
        response = self.post(
            "messages/", {"text": "다음 협업도 여기서 이어갑니다", "client_key": "persistent-room"}
        )
        self.assertEqual(response.status_code, 200, response.content)
        message_id = response.json()["message"]["id"]
        self.assertEqual(
            self.creator_client.get(self.prefix).json()["room"]["messages"][-1]["id"], message_id
        )
        new = MatchOffer.objects.create(
            advertiser=self.entry,
            channel=self.first.channel,
            source="BUSINESS_SOURCED",
            status="SENT",
        )
        self.assertEqual(attach(new).pk, self.session.pk)
        self.assertEqual(ChatSession.objects.count(), 1)

    def test_new_message_notification_links_to_the_persistent_room_for_both_sides(self):
        from .services import notification_url

        for client, user, surface, prefix in (
            (self.creator_client, self.buser, "business", self.prefix),
            (
                self.business_client,
                self.cuser,
                "creator",
                self.prefix.replace("/matching/", "/business/"),
            ),
        ):
            response = self.post(
                "messages/",
                {"text": "새 대화 알림", "client_key": f"notification-{surface}"},
                client,
                prefix,
            )
            self.assertEqual(response.status_code, 200, response.content)
            notice = Notification.objects.filter(user=user, surface=surface).latest("pk")
            self.assertEqual(notice.target, f"session:{self.session.pk}")
            self.assertIn(
                f"?tab=workspace&thread=session:{self.session.pk}", notification_url(notice)
            )

    def test_member_read_and_archive_are_shared_across_workflows_and_private_to_member(self):
        old = Message.objects.create(
            offer=self.first,
            session=self.session,
            author=self.buser,
            side="business",
            text="이미 확인한 기존 대화",
        )
        RoomReadCursor.objects.create(offer=self.first, user=self.cuser, last_read_id=old.pk)
        new = Message.objects.create(
            offer=self.second,
            session=self.session,
            author=self.buser,
            side="business",
            text="읽지 않은 다른 협업 대화",
        )
        self.assertEqual(
            self.creator_client.get(
                "/api/matching/workspace/?sessions=1&view=sidebar&counts_only=1"
            ).json()["unread"],
            1,
        )
        self.assertEqual(self.post("read/", {"last_read_id": new.pk}).status_code, 200)
        self.assertEqual(
            self.creator_client.get(
                "/api/matching/workspace/?sessions=1&view=sidebar&counts_only=1"
            ).json()["unread"],
            0,
        )
        response = self.creator_client.post(
            "/api/matching/chat-archive/",
            json.dumps({"thread": f"session:{self.session.pk}", "archived": True}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(
            ChatSessionMember.objects.get(session=self.session, user=self.cuser).archived
        )
        self.assertFalse(
            ChatSessionMember.objects.get(session=self.session, user=self.buser).archived
        )
        result = self.post(
            "messages/",
            {"text": "같은 방의 새 메시지", "client_key": "revive"},
            self.business_client,
            self.prefix.replace("/matching/", "/business/"),
        )
        self.assertEqual(result.status_code, 200, result.content)
        self.assertFalse(
            ChatSessionMember.objects.get(session=self.session, user=self.cuser).archived
        )

    def test_retry_with_attachment_and_cross_workflow_quote_is_exactly_once(self):
        legacy = Message.objects.create(
            offer=self.second,
            session=self.session,
            author=self.buser,
            side="business",
            text="이전 협업 인용",
        )
        response = self.creator_client.post(
            self.prefix + "files/",
            {
                "file": SimpleUploadedFile(
                    "notes.txt", b"synthetic session attachment", content_type="text/plain"
                )
            },
        )
        self.assertEqual(response.status_code, 200, response.content)
        file_id = response.json()["file"]["id"]
        # An upload is private until its message is committed, even within the same pair.
        self.assertEqual(
            self.creator_client.get(self.prefix + f"files/{file_id}/").status_code, 200
        )
        self.assertEqual(
            self.business_client.get(
                self.prefix.replace("/matching/", "/business/") + f"files/{file_id}/"
            ).status_code,
            404,
        )
        payload = {
            "text": "확인했습니다",
            "client_key": "retry-with-file",
            "file_ids": [file_id],
            "reply_to": legacy.pk,
        }
        first = self.post("messages/", payload)
        self.assertEqual(first.status_code, 200, first.content)
        second = self.post("messages/", payload)
        self.assertEqual(second.status_code, 200, second.content)
        self.assertEqual(first.json()["message"]["id"], second.json()["message"]["id"])
        self.assertEqual(first.json()["message"]["reply_to"]["id"], legacy.pk)
        self.assertEqual(
            Message.objects.filter(session=self.session, client_key="retry-with-file").count(), 1
        )
        self.assertEqual(
            self.business_client.get(
                self.prefix.replace("/matching/", "/business/") + f"files/{file_id}/"
            ).status_code,
            200,
        )

    def test_third_user_cannot_read_send_search_archive_or_download(self):
        user = get_user_model().objects.create_user(username="session-outsider")
        member(user)
        CreatorProfile.objects.create(user=user, consented_at=timezone.now())
        tests_discovery.make_channel(user, "synthetic-session-outsider", "다른 회원 채널")
        client = Client(HTTP_HOST="localhost:3100")
        client.force_login(user)
        self.assertEqual(client.get(self.prefix).status_code, 404)
        self.assertEqual(
            self.post(
                "messages/", {"text": "접근 시도", "client_key": "outsider"}, client
            ).status_code,
            404,
        )
        for path, data in (
            (
                "chat-records/",
                {"thread": f"session:{self.session.pk}", "operation": "search", "query": "대화"},
            ),
            ("chat-archive/", {"thread": f"session:{self.session.pk}", "archived": True}),
        ):
            self.assertEqual(
                client.post(
                    "/api/matching/" + path, json.dumps(data), content_type="application/json"
                ).status_code,
                404,
            )
        self.assertFalse(Message.objects.filter(client_key="outsider").exists())


@override_settings(MATCHING_EMAIL_ENABLED=False)
class ConcurrentChatSessionTests(TransactionTestCase):
    add_offer = tests_perf.ListQueryBudgetTests.add_offer

    def setUp(self):
        tests_perf.ListQueryBudgetTests.setUp(self)

    def test_two_workflows_created_concurrently_share_one_pair_and_both_members(self):
        first = self.offers[0]
        MatchOffer.objects.filter(pk=first.pk).update(closed_at=timezone.now())
        second = MatchOffer.objects.create(
            advertiser=self.entry,
            channel=first.channel,
            source="BUSINESS_SOURCED",
            status="CONFIRMED",
            share_consented_at=timezone.now(),
        )
        barrier = Barrier(2)

        def create(key):
            close_old_connections()
            try:
                parent = MatchOffer.objects.select_related(
                    "channel", "advertiser__linked_business"
                ).get(pk=key)
                barrier.wait(timeout=10)
                return attach(parent).pk
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            ids = list(pool.map(create, [first.pk, second.pk]))
        self.assertEqual(ids[0], ids[1])
        self.assertEqual(ChatSession.objects.count(), 1)
        self.assertEqual(ChatSessionMember.objects.filter(session_id=ids[0]).count(), 2)
