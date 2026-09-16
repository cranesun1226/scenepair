"""협업 대화방의 권한·읽음·진행 전이와 카카오톡 발송 경계를 검증한다."""

import asyncio
import base64
import json
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import (
    AsyncClient,
    Client,
    TestCase,
    TransactionTestCase,
    override_settings,
)
from django.utils import timezone

from accounts import kakao
from accounts.models import KakaoToken
from creators.models import Channel, CreatorProfile

from .models import (
    BusinessAccount,
    Campaign,
    CollaborationProfile,
    ContactPreference,
    MatchOffer,
    Message,
    Notification,
    RoomReadCursor,
    Submission,
)
from .services import dispatch_notifications

KEY = base64.urlsafe_b64encode(b"test" * 8).decode()
CAMPAIGN = {
    "title": "검증용 캠페인",
    "brand": "검증용 브랜드",
    "category": "생활·리빙",
    "objective": "브랜드·제품 인지도",
    "audience": "상관 없음",
    "budget_min": 1000000,
    "budget_max": 2000000,
    "format": "롱폼 영상 PPL",
    "schedule": "협의",
    "deliverables": "영상 1건",
    "rights": "2차 활용: 없음 · 경쟁사 제한: 없음",
    "revisions": 1,
}


@override_settings(
    GOOGLE_CLIENT_ID="synthetic-client",
    GOOGLE_CLIENT_SECRET="synthetic-secret",
    YOUTUBE_TOKEN_ENCRYPTION_KEY=KEY,
    MATCHING_EMAIL_ENABLED=False,
    KAKAO_TALK_MESSAGE=False,
)
class RoomTests(TestCase):
    def setUp(self):
        self.brand_user = get_user_model().objects.create_user(username="room-business-test")
        self.creator_user = get_user_model().objects.create_user(username="room-creator-test")
        self.other = get_user_model().objects.create_user(username="room-other-test")
        self.business = BusinessAccount.objects.create(
            user=self.brand_user,
            name="검증기업",
            website="https://brand.example.com",
            representative="검증 담당자",
            status="EMAIL_CONFIRMED",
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
        CollaborationProfile.objects.create(
            channel=self.channel,
            available=True,
            consented_at=timezone.now(),
        )
        self.campaign = Campaign.objects.create(
            business=self.business, status="AGREED", **CAMPAIGN
        )
        self.offer = MatchOffer.objects.create(
            campaign=self.campaign,
            channel=self.channel,
            status="CONFIRMED",
            proposed_fee=1000000,
            creator_fee=1000000,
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
            Notification.objects.filter(
                user=self.creator_user, text__contains="새 메시지"
            ).exists()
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
        self.campaign.refresh_from_db()
        self.assertEqual(self.offer.progress, "SETTLED")
        self.assertEqual(self.campaign.status, "COMPLETED")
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

    def test_chat_closed_after_campaign_done(self):
        self.campaign.status = "COMPLETED"
        self.campaign.save(update_fields=["status"])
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
            submission = Submission.objects.get(
                offer=self.offer, kind="DRAFT", version=version
            )
            self.progress(
                self.brand,
                "review",
                submission_id=submission.pk,
                decision="changes",
                note=f"수정 {version}",
            )
        card = (
            Message.objects.filter(offer=self.offer, kind="CARD")
            .order_by("-id")
            .first()
        )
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

    @override_settings(KAKAO_TALK_MESSAGE=True)
    @patch("accounts.kakao.provider_request")
    def test_kakao_dispatch_sends_memo(self, request_mock):
        request_mock.return_value = {"result_code": 0}
        KakaoToken.objects.create(
            user=self.creator_user,
            access_encrypted=kakao.encrypt("synthetic-access"),
            refresh_encrypted=kakao.encrypt("synthetic-refresh"),
            expires_at=timezone.now() + timedelta(hours=1),
        )
        ContactPreference.objects.create(
            user=self.creator_user, talk_enabled=True
        )
        notification = Notification.objects.create(
            user=self.creator_user, surface="creator", text="새 메시지가 도착했습니다."
        )
        dispatch_notifications()
        notification.refresh_from_db()
        self.assertEqual(notification.kakao_status, "SENT")
        args = request_mock.call_args
        self.assertEqual(args.args[1], "https://kapi.kakao.com/v2/api/talk/memo/default/send")
        self.assertIn("synthetic-access", args.kwargs["headers"]["Authorization"])

    @override_settings(KAKAO_TALK_MESSAGE=True)
    def test_kakao_dispatch_skips_without_consent_or_token(self):
        ContactPreference.objects.create(user=self.creator_user, talk_enabled=True)
        first = Notification.objects.create(
            user=self.creator_user, surface="creator", text="알림"
        )
        dispatch_notifications()
        first.refresh_from_db()
        self.assertEqual(first.kakao_status, "SKIPPED")
        KakaoToken.objects.create(
            user=self.brand_user,
            access_encrypted=kakao.encrypt("synthetic-access"),
            expires_at=timezone.now() + timedelta(hours=1),
        )
        ContactPreference.objects.create(user=self.brand_user, talk_enabled=False)
        second = Notification.objects.create(
            user=self.brand_user, surface="business", text="알림"
        )
        dispatch_notifications()
        second.refresh_from_db()
        self.assertEqual(second.kakao_status, "SKIPPED")

    @override_settings(KAKAO_TALK_MESSAGE=True)
    @patch("accounts.kakao.provider_request")
    def test_kakao_dispatch_refreshes_expired_token(self, request_mock):
        request_mock.side_effect = [
            {"access_token": "synthetic-new", "expires_in": 3600},
            {"result_code": 0},
        ]
        KakaoToken.objects.create(
            user=self.creator_user,
            access_encrypted=kakao.encrypt("synthetic-old"),
            refresh_encrypted=kakao.encrypt("synthetic-refresh"),
            expires_at=timezone.now() - timedelta(minutes=1),
        )
        ContactPreference.objects.create(user=self.creator_user, talk_enabled=True)
        notification = Notification.objects.create(
            user=self.creator_user, surface="creator", text="알림"
        )
        dispatch_notifications()
        notification.refresh_from_db()
        self.assertEqual(notification.kakao_status, "SENT")
        self.assertEqual(request_mock.call_count, 2)
        self.assertEqual(
            kakao.decrypt(KakaoToken.objects.get().access_encrypted), "synthetic-new"
        )

    def test_room_events_requires_auth_and_surface(self):
        path = f"/api/matching/offers/{self.offer.pk}/room/events/"
        self.assertEqual(Client(HTTP_HOST="localhost:3100").get(path).status_code, 401)
        self.assertEqual(self.creator.get(path.replace("/matching/", "/business/")).status_code, 404)


@override_settings(INFLUENCER_SITE_URL="http://testserver")
class RoomEventTests(TransactionTestCase):
    """SSE 스트림은 비동기 스레드에서 DB를 읽으므로 커밋되는 트랜잭션 케이스가 필요하다."""

    def setUp(self):
        self.brand_user = get_user_model().objects.create_user(username="sse-business-test")
        self.creator_user = get_user_model().objects.create_user(username="sse-creator-test")
        self.business = BusinessAccount.objects.create(
            user=self.brand_user,
            name="검증기업",
            website="https://brand.example.com",
            representative="검증 담당자",
            status="EMAIL_CONFIRMED",
        )
        CreatorProfile.objects.create(user=self.creator_user)
        self.channel = Channel.objects.create(
            user=self.creator_user,
            youtube_id="synthetic-sse-channel",
            metadata={"title": "검증 채널"},
            status="CONNECTED",
            next_sync_at=timezone.now() + timedelta(days=100),
        )
        self.campaign = Campaign.objects.create(
            business=self.business, status="AGREED", **CAMPAIGN
        )
        self.offer = MatchOffer.objects.create(
            campaign=self.campaign,
            channel=self.channel,
            status="CONFIRMED",
            proposed_fee=1000000,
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
            response = await client.get(
                f"/api/matching/offers/{self.offer.pk}/room/events/"
            )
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
