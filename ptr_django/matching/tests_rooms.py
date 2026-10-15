"""협업 대화방의 권한·읽음·진행 전이와 알림 경계를 검증한다."""

import asyncio
import base64
import json
from datetime import timedelta
from unittest.mock import AsyncMock, patch

from asgiref.sync import sync_to_async
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.test import (
    AsyncClient,
    Client,
    TestCase,
    TransactionTestCase,
    override_settings,
)
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from accounts.services import invalidate_sessions
from compliance.test_factories import member
from creators import google
from creators.models import Channel, CreatorProfile, OAuthGrant, Video

from . import rooms
from .models import (
    BusinessAccount,
    CollaborationPrice,
    CollaborationProfile,
    MatchOffer,
    Message,
    Notification,
    Publication,
    QuickPhrase,
    RoomReadCursor,
    SchedulePlan,
    Settlement,
    Submission,
)
from .services import refresh_publications
from .test_factories import advertiser_for
from .views import _room_updates, get_offer
from .workspace import offer_next_action

KEY = base64.urlsafe_b64encode(b"test" * 8).decode()


@override_settings(
    GOOGLE_CLIENT_ID="synthetic-client",
    GOOGLE_CLIENT_SECRET="synthetic-secret",
    YOUTUBE_TOKEN_ENCRYPTION_KEY=KEY,
    MATCHING_EMAIL_ENABLED=False,
)
class RoomTests(TestCase):
    def setUp(self):
        self.brand_user = get_user_model().objects.create_user(username="room-business-test")
        self.creator_user = get_user_model().objects.create_user(username="room-creator-test")
        member(self.creator_user)
        self.other = get_user_model().objects.create_user(username="room-other-test")
        member(self.other)
        self.business = BusinessAccount.objects.create(
            user=self.brand_user,
            name="검증광고주",
            website="https://brand.example.com",
            representative="검증 담당자",
            status="REVIEW_APPROVED",
        )
        CreatorProfile.objects.create(user=self.creator_user)
        CreatorProfile.objects.create(user=self.other)
        self.channel = Channel.objects.create(
            user=self.creator_user,
            youtube_id="synthetic-room-channel",
            metadata={"title": "검증 채널"},
            status="CONNECTED",
            next_sync_at=timezone.now() + timedelta(days=100),
        )
        # 무관한 사용자의 접근 범위 검증이 인증 게이트에 가려지지 않게 한다.
        Channel.objects.create(
            user=self.other,
            youtube_id="synthetic-room-stranger-channel",
            metadata={"title": "무관한 채널"},
            status="CONNECTED",
            next_sync_at=timezone.now() + timedelta(days=100),
        )
        profile = CollaborationProfile.objects.create(
            channel=self.channel,
            available=True,
            consented_at=timezone.now(),
        )
        CollaborationPrice.objects.create(profile=profile, ppl_type="PLANNED", amount=500000)
        # 상담방·운영 화면을 검증하므로 운영 중재 모드로 고정한다.
        self.advertiser = advertiser_for(self.business)
        self.offer = MatchOffer.objects.create(
            advertiser=self.advertiser,
            channel=self.channel,
            status="CONFIRMED",
            proposed_fee_min=1000000,
            proposed_fee_max=1000000,
            creator_fee=1000000,
            ppl_type="PLANNED",
            share_consented_at=timezone.now(),
            expires_at=timezone.now() + timedelta(days=3),
        )
        self.brand = Client(HTTP_HOST="localhost:3200")
        self.creator = Client(HTTP_HOST="localhost:3100")
        self.brand.force_login(self.brand_user)
        self.brand.cookies["porturun_business_session"] = self.brand.cookies[
            "porturun_influencer_session"
        ].value
        self.creator.force_login(self.creator_user)

    def post(self, client, path, data):
        return client.post(path, json.dumps(data), content_type="application/json")

    def room(self, client, business=True, **params):
        base = "/api/business" if business else "/api/matching"
        query = ("?" + "&".join(f"{k}={v}" for k, v in params.items())) if params else ""
        return client.get(f"{base}/offers/{self.offer.pk}/room/{query}")

    def message(self, client, text, business=True, **extra):
        base = "/api/business" if business else "/api/matching"
        return self.post(
            client, f"{base}/offers/{self.offer.pk}/room/messages/", {"text": text, **extra}
        )

    def progress(self, client, action, business=True, **extra):
        base = "/api/business" if business else "/api/matching"
        return self.post(
            client, f"{base}/offers/{self.offer.pk}/room/progress/", {"action": action, **extra}
        )

    def test_room_is_scoped_to_participants(self):
        self.assertEqual(self.room(self.brand).status_code, 200)
        self.assertEqual(self.room(self.creator, business=False).status_code, 200)
        outsider = Client(HTTP_HOST="localhost:3100")
        outsider.force_login(self.other)
        self.assertEqual(self.room(outsider, business=False).status_code, 404)
        self.assertEqual(self.message(outsider, "침입", business=False).status_code, 404)
        self.assertEqual(
            self.creator.get(f"/api/business/offers/{self.offer.pk}/room/").status_code, 404
        )

    def test_list_summaries_count_only_conversation_messages(self):
        def offer_started(client, side):
            rows = client.get(f"/api/{side}/offers/").json()["offers"]
            return next(
                row["room"]["has_text_message"] for row in rows if row["id"] == str(self.offer.pk)
            )

        self.assertFalse(offer_started(self.brand, "business"))
        self.assertFalse(offer_started(self.creator, "matching"))

        Message.objects.create(
            offer=self.offer, kind=Message.Kind.SYSTEM, side="operator", text="기록"
        )
        Message.objects.create(
            offer=self.offer, kind=Message.Kind.CARD, side="operator", text="진행 카드"
        )
        self.assertFalse(offer_started(self.brand, "business"))
        self.assertFalse(offer_started(self.creator, "matching"))

        # 작성자 계정이 삭제되어 author가 null인 예전 대화도 시작된 대화다.
        Message.objects.create(
            offer=self.offer, kind=Message.Kind.TEXT, side="business", text="문의"
        )
        self.assertTrue(offer_started(self.brand, "business"))
        self.assertTrue(offer_started(self.creator, "matching"))

    def test_expired_response_offer_has_no_action_owner(self):
        for status in ("SENT", "COUNTER", "INTERESTED"):
            self.offer.status = status
            self.offer.expires_at = timezone.now() - timedelta(minutes=1)
            self.offer.save(update_fields=["status", "expires_at"])
            next_action = offer_next_action(self.offer, "business")
            self.assertEqual(
                next_action, {"label": "진행 기록 확인", "actor": "none", "due_at": None, "key": ""}
            )

    def test_schedule_requires_latest_version_and_both_confirmations(self):
        path_business = f"/api/business/offers/{self.offer.pk}/schedule/ack/"
        path_creator = f"/api/matching/offers/{self.offer.pk}/schedule/ack/"
        first = SchedulePlan.objects.create(
            offer=self.offer, version=1, plan_due_at=timezone.now() + timedelta(days=2)
        )
        self.assertIsNone(
            self.brand.get("/api/business/offers/").json()["offers"][0]["schedule_effective"]
        )
        self.assertEqual(self.post(self.brand, path_business, {"version": 1}).status_code, 200)
        self.assertFalse(self.offer.schedule_plans.get(pk=first.pk).confirmed)
        self.assertEqual(self.post(self.creator, path_creator, {"version": 1}).status_code, 200)
        self.assertTrue(self.offer.schedule_plans.get(pk=first.pk).confirmed)
        second = SchedulePlan.objects.create(
            offer=self.offer,
            version=2,
            plan_due_at=timezone.now() + timedelta(days=3),
            note="납기 변경",
        )
        listing = self.brand.get("/api/business/offers/").json()["offers"][0]
        self.assertEqual(listing["schedule_effective"]["version"], 1)
        self.assertEqual(listing["schedule_pending"]["version"], 2)
        self.assertEqual(self.post(self.brand, path_business, {"version": 1}).status_code, 400)
        self.assertEqual(self.post(self.brand, path_business, {"version": 2}).status_code, 200)
        self.assertFalse(self.offer.schedule_plans.get(pk=second.pk).confirmed)

    def test_message_idempotency_unread_and_read_cursor(self):
        first = self.message(self.brand, "안녕하세요", client_key="key-1")
        self.assertEqual(first.status_code, 201)
        again = self.message(self.brand, "안녕하세요", client_key="key-1")
        self.assertEqual(again.status_code, 200)
        self.assertEqual(Message.objects.filter(offer=self.offer).count(), 1)
        room = self.room(self.creator, business=False).json()["room"]
        self.assertEqual(room["unread"], 1)
        self.assertEqual(room["messages"][0]["mine"], False)
        last = room["last_id"]
        self.post(
            self.creator,
            f"/api/matching/offers/{self.offer.pk}/room/read/",
            {"last_read_id": last},
        )
        self.assertEqual(RoomReadCursor.objects.get(user=self.creator_user).last_read_id, last)
        self.assertEqual(self.room(self.creator, business=False).json()["room"]["unread"], 0)
        self.assertTrue(
            Notification.objects.filter(user=self.creator_user, text__contains="새 메시지").exists()
        )

    def test_pre_chat_inquiry_allows_first_exchange_only(self):
        self.offer.status = "APPLIED"
        self.offer.save(update_fields=["status"])
        rooms.record(self.offer, "지원이 접수되었습니다.")
        self.assertTrue(self.room(self.creator, business=False).json()["room"]["open"])
        first = self.message(self.creator, "지원 조건을 문의합니다.", business=False)
        self.assertEqual(first.status_code, 201)
        # 시스템 기록은 답장으로 세지 않으므로 답장 전 두 번째 문의는 막힌다.
        blocked = self.message(self.creator, "추가 문의입니다.", business=False)
        self.assertEqual(blocked.status_code, 400)
        self.assertIn("답장", blocked.json()["detail"])
        reply = self.message(self.brand, "조건을 안내합니다.")
        self.assertEqual(reply.status_code, 201)
        followup = self.message(self.creator, "확인했습니다.", business=False)
        self.assertEqual(followup.status_code, 201)

    def test_pre_chat_limit_applies_to_sent_and_counter(self):
        for status in ("SENT", "COUNTER"):
            self.offer.status = status
            self.offer.source = "BUSINESS_SOURCED"
            self.offer.save(update_fields=["status", "source"])
            Message.objects.filter(offer=self.offer).delete()
            self.assertEqual(self.message(self.brand, "제안을 검토해 주세요.").status_code, 201)
            self.assertEqual(self.message(self.brand, "다시 확인합니다.").status_code, 400)
            self.assertEqual(
                self.message(self.creator, "검토했습니다.", business=False).status_code, 201
            )
            self.assertEqual(self.message(self.brand, "협의합시다.").status_code, 201)

    def test_personal_archive_restore_and_incoming_followup(self):
        self.offer.progress = "SETTLED"
        self.offer.save(update_fields=["progress"])
        Settlement.objects.create(offer=self.offer, status="CONFIRMED", confirmed_at=timezone.now())
        thread = f"offer:{self.offer.pk}"
        path = "/api/business/chat-archive/"
        archive = {"thread": thread, "archived": True}
        self.assertEqual(self.post(self.brand, path, archive).status_code, 200)
        self.assertEqual(self.post(self.brand, path, archive).status_code, 200)
        from .models import ChatArchive

        self.assertEqual(
            ChatArchive.objects.filter(offer=self.offer, user=self.brand_user).count(), 1
        )

        def listed(client, prefix, archived=False):
            result = client.get(
                f"/api/{prefix}/workspace/?view=overview&queue=1&archived={int(archived)}"
            ).json()
            return [item["id"] for item in result["groups"]["queue"]["items"]]

        self.assertNotIn(thread, listed(self.brand, "business"))
        self.assertIn(thread, listed(self.brand, "business", True))
        self.assertIn(thread, listed(self.creator, "matching"))
        self.assertEqual(self.room(self.brand).status_code, 200)
        self.assertEqual(self.message(self.brand, "내 발신은 보관 유지").status_code, 201)
        self.assertNotIn(thread, listed(self.brand, "business"))
        self.assertEqual(
            self.message(self.creator, "후속 수신으로 복원", business=False).status_code, 201
        )
        self.assertIn(thread, listed(self.brand, "business"))
        self.assertNotIn(thread, listed(self.brand, "business", True))
        self.assertEqual(self.post(self.brand, path, archive).status_code, 200)
        self.assertEqual(
            self.post(self.brand, path, {"thread": thread, "archived": False}).status_code, 200
        )
        self.assertIn(thread, listed(self.brand, "business"))
        self.offer.refresh_from_db()
        self.assertEqual(self.offer.progress, "SETTLED")
        self.assertEqual(self.offer.messages.filter(kind="TEXT").count(), 2)
        self.assertEqual(self.offer.settlement.status, "CONFIRMED")
        self.assertEqual(self.offer.settlement.amount, None)
        outsider = Client(HTTP_HOST="localhost:3100")
        outsider.force_login(self.other)
        self.assertEqual(
            self.post(outsider, "/api/matching/chat-archive/", archive).status_code, 404
        )
        self.offer.progress = "NONE"
        self.offer.save(update_fields=["progress"])
        self.assertEqual(self.post(self.brand, path, archive).status_code, 200)
        self.assertNotIn(thread, listed(self.brand, "business"))
        self.assertIn(thread, listed(self.creator, "matching"))
        self.offer.refresh_from_db()
        self.assertEqual(self.offer.progress, "NONE")
        self.assertEqual(
            self.message(self.creator, "진행 중 후속 수신", business=False).status_code, 201
        )
        self.assertIn(thread, listed(self.brand, "business"))

    def test_history_queries_and_reply_are_room_scoped(self):
        old = Message.objects.create(
            offer=self.offer,
            author=self.brand_user,
            side="business",
            text="찾을 오래된 문장 https://example.com/reference",
        )
        Message.objects.bulk_create(
            [Message(offer=self.offer, side="business", text="최근 문장") for _ in range(65)]
        )
        search = self.post(
            self.brand,
            "/api/business/chat-records/",
            {"thread": f"offer:{self.offer.pk}", "operation": "search", "query": "오래된"},
        )
        self.assertEqual(search.status_code, 200)
        self.assertEqual([item["id"] for item in search.json()["items"]], [old.pk])
        context = self.post(
            self.brand,
            "/api/business/chat-records/",
            {"thread": f"offer:{self.offer.pk}", "operation": "context", "message_id": old.pk},
        )
        self.assertEqual(context.status_code, 200)
        self.assertIn(old.pk, [item["id"] for item in context.json()["items"]])
        links = self.post(
            self.brand,
            "/api/business/chat-records/",
            {"thread": f"offer:{self.offer.pk}", "operation": "materials", "kind": "links"},
        )
        self.assertEqual(links.status_code, 200)
        self.assertEqual(links.json()["items"][0]["url"], "https://example.com/reference")
        reply = self.message(
            self.creator, "정정 답장", business=False, reply_to=old.pk, client_key="reply-key"
        )
        self.assertEqual(reply.status_code, 201)
        self.assertEqual(reply.json()["message"]["reply_to"]["id"], old.pk)
        self.assertEqual(
            self.message(
                self.creator, "정정 답장", business=False, reply_to=old.pk, client_key="reply-key"
            ).status_code,
            200,
        )
        other_offer = MatchOffer.objects.create(
            advertiser=self.advertiser, channel=self.channel, status="DECLINED"
        )
        foreign = Message.objects.create(offer=other_offer, side="business", text="다른 방")
        system = Message.objects.create(
            offer=self.offer, side="operator", kind="SYSTEM", text="기록"
        )
        for target in (foreign.pk, system.pk, 9223372036854775807):
            self.assertEqual(
                self.message(
                    self.creator, "잘못된 인용", business=False, reply_to=target
                ).status_code,
                400,
            )
        self.assertEqual(
            self.post(
                self.brand,
                "/api/business/chat-records/",
                {
                    "thread": f"offer:{self.offer.pk}",
                    "operation": "context",
                    "message_id": foreign.pk,
                },
            ).status_code,
            404,
        )
        outsider = Client(HTTP_HOST="localhost:3100")
        outsider.force_login(self.other)
        for endpoint in ("search/", "materials/", "context/"):
            self.assertEqual(
                self.post(
                    outsider,
                    "/api/matching/chat-records/",
                    {
                        "thread": f"offer:{self.offer.pk}",
                        "operation": endpoint.rstrip("/"),
                        "query": "오래된",
                        "message_id": old.pk,
                    },
                ).status_code,
                404,
            )

    def test_history_pagination_and_files_exclude_unsent_uploads(self):
        for index in range(26):
            Message.objects.create(offer=self.offer, side="business", text=f"페이지 검색 {index}")
        base = f"/api/business/offers/{self.offer.pk}/room/"
        first = self.post(
            self.brand,
            "/api/business/chat-records/",
            {"thread": f"offer:{self.offer.pk}", "operation": "search", "query": "페이지"},
        ).json()
        second = self.post(
            self.brand,
            "/api/business/chat-records/",
            {
                "thread": f"offer:{self.offer.pk}",
                "operation": "search",
                "query": "페이지",
                "cursor": first["next_cursor"],
            },
        ).json()
        self.assertEqual(len(first["items"]), 20)
        self.assertEqual(len(second["items"]), 6)
        self.assertFalse(
            set(item["id"] for item in first["items"]) & set(item["id"] for item in second["items"])
        )
        file_id = self.upload(self.brand, "자료.txt", b"safe").json()["file"]["id"]
        self.assertEqual(
            self.post(
                self.brand,
                "/api/business/chat-records/",
                {"thread": f"offer:{self.offer.pk}", "operation": "materials", "kind": "files"},
            ).json()["items"],
            [],
        )
        sent = self.message(self.brand, "자료 확인", file_ids=[file_id]).json()["message"]
        item = self.post(
            self.brand,
            "/api/business/chat-records/",
            {"thread": f"offer:{self.offer.pk}", "operation": "materials", "kind": "files"},
        ).json()["items"][0]
        self.assertEqual(item["file"]["id"], file_id)
        self.assertEqual(item["message_id"], sent["id"])
        MatchOffer.objects.filter(pk=self.offer.pk).update(share_consented_at=None)
        self.assertEqual(
            self.post(
                self.brand,
                "/api/business/chat-records/",
                {"thread": f"offer:{self.offer.pk}", "operation": "materials", "kind": "files"},
            ).status_code,
            404,
        )
        self.assertEqual(self.brand.get(base + "files/" + file_id + "/").status_code, 404)

    def test_completed_conversation_keeps_workflow_locked(self):
        self.offer.progress = "SETTLED"
        self.offer.save(update_fields=["progress"])
        completed = timezone.now()
        Settlement.objects.create(offer=self.offer, status="CONFIRMED", confirmed_at=completed)
        for client, business in ((self.brand, True), (self.creator, False)):
            state = self.room(client, business=business).json()["room"]
            self.assertFalse(state["open"])
            self.assertTrue(state["conversation_open"])
            self.assertTrue(state["can_send"])
            self.assertEqual(state["actions"], [])
            response = self.message(
                client, "완료 후 확인", business=business, client_key=str(business)
            )
            self.assertEqual(response.status_code, 201)
            self.assertEqual(
                self.message(
                    client, "완료 후 확인", business=business, client_key=str(business)
                ).status_code,
                200,
            )
            self.assertEqual(
                self.upload(client, "후속.txt", b"followup", business=business).status_code, 201
            )
            self.assertEqual(
                self.progress(
                    client, "share_brief", business=business, key_points="재개"
                ).status_code,
                400,
            )
        self.offer.refresh_from_db()
        self.assertEqual(self.offer.progress, "SETTLED")
        self.assertIsNone(self.offer.closed_at)
        for status in ("DECLINED", "WITHDRAWN", "EXPIRED"):
            self.offer.status = status
            self.offer.save(update_fields=["status"])
            self.assertEqual(self.message(self.creator, "금지", business=False).status_code, 400)
        self.offer.status = "CONFIRMED"
        self.offer.closed_at = timezone.now()
        self.offer.save(update_fields=["status", "closed_at"])
        self.assertEqual(
            self.message(self.creator, "중단 후 금지", business=False).status_code, 400
        )

    def test_completed_offer_rejects_contact_mutation(self):
        self.offer.progress = "SETTLED"
        self.offer.save(update_fields=["progress"])
        for client, prefix in ((self.brand, "business"), (self.creator, "matching")):
            response = self.post(
                client,
                f"/api/{prefix}/offers/{self.offer.pk}/action/",
                {"action": "contact", "consent": False},
            )
            self.assertEqual(response.status_code, 400)

    def test_completed_offer_rejects_operator_brief_form(self):
        from .admin import BriefAdminForm

        self.offer.progress = "SETTLED"
        self.offer.save(update_fields=["progress"])
        form = BriefAdminForm(data={"offer": str(self.offer.pk), "key_points": "재개 불가"})
        self.assertFalse(form.is_valid())

    def test_settled_legacy_offer_without_closed_at_remains_read_only(self):
        MatchOffer.objects.filter(pk=self.offer.pk).update(progress="SETTLED", closed_at=None)
        room = self.room(self.creator, business=False).json()["room"]
        self.assertFalse(room["open"])
        self.assertFalse(room["can_send"])
        self.assertEqual(room["actions"], [])
        self.assertEqual(
            self.message(self.creator, "종료 후 메시지", business=False).status_code, 400
        )
        path = f"/api/business/offers/{self.offer.pk}/schedule/propose/"
        response = self.brand.post(
            path,
            json.dumps({"brief_due_at": (timezone.now() + timedelta(days=1)).isoformat()}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(self.offer.schedule_plans.exists())

    def test_closed_offer_room_is_read_only(self):
        self.offer.status = "DECLINED"
        self.offer.save(update_fields=["status"])
        room = self.room(self.creator, business=False).json()["room"]
        self.assertFalse(room["open"])
        self.assertEqual(
            self.message(self.creator, "종료 뒤 문의", business=False).status_code, 400
        )
        self.offer.status = "APPLIED"
        self.offer.save(update_fields=["status"])
        self.assertFalse(self.room(self.creator, business=False).json()["room"]["open"])
        self.assertEqual(
            self.message(self.creator, "종료 뒤 문의", business=False).status_code, 400
        )

    def test_incremental_room_fetch(self):
        self.message(self.brand, "첫 번째")
        state = self.room(self.creator, business=False).json()["room"]
        self.message(self.creator, "두 번째", business=False)
        delta = self.room(self.creator, business=False, after=state["last_id"]).json()["room"]
        self.assertEqual([m["text"] for m in delta["messages"]], ["두 번째"])
        self.assertEqual(delta["messages"][0]["mine"], True)

    def test_full_collaboration_flow(self):
        self.assertEqual(self.progress(self.brand, "submit_work").status_code, 400)
        self.assertEqual(
            self.progress(
                self.creator, "share_brief", business=False, key_points="소구"
            ).status_code,
            400,
        )
        self.assertEqual(
            self.progress(
                self.brand,
                "share_brief",
                key_points="핵심 소구",
                required="유료 광고 표기",
            ).status_code,
            200,
        )
        self.offer.refresh_from_db()
        self.assertEqual(self.offer.progress, "BRIEF")
        self.assertEqual(
            self.progress(self.creator, "submit_work", business=False, kind="PLAN").status_code,
            400,
        )
        self.assertEqual(
            self.progress(self.creator, "acknowledge_brief", business=False).status_code, 200
        )
        self.offer.refresh_from_db()
        self.assertEqual(self.offer.progress, "PRODUCTION")

        self.assertEqual(
            self.progress(
                self.creator,
                "submit_work",
                business=False,
                kind="PLAN",
                url="https://docs.example.com/plan",
                note="콘티 초안",
            ).status_code,
            200,
        )
        self.offer.refresh_from_db()
        self.assertEqual(self.offer.progress, "REVIEW")
        self.assertEqual(
            self.progress(
                self.creator,
                "submit_work",
                business=False,
                kind="DRAFT",
                url="javascript:alert(1)",
            ).status_code,
            400,
        )
        submission = Submission.objects.get(offer=self.offer, kind="PLAN")
        self.assertEqual(
            self.progress(
                self.brand, "review", submission_id=submission.pk, decision="approve"
            ).status_code,
            200,
        )
        self.offer.refresh_from_db()
        self.assertEqual(self.offer.progress, "PRODUCTION")

        self.assertEqual(
            self.progress(
                self.creator,
                "submit_work",
                business=False,
                kind="DRAFT",
                url="https://youtu.be/synthetic",
            ).status_code,
            200,
        )
        draft = Submission.objects.get(offer=self.offer, kind="DRAFT")
        self.assertEqual(
            self.progress(
                self.brand,
                "review",
                submission_id=draft.pk,
                decision="changes",
                note="인트로 수정",
                comments=[{"seconds": 63, "kind": "REQUIRED", "text": "1:03 자막 오타"}],
            ).status_code,
            200,
        )
        self.offer.refresh_from_db()
        self.assertEqual(self.offer.progress, "PRODUCTION")
        comment = draft.comments.get()
        self.assertEqual(comment.seconds, 63)
        self.assertEqual(
            self.progress(
                self.creator,
                "resolve_comment",
                business=False,
                comment_id=comment.pk,
                resolved=True,
            ).status_code,
            200,
        )
        self.assertTrue(draft.comments.get().resolved)

        self.assertEqual(
            self.progress(
                self.creator,
                "submit_work",
                business=False,
                kind="DRAFT",
                url="https://youtu.be/synthetic-v2",
            ).status_code,
            200,
        )
        draft_v2 = Submission.objects.get(offer=self.offer, kind="DRAFT", version=2)
        self.assertEqual(
            self.progress(
                self.brand, "review", submission_id=draft_v2.pk, decision="approve"
            ).status_code,
            200,
        )
        self.offer.refresh_from_db()
        self.assertEqual(self.offer.progress, "SCHEDULED")

        self.assertEqual(
            self.progress(
                self.creator,
                "report_live",
                business=False,
                url="https://youtu.be/synthetic-live",
            ).status_code,
            200,
        )
        self.offer.refresh_from_db()
        self.assertEqual(self.offer.progress, "LIVE")
        self.assertEqual(
            self.progress(
                self.brand,
                "verify_live",
                checks={"paid_promotion": True, "description_tag": True, "link_works": True},
            ).status_code,
            200,
        )
        self.assertEqual(
            self.progress(self.brand, "report_settlement", note="계약금액 송금").status_code,
            200,
        )
        self.assertEqual(
            self.progress(self.creator, "confirm_settlement", business=False).status_code, 200
        )
        self.offer.refresh_from_db()
        self.advertiser.refresh_from_db()
        self.assertEqual(self.offer.progress, "SETTLED")
        self.assertIsNone(self.offer.closed_at)
        kinds = [m.kind for m in self.offer.messages.all()]
        self.assertIn("CARD", kinds)
        self.assertIn("SYSTEM", kinds)
        self.assertTrue(
            Notification.objects.filter(user=self.brand_user).exists()
            and Notification.objects.filter(user=self.creator_user).exists()
        )

    def test_progress_requires_confirmed_offer(self):
        self.offer.status = "SELECTED"
        self.offer.save(update_fields=["status"])
        self.assertEqual(
            self.progress(self.brand, "share_brief", key_points="소구").status_code, 400
        )
        self.assertEqual(self.message(self.brand, "협의 메시지").status_code, 201)

    def test_chat_closed_after_collaboration_done(self):
        self.offer.closed_at = timezone.now()
        self.offer.save(update_fields=["closed_at"])
        self.assertEqual(self.message(self.brand, "완료 후 메시지").status_code, 400)
        self.assertEqual(self.room(self.brand).status_code, 200)
        self.assertFalse(self.room(self.brand).json()["room"]["open"])

    def test_revision_limit_warning(self):
        self.progress(self.brand, "share_brief", key_points="소구")
        self.progress(self.creator, "acknowledge_brief", business=False)
        for version in [1, 2]:
            self.progress(
                self.creator,
                "submit_work",
                business=False,
                kind="DRAFT",
                url=f"https://youtu.be/v{version}",
            )
            submission = Submission.objects.get(offer=self.offer, kind="DRAFT", version=version)
            self.progress(
                self.brand,
                "review",
                submission_id=submission.pk,
                decision="changes",
                note=f"수정 {version}",
            )
        card = Message.objects.filter(offer=self.offer, kind="CARD").order_by("-id").first()
        self.assertIn("수정 횟수", card.text)

    def test_brief_versioning_relocks_acknowledgement(self):
        self.progress(self.brand, "share_brief", key_points="v1")
        self.progress(self.creator, "acknowledge_brief", business=False)
        self.progress(self.brand, "share_brief", key_points="v2")
        self.offer.refresh_from_db()
        self.assertEqual(self.offer.progress, "BRIEF")
        room = self.room(self.creator, business=False).json()["room"]
        self.assertEqual(room["brief"]["version"], 2)
        self.assertIsNone(room["brief"]["acknowledged_at"])

    def upload(self, client, name, content, business=True):
        base = "/api/business" if business else "/api/matching"
        return client.post(
            f"{base}/offers/{self.offer.pk}/room/files/",
            {"file": SimpleUploadedFile(name, content)},
        )

    def test_file_upload_attach_and_download(self):
        upload = self.upload(self.brand, "기획안.pdf", b"%PDF-1.4 sample")
        self.assertEqual(upload.status_code, 201)
        file_id = upload.json()["file"]["id"]
        # 텍스트 없이 파일만 보낼 수 있다.
        sent = self.message(self.brand, "", file_ids=[file_id])
        self.assertEqual(sent.status_code, 201)
        payload = sent.json()["message"]["payload"]
        self.assertEqual(payload["files"][0]["filename"], "기획안.pdf")
        # 이미 사용한 파일은 다시 첨부할 수 없다.
        self.assertEqual(self.message(self.brand, "재사용", file_ids=[file_id]).status_code, 400)
        # 상대방이 내려받을 수 있고, 무관한 사용자는 거부된다.
        base = f"/api/matching/offers/{self.offer.pk}/room/files/{file_id}/"
        response = self.creator.get(base)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"%PDF-1.4 sample")
        self.assertIn("attachment", response["Content-Disposition"])
        outsider = Client(HTTP_HOST="localhost:3100")
        outsider.force_login(self.other)
        self.assertEqual(outsider.get(base).status_code, 404)
        # 다른 사람이 올린 파일은 내 메시지에 붙일 수 없다.
        others = self.upload(self.creator, "상대방.pdf", b"%PDF-1.4 x", business=False)
        other_id = others.json()["file"]["id"]
        self.assertEqual(self.message(self.brand, "가로채기", file_ids=[other_id]).status_code, 400)

    def test_draft_file_is_private_until_its_message_is_sent(self):
        for uploader, peer, business, own_side, peer_side in [
            (self.brand, self.creator, True, "business", "matching"),
            (self.creator, self.brand, False, "matching", "business"),
        ]:
            with self.subTest(side=own_side):
                upload = self.upload(uploader, "작성중.txt", b"private draft", business=business)
                self.assertEqual(upload.status_code, 201, upload.content)
                file_id = upload.json()["file"]["id"]
                file_path = f"offers/{self.offer.pk}/room/files/{file_id}/"
                own_path = f"/api/{own_side}/{file_path}"
                peer_path = f"/api/{peer_side}/{file_path}"
                self.assertEqual(uploader.get(own_path).content, b"private draft")
                self.assertEqual(peer.get(peer_path).status_code, 404)

                sent = self.message(uploader, "", business=business, file_ids=[file_id])
                self.assertEqual(sent.status_code, 201, sent.content)
                shared = peer.get(peer_path)
                self.assertEqual(shared.status_code, 200)
                self.assertEqual(shared.content, b"private draft")
                self.assertEqual(uploader.get(own_path).status_code, 200)

    @patch("matching.views.capture_event")
    def test_attachment_retry_returns_same_message_and_captures_once(self, capture):
        file_id = self.upload(self.brand, "초안.pdf", b"%PDF-1.4 retry").json()["file"]["id"]
        first = self.message(
            self.brand, "초안 확인", file_ids=[file_id], client_key="attachment-retry"
        )
        retry = self.message(
            self.brand, "초안 확인", file_ids=[file_id], client_key="attachment-retry"
        )
        self.assertEqual(first.status_code, 201)
        self.assertEqual(retry.status_code, 200)
        self.assertEqual(first.json()["message"]["id"], retry.json()["message"]["id"])
        self.assertEqual(
            sum(call.args[1] == "room_message_sent" for call in capture.call_args_list), 1
        )
        self.offer.closed_at = timezone.now()
        self.offer.save(update_fields=["closed_at"])
        closed_retry = self.message(
            self.brand, "초안 확인", file_ids=[file_id], client_key="attachment-retry"
        )
        self.assertEqual(closed_retry.status_code, 200)
        self.assertEqual(closed_retry.json()["message"]["id"], first.json()["message"]["id"])
        self.assertEqual(
            self.message(self.brand, "종료 후 새 메시지", client_key="new-after-close").status_code,
            400,
        )

    def test_read_cursor_never_moves_backwards_and_rejects_invalid_values(self):
        first = self.message(self.brand, "첫 메시지").json()["message"]["id"]
        last = self.message(self.brand, "두 번째 메시지").json()["message"]["id"]
        path = f"/api/matching/offers/{self.offer.pk}/room/read/"
        self.assertEqual(self.post(self.creator, path, {"last_read_id": last}).status_code, 200)
        self.assertEqual(self.post(self.creator, path, {"last_read_id": first}).status_code, 200)
        self.assertEqual(
            RoomReadCursor.objects.get(offer=self.offer, user=self.creator_user).last_read_id, last
        )
        self.assertEqual(
            self.post(self.creator, path, {"last_read_id": "invalid"}).status_code, 400
        )

    def test_room_explains_pre_chat_send_restriction(self):
        self.offer.status = "SENT"
        self.offer.source = "BUSINESS_SOURCED"
        self.offer.save()
        self.assertTrue(self.room(self.brand).json()["room"]["can_send"])
        self.message(self.brand, "첫 문의")
        blocked = self.room(self.brand).json()["room"]
        self.assertFalse(blocked["can_send"])
        self.assertIn("답장", blocked["send_block_reason"])
        self.message(self.creator, "답장", business=False)
        self.assertTrue(self.room(self.brand).json()["room"]["can_send"])

    def test_historical_briefs_are_readable_and_stale_ack_is_rejected(self):
        self.progress(self.brand, "share_brief", key_points="v1 가이드")
        self.progress(self.brand, "share_brief", key_points="v2 가이드")
        room = self.room(self.creator, business=False).json()["room"]
        self.assertEqual([brief["version"] for brief in room["briefs"]], [2, 1])
        self.assertEqual(
            self.progress(self.creator, "acknowledge_brief", business=False, version=1).status_code,
            400,
        )
        self.assertEqual(
            self.progress(self.creator, "acknowledge_brief", business=False, version=2).status_code,
            200,
        )

    @patch("matching.views.capture_event")
    def test_workflow_event_excludes_brief_text_and_identifiers(self, capture):
        response = self.progress(self.brand, "share_brief", key_points="민감한 제작 설명")
        self.assertEqual(response.status_code, 200)
        event = next(
            call for call in capture.call_args_list if call.args[1] == "room_workflow_completed"
        )
        self.assertEqual(event.args[2], {"action": "share_brief", "offer_id": self.offer.pk})

    def test_file_upload_rejects_bad_type_and_closed_room(self):
        self.assertEqual(self.upload(self.brand, "악성.exe", b"MZ fake").status_code, 400)
        self.assertEqual(self.upload(self.brand, "위장.pdf", b"not a pdf").status_code, 400)
        self.assertEqual(self.upload(self.brand, "문서.docx", b"not a zip").status_code, 400)
        self.assertEqual(
            self.upload(
                self.creator, "메모.txt", "안녕하세요".encode(), business=False
            ).status_code,
            201,
        )
        self.offer.closed_at = timezone.now()
        self.offer.save(update_fields=["closed_at"])
        self.assertEqual(self.upload(self.brand, "끝.pdf", b"%PDF-1.4").status_code, 400)

    def test_peer_last_read_marker(self):
        self.message(self.brand, "확인해 주세요")
        last_id = Message.objects.get(offer=self.offer).pk
        room = self.room(self.brand).json()["room"]
        self.assertEqual(room["peer_last_read"], 0)
        self.post(
            self.creator,
            f"/api/matching/offers/{self.offer.pk}/room/read/",
            {"last_read_id": last_id},
        )
        room = self.room(self.brand).json()["room"]
        self.assertEqual(room["peer_last_read"], last_id)

    def test_before_pagination(self):
        Message.objects.bulk_create(
            Message(offer=self.offer, author=self.brand_user, side="business", text=f"m{i}")
            for i in range(120)
        )
        first_page = self.room(self.brand).json()["room"]
        self.assertEqual(len(first_page["messages"]), 50)
        self.assertTrue(first_page["has_more"])
        second_page = self.room(self.brand, before=first_page["messages"][0]["id"]).json()["room"]
        self.assertEqual(len(second_page["messages"]), 50)
        self.assertTrue(second_page["has_more"])
        self.assertLess(second_page["messages"][-1]["id"], first_page["messages"][0]["id"])
        third_page = self.room(self.brand, before=second_page["messages"][0]["id"]).json()["room"]
        self.assertEqual(len(third_page["messages"]), 20)
        self.assertFalse(third_page["has_more"])

    def test_youtube_video_id_parsing(self):
        valid = "abcDEF12345"
        for url in [
            f"https://youtu.be/{valid}",
            f"https://www.youtube.com/watch?v={valid}&t=3s",
            f"https://www.youtube.com/shorts/{valid}",
            f"https://youtube.com/embed/{valid}",
        ]:
            self.assertEqual(rooms.youtube_video_id(url), valid)
        for url in [
            "https://docs.example.com/plan",
            "https://www.youtube.com/watch?v=short",
            "https://youtu.be/",
            "javascript:alert(1)",
        ]:
            self.assertEqual(rooms.youtube_video_id(url), "")

    def test_publication_edit_returns_saved_link_without_reloading(self):
        self.offer.progress = "SCHEDULED"
        self.offer.save(update_fields=["progress"])
        first = self.progress(
            self.creator,
            "report_live",
            business=False,
            url="https://youtu.be/abcdefghijk",
            published_at="2026-10-01T12:30:00+09:00",
        )
        self.assertEqual(first.status_code, 200)
        edited = self.progress(
            self.creator,
            "report_live",
            business=False,
            url="https://youtu.be/lmnopqrstuv",
            published_at="2026-10-01T12:30:00+09:00",
        )
        self.assertEqual(edited.status_code, 200)
        publication = edited.json()["room"]["publication"]
        self.assertEqual(publication["url"], "https://youtu.be/lmnopqrstuv")
        self.assertEqual(publication["video_id"], "lmnopqrstuv")
        self.assertIsNone(publication["confirmed_at"])
        reloaded = self.room(self.creator, business=False).json()["room"]["publication"]
        self.assertEqual(
            parse_datetime(reloaded.pop("published_at")),
            parse_datetime(publication.pop("published_at")),
        )
        self.assertEqual(reloaded, publication)

    def test_publication_metrics_from_synced_video(self):
        self.offer.progress = "LIVE"
        self.offer.save(update_fields=["progress"])
        Publication.objects.create(
            offer=self.offer,
            url="https://youtu.be/abcDEF12345",
            video_id="abcDEF12345",
        )
        Video.objects.create(
            channel=self.channel,
            youtube_id="abcDEF12345",
            fetched_at=timezone.now(),
            metadata={"view_count": "1234", "like_count": "56", "comment_count": "7"},
        )
        refresh_publications()
        publication = Publication.objects.get(offer=self.offer)
        self.assertEqual(publication.metrics, {"views": 1234, "likes": 56, "comments": 7})
        self.assertIsNotNone(publication.metrics_at)
        self.assertTrue(
            self.offer.messages.filter(kind="SYSTEM", text__contains="성과 집계").exists()
        )
        room = self.room(self.brand).json()["room"]
        self.assertEqual(room["publication"]["metrics"]["views"], 1234)

    @patch("creators.google.data_api")
    def test_publication_metrics_via_youtube_api(self, data_api):
        grant = OAuthGrant.objects.create(
            user=self.creator_user,
            subject="synthetic-subject",
            access_encrypted=google.encrypt("synthetic-google-token"),
            expires_at=timezone.now() + timedelta(hours=1),
        )
        self.channel.grant = grant
        self.channel.save(update_fields=["grant"])
        self.offer.progress = "SCHEDULED"
        self.offer.save(update_fields=["progress"])
        self.progress(
            self.creator,
            "report_live",
            business=False,
            url="https://youtu.be/abcDEF12345",
        )
        publication = Publication.objects.get(offer=self.offer)
        self.assertEqual(publication.video_id, "abcDEF12345")
        data_api.return_value = {
            "items": [
                {
                    "statistics": {
                        "viewCount": "9000",
                        "likeCount": "120",
                        "commentCount": "30",
                    }
                }
            ]
        }
        refresh_publications()
        publication.refresh_from_db()
        self.assertEqual(publication.metrics["views"], 9000)
        # 영상을 교체하면 집계가 초기화된다.
        self.progress(
            self.creator,
            "report_live",
            business=False,
            url="https://youtu.be/zzzzz99999x",
        )
        publication.refresh_from_db()
        self.assertEqual(publication.metrics, {})
        self.assertIsNone(publication.metrics_at)

    def test_verify_live_requires_check_and_settlement_waits_for_it(self):
        self.offer.progress = "SCHEDULED"
        self.offer.save(update_fields=["progress"])
        self.progress(
            self.creator,
            "report_live",
            business=False,
            url="https://youtu.be/abcDEF12345",
            published_at="2026-09-16T15:30",
        )
        # 시간대 없는 입력도 서비스 시간대로 해석해 저장한다.
        self.assertTrue(timezone.is_aware(Publication.objects.get(offer=self.offer).published_at))
        # 공개 확인 전에는 지급 보고가 막힌다.
        self.assertEqual(
            self.progress(self.brand, "report_settlement", amount=1000).status_code, 400
        )
        # 확인 항목 없이는 공개 확인을 완료할 수 없다.
        self.assertEqual(self.progress(self.brand, "verify_live", checks={}).status_code, 400)
        self.assertEqual(
            self.progress(
                self.brand,
                "verify_live",
                checks={"paid_promotion": True, "link_works": False},
            ).status_code,
            200,
        )
        self.assertEqual(
            self.progress(self.brand, "report_settlement", amount=1000).status_code, 200
        )

    def test_settlement_amount_recorded(self):
        self.offer.progress = "LIVE"
        self.offer.save(update_fields=["progress"])
        Publication.objects.create(
            offer=self.offer, url="https://youtu.be/abcDEF12345", confirmed_at=timezone.now()
        )
        self.assertEqual(self.progress(self.brand, "report_settlement", amount=-1).status_code, 400)
        self.assertEqual(
            self.progress(
                self.brand, "report_settlement", amount=1500000, note="세금계산서 발행 완료"
            ).status_code,
            200,
        )
        settlement = self.offer.settlement
        self.assertEqual(settlement.amount, 1500000)
        card = Message.objects.filter(offer=self.offer, kind="CARD").order_by("-id").first()
        self.assertIn("1,500,000", card.text)
        room = self.room(self.creator, business=False).json()["room"]
        self.assertEqual(room["settlement"]["amount"], 1500000)

    def test_quick_phrases_crud_and_limit(self):
        base = "/api/business/phrases/"
        self.assertEqual(self.brand.get(base).json()["phrases"], [])
        created = self.post(self.brand, base, {"text": "자료 전달드립니다."})
        self.assertEqual(created.status_code, 201)
        self.assertEqual(
            self.post(self.brand, base, {"text": "자료 전달드립니다."}).status_code, 201
        )
        self.assertEqual(len(self.brand.get(base).json()["phrases"]), 1)
        for i in range(9):
            self.post(self.brand, base, {"text": f"문구{i}"})
        self.assertEqual(self.post(self.brand, base, {"text": "초과"}).status_code, 400)
        phrase_id = self.brand.get(base).json()["phrases"][0]["id"]
        self.post(self.brand, f"{base}{phrase_id}/delete/", {})
        self.assertEqual(len(self.brand.get(base).json()["phrases"]), 9)
        # 표면이 다르면 다른 목록이다.
        self.assertEqual(self.creator.get("/api/matching/phrases/").json()["phrases"], [])
        # 다른 사용자의 문구는 삭제되지 않는다.
        self.post(self.creator, "/api/matching/phrases/", {"text": "인플루언서 문구"})
        mine = QuickPhrase.objects.get(user=self.creator_user)
        self.post(self.brand, f"{base}{mine.pk}/delete/", {})
        self.assertTrue(QuickPhrase.objects.filter(pk=mine.pk).exists())

    def test_room_events_requires_auth_and_surface(self):
        path = f"/api/matching/offers/{self.offer.pk}/room/events/"
        self.assertEqual(Client(HTTP_HOST="localhost:3100").get(path).status_code, 401)
        self.assertEqual(
            self.creator.get(path.replace("/matching/", "/business/")).status_code, 404
        )


@override_settings(INFLUENCER_SITE_URL="http://testserver")
class RoomEventTests(TransactionTestCase):
    """SSE 스트림은 비동기 스레드에서 DB를 읽으므로 커밋되는 트랜잭션 케이스가 필요하다."""

    @transaction.atomic
    def setUp(self):
        self.brand_user = get_user_model().objects.create_user(username="sse-business-test")
        self.creator_user = get_user_model().objects.create_user(username="sse-creator-test")
        member(self.creator_user)
        self.business = BusinessAccount.objects.create(
            user=self.brand_user,
            name="검증광고주",
            website="https://brand.example.com",
            representative="검증 담당자",
            status="REVIEW_APPROVED",
        )
        CreatorProfile.objects.create(user=self.creator_user)
        self.channel = Channel.objects.create(
            user=self.creator_user,
            youtube_id="synthetic-sse-channel",
            metadata={"title": "검증 채널"},
            status="CONNECTED",
            next_sync_at=timezone.now() + timedelta(days=100),
        )
        self.advertiser = advertiser_for(self.business)
        self.offer = MatchOffer.objects.create(
            advertiser=self.advertiser,
            channel=self.channel,
            status="CONFIRMED",
            proposed_fee_min=1000000,
            proposed_fee_max=1000000,
            share_consented_at=timezone.now(),
            expires_at=timezone.now() + timedelta(days=3),
        )

    def test_room_events_streams_new_messages(self):
        Message.objects.create(
            offer=self.offer,
            author=self.brand_user,
            side="business",
            text="실시간 검증",
        )
        sync = Client(HTTP_HOST="localhost:3100")
        sync.force_login(self.creator_user)

        async def scenario():
            client = AsyncClient()
            client.cookies.update(sync.cookies)
            response = await client.get(f"/api/matching/offers/{self.offer.pk}/room/events/")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response["Content-Type"], "text/event-stream")
            stream = response.streaming_content.__aiter__()
            try:
                frame = await asyncio.wait_for(stream.__anext__(), timeout=10)
                text = frame if isinstance(frame, str) else frame.decode()
                self.assertIn('"실시간 검증"', text)
                self.assertIn("data:", text)
            finally:
                await stream.aclose()

        asyncio.run(scenario())

    def test_shared_signal_skips_idle_database_reads_and_cache_miss_falls_back(self):
        Message.objects.create(offer=self.offer, side="operator", text="first message")
        sync = Client(HTTP_HOST="testserver")
        sync.force_login(self.creator_user)

        async def scenario(version, expected_calls):
            client = AsyncClient()
            client.cookies.update(sync.cookies)
            response = await client.get(f"/api/matching/offers/{self.offer.pk}/room/events/")
            self.assertEqual(response.status_code, 200)
            stream = response.streaming_content.__aiter__()
            with (
                patch("matching.room_events.room_version", return_value=version),
                patch("matching.views._room_updates", wraps=_room_updates) as reads,
                patch("matching.views.asyncio.sleep", new_callable=AsyncMock),
            ):
                try:
                    first = await stream.__anext__()
                    self.assertIn(b"first message", first)
                    ping = await stream.__anext__()
                    self.assertEqual(ping, b"event: heartbeat\ndata: {}\n\n")
                    self.assertEqual(reads.call_count, expected_calls)
                finally:
                    await stream.aclose()

        asyncio.run(scenario("unchanged", 1))
        asyncio.run(scenario(None, 4))

    def test_read_or_state_signal_refreshes_client_without_replaying_messages(self):
        Message.objects.create(offer=self.offer, side="operator", text="first message")
        sync = Client(HTTP_HOST="testserver")
        sync.force_login(self.creator_user)

        async def scenario():
            client = AsyncClient()
            client.cookies.update(sync.cookies)
            response = await client.get(f"/api/matching/offers/{self.offer.pk}/room/events/")
            stream = response.streaming_content.__aiter__()
            with (
                patch("matching.room_events.room_version", side_effect=["initial", "changed"]),
                patch("matching.views.asyncio.sleep", new_callable=AsyncMock),
            ):
                try:
                    first = await stream.__anext__()
                    self.assertIn(b"first message", first)
                    self.assertEqual(await stream.__anext__(), b"event: refresh\ndata: {}\n\n")
                finally:
                    await stream.aclose()

        asyncio.run(scenario())

    @override_settings(
        INFLUENCER_SITE_URL="http://localhost:3100",
        ADVERTISER_SITE_URL="http://testserver",
    )
    def test_room_events_stop_after_legacy_offer_access_removed(self):
        self.advertiser.status = "NEGOTIATING"
        self.advertiser.save(update_fields=["status"])
        self.offer.status = "INTERESTED"
        self.offer.save(update_fields=["status"])
        Message.objects.create(offer=self.offer, side="operator", text="첫 메시지")
        sync = Client(HTTP_HOST="testserver")
        sync.force_login(self.brand_user)
        sync.cookies["porturun_business_session"] = sync.cookies[
            "porturun_influencer_session"
        ].value

        def remove_access_and_post():
            # 구 슬롯에서 변경된 접근 상태도 이미 열린 SSE에서 다시 검사한다.
            MatchOffer.objects.filter(pk=self.offer.pk).update(share_consented_at=None)
            Message.objects.create(offer=self.offer, side="operator", text="철회 후 비밀")

        async def scenario():
            client = AsyncClient()
            client.cookies.update(sync.cookies)
            response = await client.get(f"/api/business/offers/{self.offer.pk}/room/events/")
            self.assertEqual(response.status_code, 200)
            stream = response.streaming_content.__aiter__()
            try:
                first = await asyncio.wait_for(stream.__anext__(), timeout=10)
                self.assertIn("첫 메시지", first.decode() if isinstance(first, bytes) else first)
                await sync_to_async(remove_access_and_post)()
                next_frame = await asyncio.wait_for(stream.__anext__(), timeout=10)
                text = next_frame.decode() if isinstance(next_frame, bytes) else next_frame
                self.assertIn("event: close", text)
                self.assertNotIn("철회 후 비밀", text)
            finally:
                await stream.aclose()

        asyncio.run(scenario())

    def test_room_events_stop_after_session_invalidation(self):
        Message.objects.create(offer=self.offer, side="operator", text="첫 메시지")
        sync = Client(HTTP_HOST="testserver")
        sync.force_login(self.creator_user)

        def invalidate_and_post():
            invalidate_sessions(self.creator_user.pk)
            Message.objects.create(offer=self.offer, side="operator", text="로그아웃 후 비밀")

        async def scenario():
            client = AsyncClient()
            client.cookies.update(sync.cookies)
            response = await client.get(f"/api/matching/offers/{self.offer.pk}/room/events/")
            self.assertEqual(response.status_code, 200)
            stream = response.streaming_content.__aiter__()
            try:
                first = await asyncio.wait_for(stream.__anext__(), timeout=10)
                self.assertIn("첫 메시지", first.decode() if isinstance(first, bytes) else first)
                await sync_to_async(invalidate_and_post)()
                next_frame = await asyncio.wait_for(stream.__anext__(), timeout=10)
                text = next_frame.decode() if isinstance(next_frame, bytes) else next_frame
                self.assertIn("event: close", text)
                self.assertNotIn("로그아웃 후 비밀", text)
            finally:
                await stream.aclose()

        asyncio.run(scenario())

    def test_room_poll_excludes_message_committed_after_share_revocation(self):
        sync = Client(HTTP_HOST="localhost:3200")
        sync.force_login(self.brand_user)
        session_key = sync.cookies["porturun_influencer_session"].value

        def revoke_after_authorization(*args, **kwargs):
            offer = get_offer(*args, **kwargs)
            MatchOffer.objects.filter(pk=offer.pk).update(share_consented_at=None)
            Message.objects.create(offer=offer, side="operator", text="철회 후 비밀")
            return offer

        with patch("matching.views.get_offer", side_effect=revoke_after_authorization):
            rows = _room_updates(self.offer.pk, 0, self.brand_user.pk, "business", session_key)
        self.assertEqual(rows, [])
