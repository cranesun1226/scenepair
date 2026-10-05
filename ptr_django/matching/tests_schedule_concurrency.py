"""일정 버전과 양측 확인을 실제 PostgreSQL 협업 행 잠금으로 검증한다."""

import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Event, local
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import close_old_connections, connection, transaction
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from compliance.test_factories import member
from creators.models import Channel, CreatorProfile

from . import views
from .models import BusinessAccount, MatchOffer, Message, SchedulePlan
from .test_factories import advertiser_for
from .workspace import schedule_state

TEST_SETTINGS = {
    "MATCHING_EMAIL_ENABLED": False,
    "SLACK_NOTIFICATIONS_ENABLED": False,
    "INFLUENCER_SITE_URL": "http://localhost:3100",
    "ADVERTISER_SITE_URL": "http://localhost:3200",
}


class ScheduleFixture:
    @transaction.atomic
    def setUp(self):
        self.brand_user = get_user_model().objects.create_user(username="schedule-business")
        self.creator_user = get_user_model().objects.create_user(username="schedule-creator")
        member(self.creator_user)
        self.business = BusinessAccount.objects.create(
            user=self.brand_user,
            name="격리 일정 기업",
            website="https://schedule.example.test",
            representative="격리 담당자",
            status="REVIEW_APPROVED",
        )
        CreatorProfile.objects.create(user=self.creator_user)
        self.channel = Channel.objects.create(
            user=self.creator_user,
            youtube_id="synthetic-schedule-channel",
            metadata={"title": "격리 일정 채널"},
            status="CONNECTED",
            next_sync_at=timezone.now() + timedelta(days=100),
        )
        self.offer = MatchOffer.objects.create(
            advertiser=advertiser_for(self.business),
            channel=self.channel,
            status="CONFIRMED",
            proposed_fee_min=1000000,
            creator_fee=1000000,
            ppl_type="PLANNED",
            share_consented_at=timezone.now(),
        )
        self.clients = {}
        self.sessions = {}
        for side, user, host, cookie in (
            ("business", self.brand_user, "localhost:3200", "porturun_business_session"),
            ("creator", self.creator_user, "localhost:3100", "porturun_influencer_session"),
        ):
            client = Client(HTTP_HOST=host)
            client.force_login(user)
            client.cookies[cookie] = client.cookies["porturun_influencer_session"].value
            self.clients[side] = client
            self.sessions[side] = (host, cookie, client.cookies[cookie].value)
        # 실제 시스템 이력은 남기되 외부 알림·공유 Redis에는 접근하지 않는다.
        notifications = patch("matching.rooms.notify_room")
        notifications.start()
        self.addCleanup(notifications.stop)

    def post(self, side, action, data, client=None):
        prefix = "business" if side == "business" else "matching"
        return (client or self.clients[side]).post(
            f"/api/{prefix}/offers/{self.offer.pk}/schedule/{action}/",
            json.dumps(data),
            content_type="application/json",
        )

    def proposal(self, base=0):
        return {
            "base_version": base,
            "note": "격리 일정 변경",
            "plan_due_at": (timezone.now() + timedelta(days=5)).isoformat(),
        }

    def effective_and_pending(self):
        self.offer.refresh_from_db()
        return schedule_state(self.offer, "creator")


@override_settings(**TEST_SETTINGS)
class ScheduleVersionContractTests(ScheduleFixture, TestCase):
    def test_old_client_without_base_version_can_still_propose(self):
        data = self.proposal()
        data.pop("base_version")
        self.assertEqual(self.post("business", "propose", data).status_code, 201)
        self.assertEqual(self.post("creator", "propose", data).status_code, 201)
        self.assertEqual(
            list(self.offer.schedule_plans.order_by("version").values_list("version", flat=True)),
            [1, 2],
        )
        effective, pending = self.effective_and_pending()
        self.assertIsNone(effective)
        self.assertEqual(pending["version"], 2)
        self.assertFalse(pending["business_approved"])
        self.assertFalse(pending["creator_approved"])

    def test_stale_base_rejects_without_plan_or_history_side_effects(self):
        self.assertEqual(self.post("business", "propose", self.proposal()).status_code, 201)
        messages = Message.objects.filter(offer=self.offer).count()
        response = self.post("creator", "propose", self.proposal(0))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "VALIDATION_ERROR")
        self.assertEqual(self.offer.schedule_plans.count(), 1)
        self.assertEqual(Message.objects.filter(offer=self.offer).count(), messages)

    def test_malformed_or_negative_base_rejects_without_writes(self):
        for value in (
            None,
            True,
            False,
            0.0,
            1.9,
            "",
            "invalid",
            "-1",
            " 0",
            "٠",
            "1" * 5000,
            {},
            [],
            -1,
        ):
            with self.subTest(base_version=value):
                response = self.post("business", "propose", self.proposal(value))
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["error"], "VALIDATION_ERROR")
                self.assertFalse(self.offer.schedule_plans.exists())
                self.assertFalse(Message.objects.filter(offer=self.offer).exists())

    def test_ascii_digit_string_base_retains_integer_contract(self):
        self.assertEqual(self.post("business", "propose", self.proposal("0")).status_code, 201)
        self.assertEqual(self.post("creator", "propose", self.proposal("1")).status_code, 201)
        self.assertEqual(
            list(self.offer.schedule_plans.order_by("version").values_list("version", flat=True)),
            [1, 2],
        )


@skipUnless(connection.vendor == "postgresql", "PostgreSQL 실제 행 잠금 검증")
@override_settings(**TEST_SETTINGS)
class ScheduleConcurrencyTests(ScheduleFixture, TransactionTestCase):
    def assert_serialized_requests(self, first, second):
        locked, release, attempting = Event(), Event(), Event()
        worker = local()
        waiting_pid = []
        original_get_offer = views.get_offer

        def synchronized_get_offer(*args, **kwargs):
            if kwargs.get("lock") and worker.position == "second":
                with connection.cursor() as cursor:
                    cursor.execute("SELECT pg_backend_pid()")
                    waiting_pid.append(cursor.fetchone()[0])
                attempting.set()
            offer = original_get_offer(*args, **kwargs)
            if kwargs.get("lock") and worker.position == "first":
                locked.set()
                if not release.wait(10):
                    raise AssertionError("첫 일정 요청의 잠금 해제 시간 초과")
            return offer

        def request(position, specification):
            close_old_connections()
            worker.position = position
            side, action, data = specification
            host, cookie, session = self.sessions[side]
            client = Client(HTTP_HOST=host)
            client.cookies[cookie] = session
            try:
                response = self.post(side, action, data, client)
                return response.status_code, response.json()
            finally:
                close_old_connections()

        with (
            patch("matching.views.get_offer", side_effect=synchronized_get_offer),
            ThreadPoolExecutor(max_workers=2) as pool,
        ):
            initial = pool.submit(request, "first", first)
            try:
                self.assertTrue(locked.wait(5), "첫 요청이 협업 행을 잠가야 합니다.")
                following = pool.submit(request, "second", second)
                self.assertTrue(attempting.wait(5), "상대 요청이 협업 잠금에 도달해야 합니다.")
                # 단순한 스레드 시작 순서 대신 DB가 실제 Lock 대기 중임을 확인한다.
                deadline = time.monotonic() + 5
                waiting = False
                while time.monotonic() < deadline:
                    with connection.cursor() as cursor:
                        cursor.execute(
                            "SELECT wait_event_type FROM pg_stat_activity WHERE pid = %s",
                            [waiting_pid[0]],
                        )
                        row = cursor.fetchone()
                    if row and row[0] == "Lock":
                        waiting = True
                        break
                    if following.done():
                        break
                    time.sleep(0.01)
                self.assertTrue(
                    waiting, "상대 요청은 첫 요청의 PostgreSQL 행 잠금을 기다려야 합니다."
                )
                self.assertFalse(following.done())
            finally:
                release.set()
            return initial.result(timeout=10), following.result(timeout=10)

    def seed_amendment(self):
        due = timezone.now() + timedelta(days=3)
        self.effective = SchedulePlan.objects.create(
            offer=self.offer,
            version=1,
            plan_due_at=due,
            business_approved_at=timezone.now(),
            creator_approved_at=timezone.now(),
        )
        self.pending = SchedulePlan.objects.create(
            offer=self.offer,
            version=2,
            plan_due_at=due + timedelta(days=1),
            note="기한 조정",
            business_approved_at=timezone.now(),
        )

    def test_same_base_simultaneous_proposals_create_only_one_new_version(self):
        first, second = self.assert_serialized_requests(
            ("business", "propose", self.proposal()),
            ("creator", "propose", self.proposal()),
        )
        self.assertEqual(first[0], 201)
        self.assertEqual(second[0], 400)
        self.assertEqual(second[1]["error"], "VALIDATION_ERROR")
        self.assertEqual(self.offer.schedule_plans.count(), 1)
        self.assertEqual(Message.objects.filter(offer=self.offer).count(), 1)
        effective, pending = self.effective_and_pending()
        self.assertIsNone(effective)
        self.assertEqual(pending["version"], 1)
        self.assertFalse(pending["business_approved"])
        self.assertFalse(pending["creator_approved"])

    def test_proposal_commits_first_rejects_waiting_peer_ack_of_old_version(self):
        self.seed_amendment()
        first, second = self.assert_serialized_requests(
            ("business", "propose", self.proposal(2)),
            ("creator", "ack", {"version": 2}),
        )
        self.assertEqual(first[0], 201)
        self.assertEqual(second[0], 400)
        self.pending.refresh_from_db()
        self.assertIsNone(self.pending.creator_approved_at)
        effective, pending = self.effective_and_pending()
        self.assertEqual(effective["version"], 1)
        self.assertEqual(pending["version"], 3)
        self.assertFalse(pending["business_approved"])
        self.assertFalse(pending["creator_approved"])
        self.assertEqual(Message.objects.filter(offer=self.offer).count(), 1)

    def test_peer_ack_commits_first_keeps_new_amendment_pending(self):
        self.seed_amendment()
        first, second = self.assert_serialized_requests(
            ("creator", "ack", {"version": 2}),
            ("business", "propose", self.proposal(2)),
        )
        self.assertEqual(first[0], 200)
        self.assertEqual(second[0], 201)
        self.pending.refresh_from_db()
        self.assertTrue(self.pending.confirmed)
        effective, pending = self.effective_and_pending()
        self.assertEqual(effective["version"], 2)
        self.assertEqual(pending["version"], 3)
        self.assertFalse(pending["business_approved"])
        self.assertFalse(pending["creator_approved"])
        # 확인 이력 두 건과 새 제안 한 건만 생성한다.
        self.assertEqual(Message.objects.filter(offer=self.offer).count(), 3)
