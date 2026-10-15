import json
from datetime import timedelta
from unittest.mock import patch

from django.core.serializers.json import DjangoJSONEncoder
from django.db import connection
from django.db.models import F
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from . import tests_perf
from .models import (
    Brief,
    ChatArchive,
    ChatPin,
    InquiryThread,
    MatchOffer,
    Message,
    Publication,
    RoomReadCursor,
    SchedulePlan,
    Settlement,
    Submission,
)
from .workspace import offer_next_action, schedule_state
from .workspace_api import queries as workspace_queries


class WorkspaceTests(tests_perf.ListQueryBudgetTests):
    def test_tab_counts_arrive_without_hydrating_rows_for_both_roles(self):
        offer = self.offers[0]
        for client, prefix, user, side, status in (
            (self.creator_client, "matching", self.cuser, "creator", "SENT"),
            (self.business_client, "business", self.buser, "business", "APPLIED"),
        ):
            MatchOffer.objects.filter(pk=offer.pk).update(status=status)
            ChatArchive.objects.create(offer=offer, user=user, surface=side)
            with (
                patch(
                    "matching.workspace_api.summaries", side_effect=AssertionError("row hydration")
                ),
                patch(
                    "matching.workspace_api.total_unread",
                    side_effect=AssertionError("message read"),
                ),
            ):
                response = client.get(
                    f"/api/{prefix}/workspace/?view=overview&counts_only=1&tab_counts=1&attention=mine&queue=1"
                )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["tab_counts"], {"mine": 1, "archived": 1})
            self.assertEqual(response.json()["counts"]["queue"], 1)
            self.assertNotIn("groups", response.json())
            archive = client.get(
                f"/api/{prefix}/workspace/?view=overview&counts_only=1&tab_counts=1&archived=1&queue=1"
            )
            self.assertEqual(archive.json()["tab_counts"], response.json()["tab_counts"])
            ChatArchive.objects.filter(offer=offer, user=user).delete()

    def test_personal_hidden_tasks_remain_in_home_for_both_sides(self):
        offer = self.offers[0]
        for client, prefix, user, side, status in (
            (self.creator_client, "matching", self.cuser, "creator", "SENT"),
            (self.business_client, "business", self.buser, "business", "APPLIED"),
        ):
            MatchOffer.objects.filter(pk=offer.pk).update(status=status)
            ChatArchive.objects.create(offer=offer, user=user, surface=side)
            thread = f"offer:{offer.pk}"
            sidebar = client.get(f"/api/{prefix}/workspace/?view=sidebar&queue=1").json()
            self.assertNotIn(thread, [r["id"] for r in sidebar["groups"]["queue"]["items"]])
            home = client.get(
                f"/api/{prefix}/workspace/?view=overview&attention=mine&queue=1"
            ).json()
            self.assertIn(thread, [r["id"] for r in home["groups"]["queue"]["items"]])
            archive = client.get(
                f"/api/{prefix}/workspace/?view=overview&archived=1&queue=1"
            ).json()
            self.assertIn(thread, [r["id"] for r in archive["groups"]["queue"]["items"]])
            ChatArchive.objects.filter(offer=offer, user=user).delete()

    def test_recent_sidebar_queue_includes_pinned_history_without_duplicates(self):
        for index in range(1, 6):
            self.add_offer(index)
        MatchOffer.objects.filter(pk=self.offers[1].pk).update(status="WITHDRAWN")
        ChatPin.objects.create(user=self.cuser, offer=self.offers[0])
        path = "/api/matching/workspace/?view=sidebar&queue=1&limit=2"
        ids = []
        cursor = None
        while True:
            page = self.creator_client.get(
                path + ("&group=queue&cursor=" + cursor if cursor else "")
            ).json()
            ids.extend(row["id"] for row in page["groups"]["queue"]["items"])
            cursor = page["groups"]["queue"]["next_cursor"]
            if not cursor:
                break
        self.assertEqual(len(ids), 6)
        self.assertEqual(len(set(ids)), 6)
        self.assertIn(f"offer:{self.offers[1].pk}", ids)

    def test_attention_waiting_scopes_actor_inquiry_and_cursor(self):
        offer = self.offers[0]
        MatchOffer.objects.filter(pk=offer.pk).update(status="APPLIED")
        inquiry = InquiryThread.objects.create(advertiser=self.entry, channel=offer.channel)
        Message.objects.create(inquiry=inquiry, author=self.cuser, side="creator", text="질문")
        Message.objects.create(inquiry=inquiry, side="operator", kind="SYSTEM", text="안내")
        creator = self.creator_client.get("/api/matching/workspace/?attention=waiting").json()
        self.assertEqual(creator["counts"]["before"], 2)
        self.assertEqual(creator["attention_counts"]["waiting"], 2)
        business = self.business_client.get("/api/business/workspace/?attention=waiting").json()
        self.assertEqual(sum(business["counts"].values()), 0)
        Message.objects.create(inquiry=inquiry, author=self.buser, side="business", text="답변")
        self.assertEqual(
            self.creator_client.get("/api/matching/workspace/?attention=waiting").json()["counts"][
                "before"
            ],
            1,
        )
        inquiry.status = "CLOSED"
        inquiry.save()
        mine = self.creator_client.get("/api/matching/workspace/?attention=mine").json()
        self.assertEqual(sum(mine["counts"].values()), 0)
        self.assertEqual(
            self.creator_client.get("/api/matching/workspace/?attention=unknown").status_code, 400
        )

    def test_attention_pagination_and_counts_are_filter_bound(self):
        for index in range(1, 6):
            self.add_offer(index)
        MatchOffer.objects.filter(pk__in=[o.pk for o in self.offers]).update(status="APPLIED")
        path = "/api/matching/workspace/?attention=waiting&group=before&limit=2"
        first = self.creator_client.get(path).json()
        self.assertEqual(first["counts"]["before"], 6)
        cursor = first["groups"]["before"]["next_cursor"]
        second = self.creator_client.get(path + "&cursor=" + cursor).json()
        a = {row["id"] for row in first["groups"]["before"]["items"]}
        b = {row["id"] for row in second["groups"]["before"]["items"]}
        self.assertFalse(a & b)
        self.assertEqual(
            self.creator_client.get(
                path.replace("waiting", "unread") + "&cursor=" + cursor
            ).status_code,
            400,
        )

    def test_queue_merges_groups_with_pins_and_scoped_pagination(self):
        for index in range(1, 6):
            self.add_offer(index)
        MatchOffer.objects.filter(pk=self.offers[0].pk).update(status="APPLIED")
        MatchOffer.objects.filter(pk=self.offers[1].pk).update(status="WITHDRAWN")
        ChatPin.objects.create(user=self.cuser, offer=self.offers[0])
        path = "/api/matching/workspace/?queue=1&limit=2"
        first = self.creator_client.get(path).json()
        self.assertEqual(first["counts"]["queue"], 6)
        self.assertEqual(first["groups"]["queue"]["items"][0]["id"], f"offer:{self.offers[0].pk}")
        found = [row["id"] for row in first["groups"]["queue"]["items"]]
        cursor = first["groups"]["queue"]["next_cursor"]
        while cursor:
            page = self.creator_client.get(path + "&group=queue&cursor=" + cursor).json()
            found.extend(row["id"] for row in page["groups"]["queue"]["items"])
            cursor = page["groups"]["queue"]["next_cursor"]
        self.assertEqual(len(found), 6)
        self.assertEqual(len(set(found)), 6)
        history = self.creator_client.get(path + "&group=history").json()
        self.assertEqual(len(history["groups"]["history"]["items"]), 1)
        self.assertEqual(history["groups"]["history"]["items"][0]["section"], "history")

    def test_submission_action_metadata_identifies_kind_and_due(self):
        offer = self.offers[0]
        Brief.objects.create(offer=offer, version=1, acknowledged_at=timezone.now())
        due = timezone.now() + timedelta(days=2)
        result = offer_next_action(offer, "creator", {"draft_due_at": due})
        self.assertEqual(result["key"], "submit_work")
        self.assertEqual(result["submission_kind"], "DRAFT")
        self.assertEqual(result["due_label"], "초안 제출 기한")
        result = offer_next_action(offer, "creator", {"plan_due_at": due})
        self.assertEqual(result["key"], "submit_work")
        self.assertEqual(result["submission_kind"], "PLAN")
        self.assertEqual(result["due_label"], "기획안 제출 기한")
        result = offer_next_action(offer, "creator", {"plan_review_due_at": due})
        self.assertEqual(result["submission_kind"], "PLAN")
        Submission.objects.create(offer=offer, kind="PLAN", version=1, status="APPROVED")
        result = offer_next_action(offer, "creator", {"draft_due_at": due})
        self.assertEqual(result["submission_kind"], "DRAFT")
        self.assertEqual(result["due_label"], "초안 제출 기한")

    def test_broad_groups_require_confirmed_terms_even_after_text(self):
        offer = self.offers[0]
        Message.objects.create(
            offer=offer, author=self.cuser, side="creator", text="조건을 이야기하고 있습니다."
        )
        for status in ("APPLIED", "SENT", "COUNTER", "INTERESTED", "SELECTED", "CONFIRMED"):
            offer.status = status
            offer.save(update_fields=["status"])
            offers, _ = workspace_queries(self.cuser, "creator", {})
            expected = "active" if status == "CONFIRMED" else "before"
            self.assertEqual(offers.get(pk=offer.pk)._group, expected)
            offer.refresh_from_db()
            self.assertEqual(offer.status, status)
        offer.closed_at = timezone.now()
        offer.save(update_fields=["closed_at"])
        offers, _ = workspace_queries(self.cuser, "creator", {})
        self.assertEqual(offers.get(pk=offer.pk)._group, "history")

    def test_open_replied_inquiry_stays_before_and_closed_goes_to_history(self):
        inquiry = InquiryThread.objects.create(
            advertiser=self.entry,
            channel=self.offers[0].channel,
            status="OPEN",
            ppl_type="PLANNED",
            replied_at=timezone.now(),
        )
        _, inquiries = workspace_queries(self.cuser, "creator", {})
        self.assertEqual(inquiries.get(pk=inquiry.pk)._group, "before")
        inquiry.status = "CLOSED"
        inquiry.save(update_fields=["status"])
        _, inquiries = workspace_queries(self.cuser, "creator", {})
        self.assertEqual(inquiries.get(pk=inquiry.pk)._group, "history")

    def test_before_mixed_offer_inquiry_pagination_keeps_counts_and_unique_rows(self):
        for index in range(1, 11):
            self.add_offer(index)
            offer = self.offers[-1]
            offer.status = "APPLIED"
            offer.save(update_fields=["status"])
            InquiryThread.objects.create(
                advertiser=self.entry, channel=offer.channel, status="OPEN"
            )
        path = "/api/matching/workspace/?group=before&limit=7"
        first_response = self.creator_client.get(path)
        self.assertEqual(first_response.status_code, 200)
        first = first_response.json()["groups"]["before"]
        self.assertEqual(first["count"], 20)
        self.assertEqual(len(first["items"]), 7)
        second_response = self.creator_client.get(path + "&cursor=" + first["next_cursor"])
        self.assertEqual(second_response.status_code, 200)
        second = second_response.json()["groups"]["before"]
        self.assertEqual(second["count"], 20)
        self.assertFalse(
            {row["id"] for row in first["items"]} & {row["id"] for row in second["items"]}
        )
        self.assertTrue(all(row["section"] == "before" for row in first["items"] + second["items"]))
        third_response = self.creator_client.get(path + "&cursor=" + second["next_cursor"])
        self.assertEqual(third_response.status_code, 200)
        third = third_response.json()["groups"]["before"]
        rows = first["items"] + second["items"] + third["items"]
        self.assertEqual(len(rows), 20)
        self.assertEqual(len({row["id"] for row in rows}), 20)
        self.assertFalse(third["next_cursor"])
        self.assertTrue(all(row["section"] == "before" for row in rows))

    def test_unconfirmed_messages_and_replies_stay_before_confirmation(self):
        offer = self.offers[0]
        for status in ("SENT", "INTERESTED", "SELECTED"):
            MatchOffer.objects.filter(pk=offer.pk).update(status=status, source="BUSINESS_SOURCED")
            page = self.page()
            self.assertEqual(page["counts"]["active"], 0)
            self.assertEqual(page["groups"]["before"]["items"][0]["id"], f"offer:{offer.pk}")
        inquiry = InquiryThread.objects.create(
            advertiser=self.entry, channel=offer.channel, ppl_type="PLANNED"
        )
        Message.objects.create(inquiry=inquiry, author=self.buser, side="business", text="첫 문의")
        self.assertEqual(self.page()["counts"]["before"], 2)
        inquiry.replied_at = timezone.now()
        inquiry.save()
        self.assertEqual(self.page()["counts"]["before"], 2)
        MatchOffer.objects.filter(pk=offer.pk).update(status="CONFIRMED")
        self.assertEqual(self.page()["counts"]["active"], 1)

    def test_legacy_terminal_rows_use_same_query_object_and_history_labels(self):
        from .collaboration_state import history_label, offer_group, offer_group_expression

        offer = self.offers[0]
        now = timezone.now()
        for status, progress, closed_at, expires_at in (
            ("DECLINED", "NONE", None, None),
            ("WITHDRAWN", "NONE", None, None),
            ("EXPIRED", "NONE", None, None),
            ("SENT", "NONE", None, now - timedelta(seconds=1)),
            ("CONFIRMED", "LIVE", now, None),
            ("CONFIRMED", "SETTLED", None, None),
        ):
            with self.subTest(status=status, progress=progress):
                MatchOffer.objects.filter(pk=offer.pk).update(
                    status=status,
                    source="BUSINESS_SOURCED",
                    progress=progress,
                    closed_at=closed_at,
                    expires_at=expires_at,
                )
                offer.refresh_from_db()
                query_group = (
                    MatchOffer.objects.filter(pk=offer.pk)
                    .annotate(group=offer_group_expression(now))
                    .values_list("group", flat=True)
                    .get()
                )
                self.assertEqual(query_group, offer_group(offer, now))
                page = self.page()
                self.assertEqual(page["counts"]["active"], 0)
                row = page["groups"]["history"]["items"][0]
                self.assertEqual(row["stage"], history_label(offer))
                self.assertEqual(row["status"], status)
                self.assertEqual(
                    self.page(suffix="?q=" + history_label(offer))["counts"]["history"], 1
                )
                self.assert_action_parity()

    @override_settings(ADVERTISER_MONETIZATION_ENABLED=True)
    def test_incremental_room_exposes_current_metric_permission(self):
        from billing.models import ChannelAccess, Wallet

        offer = self.offers[0]
        Publication.objects.create(
            offer=offer, url="https://youtu.be/ABCDEFGHIJK", metrics={"views": 1234}
        )
        wallet = Wallet.objects.create(business=self.business)
        access = ChannelAccess.objects.create(
            wallet=wallet, channel=offer.channel, expires_at=timezone.now() + timedelta(hours=1)
        )
        path = f"/api/business/offers/{offer.pk}/room/"
        full = self.business_client.get(path).json()["room"]
        self.assertEqual(full["publication"]["metrics"], {"views": 1234})
        self.assertEqual(full["metrics_access"]["state"], "ACTIVE")
        access.expires_at = timezone.now() - timedelta(seconds=1)
        access.save()
        partial = self.business_client.get(path + "?include_context=0&after=1").json()["room"]
        self.assertEqual(partial["metrics_access"]["state"], "EXPIRED")
        self.assertNotIn("publication", partial)
        self.assertEqual(
            self.business_client.get(path).json()["room"]["publication"]["metrics"], {}
        )
        creator = self.creator_client.get(
            f"/api/matching/offers/{offer.pk}/room/?include_context=0"
        ).json()["room"]
        self.assertEqual(creator["metrics_access"]["state"], "FREE")

    @override_settings(
        SESSION_ENGINE="django.contrib.sessions.backends.cached_db",
        CACHES={
            "default": {
                "BACKEND": "django_redis.cache.RedisCache",
                "LOCATION": "redis://127.0.0.1:9/0",
                "OPTIONS": {
                    "IGNORE_EXCEPTIONS": True,
                    "SOCKET_CONNECT_TIMEOUT": 0.01,
                    "SOCKET_TIMEOUT": 0.01,
                },
            }
        },
    )
    def test_redis_failure_keeps_db_session_and_rechecks_permissions(self):
        self.business_client.force_login(self.buser)
        self.business_client.cookies["porturun_business_session"] = self.business_client.cookies[
            "porturun_influencer_session"
        ].value
        self.assertEqual(self.page()["counts"]["active"], 1)
        self.buser.is_active = False
        self.buser.save(update_fields=["is_active"])
        self.assertEqual(self.business_client.get("/api/business/workspace/").status_code, 401)

    def test_linked_inquiry_does_not_duplicate_offer_summary(self):
        offer = self.offers[0]
        InquiryThread.objects.create(
            advertiser=self.entry,
            channel=offer.channel,
            status="LINKED",
            ppl_type="PLANNED",
            offer=offer,
        )
        page = self.page()
        self.assertEqual(page["counts"]["active"], 1)
        self.assertEqual(
            [item["id"] for item in page["groups"]["active"]["items"]], [f"offer:{offer.pk}"]
        )

    def test_existing_directory_does_not_lock_account(self):
        from .directory_services import ensure_business_advertiser

        with patch.object(
            type(self.business).objects,
            "select_for_update",
            side_effect=AssertionError("기존 계정 잠금"),
        ):
            self.assertEqual(ensure_business_advertiser(self.business).pk, self.entry.pk)

    def page(self, client=None, suffix=""):
        response = (client or self.business_client).get("/api/business/workspace/" + suffix)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def test_summary_reads_no_message_objects_with_large_history(self):
        offer = self.offers[0]
        Message.objects.bulk_create(
            [
                Message(offer=offer, author=self.cuser, side="creator", text="지난 메시지")
                for _ in range(5000)
            ]
        )
        with patch.object(
            Message, "from_db", side_effect=AssertionError("과거 메시지 객체를 읽음")
        ):
            with CaptureQueriesContext(connection) as queries:
                data = self.page()
        row = data["groups"]["active"]["items"][0]
        self.assertEqual(row["unread"], 5001)
        self.assertEqual(row["last_text"], "지난 메시지")
        self.assertNotIn("reports", row)
        self.assertNotIn("offer", row)
        self.assertLess(len(queries), 24)

    def test_page_search_pins_and_cursor_scope(self):
        for index in range(1, 25):
            self.add_offer(index)
        first = self.page(suffix="?group=active&limit=7")
        page = first["groups"]["active"]
        self.assertEqual(page["count"], 25)
        self.assertEqual(len(page["items"]), 7)
        second = self.page(suffix="?group=active&limit=7&cursor=" + page["next_cursor"])["groups"][
            "active"
        ]
        self.assertFalse({r["id"] for r in page["items"]} & {r["id"] for r in second["items"]})
        wrong = self.business_client.get(
            "/api/business/workspace/?group=history&cursor=" + page["next_cursor"]
        )
        self.assertEqual(wrong.status_code, 400)
        target = self.offers[0]
        ChatPin.objects.create(user=self.buser, offer=target)
        sidebar = self.page(suffix="?view=sidebar")
        self.assertEqual(sidebar["counts"]["pinned"], 1)
        self.assertEqual(sidebar["counts"]["active"], 24)
        self.assertNotIn("history", sidebar["groups"])
        found = self.page(suffix="?q=" + "목록 채널 0")
        self.assertEqual(found["counts"]["active"], 1)

    def test_individual_and_counts_only_are_light_and_authorized(self):
        ref = "offer:" + str(self.offers[0].pk)
        self.assertEqual(self.page(suffix="?thread=" + ref)["items"][0]["id"], ref)
        counts = self.page(suffix="?counts_only=1")
        self.assertNotIn("groups", counts)
        self.assertEqual(counts["unread"], 1)
        full = self.page(suffix="?attention_counts=1&queue=1")
        early = self.page(suffix="?counts_only=1&attention_counts=1&queue=1")
        self.assertEqual(early["attention_counts"], full["attention_counts"])
        self.assertEqual(early["counts"], full["counts"])
        self.assertEqual(self.business_client.get("/api/matching/workspace/").status_code, 404)
        self.assertIn(
            "db;dur=", self.business_client.get("/api/business/workspace/")["Server-Timing"]
        )

    def test_detail_uses_scalar_message_summary(self):
        offer = self.offers[0]
        with patch.object(Message, "from_db", side_effect=AssertionError("전체 메시지 적재")):
            response = self.business_client.get(f"/api/business/offers/{offer.pk}/")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["offer"]["room"]["unread"], 1)

    def assert_action_parity(self):
        for side, user, client, prefix in [
            ("business", self.buser, self.business_client, "business"),
            ("creator", self.cuser, self.creator_client, "matching"),
        ]:
            offer = MatchOffer.objects.select_related(
                "advertiser", "publication", "settlement"
            ).get(pk=self.offers[0].pk)
            expected = offer_next_action(offer, side, *schedule_state(offer, side))
            query, _ = workspace_queries(user, side, {})
            sql = query.annotate(actor=F("_actor"), label=F("_action_label")).get(pk=offer.pk)
            self.assertEqual((sql.actor, sql.label), (expected["actor"], expected["label"]))
            response = client.get(f"/api/{prefix}/workspace/", {"thread": f"offer:{offer.pk}"})
            self.assertEqual(response.status_code, 200, response.content)
            self.assertEqual(
                response.json()["items"][0]["next_action"],
                json.loads(json.dumps(expected, cls=DjangoJSONEncoder)),
            )
            mine = client.get(f"/api/{prefix}/workspace/?mine=1").json()
            actual = [item["id"] for page in mine["groups"].values() for item in page["items"]]
            self.assertEqual(
                f"offer:{offer.pk}" in actual, expected["actor"] == side and not offer.closed_at
            )

    def test_actor_filter_matches_every_workflow_step(self):
        offer = self.offers[0]
        for status in ["APPLIED", "SENT", "COUNTER", "INTERESTED", "SELECTED"]:
            with self.subTest(status=status):
                MatchOffer.objects.filter(pk=offer.pk).update(
                    status=status,
                    source="BUSINESS_SOURCED"
                    if status in ["SENT", "COUNTER"]
                    else "CREATOR_PITCHED",
                )
                self.assert_action_parity()
        MatchOffer.objects.filter(pk=offer.pk).update(
            final_terms="확정 조건", terms_version=1, business_approved_version=1
        )
        self.assert_action_parity()
        MatchOffer.objects.filter(pk=offer.pk).update(creator_approved_version=1)
        self.assert_action_parity()
        MatchOffer.objects.filter(pk=offer.pk).update(status="CONFIRMED")
        self.assert_action_parity()
        plan = SchedulePlan.objects.create(
            offer=offer, version=1, brief_due_at=timezone.now() + timedelta(days=1)
        )
        self.assert_action_parity()
        plan.business_approved_at = timezone.now()
        plan.save()
        self.assert_action_parity()
        plan.creator_approved_at = timezone.now()
        plan.save()
        self.assert_action_parity()
        brief = Brief.objects.create(offer=offer, version=1, created_by_side="business")
        awaiting_ack = offer_next_action(
            MatchOffer.objects.get(pk=offer.pk), "creator", *schedule_state(offer, "creator")
        )
        self.assertEqual(awaiting_ack["key"], "acknowledge_brief")
        self.assertIsNone(awaiting_ack["due_at"])
        self.assert_action_parity()
        brief.acknowledged_at = timezone.now()
        brief.save()
        self.assert_action_parity()
        for kind in ["PLAN", "DRAFT"]:
            submission = Submission.objects.create(offer=offer, kind=kind, version=1)
            self.assert_action_parity()
            submission.status = "CHANGES_REQUESTED"
            submission.save()
            self.assert_action_parity()
            submission.status = "APPROVED"
            submission.save()
            self.assert_action_parity()
        publication = Publication.objects.create(offer=offer, url="https://youtu.be/ABCDEFGHIJK")
        self.assert_action_parity()
        publication.confirmed_at = timezone.now()
        publication.save()
        self.assert_action_parity()
        settlement = Settlement.objects.create(offer=offer, status="PAID")
        self.assert_action_parity()
        settlement.status = "CONFIRMED"
        settlement.save()
        self.assert_action_parity()
        MatchOffer.objects.filter(pk=offer.pk).update(closed_at=timezone.now())
        self.assert_action_parity()

    def test_optional_plan_allows_draft_review_and_publication_actions(self):
        offer = self.offers[0]
        Brief.objects.create(offer=offer, version=1, acknowledged_at=timezone.now())
        self.assertEqual(offer_next_action(offer, "creator")["submission_kind"], "DRAFT")
        self.assert_action_parity()
        draft = Submission.objects.create(offer=offer, kind="DRAFT", version=1)
        self.assertEqual(offer_next_action(offer, "business")["label"], "초안 검수")
        self.assert_action_parity()
        draft.status = "CHANGES_REQUESTED"
        draft.save()
        self.assertEqual(offer_next_action(offer, "creator")["submission_kind"], "DRAFT")
        self.assert_action_parity()
        draft.status = "APPROVED"
        draft.save()
        self.assertEqual(offer_next_action(offer, "creator")["key"], "report_live")
        self.assert_action_parity()

    def test_existing_optional_plan_keeps_review_and_revision_actions(self):
        offer = self.offers[0]
        Brief.objects.create(offer=offer, version=1, acknowledged_at=timezone.now())
        plan = Submission.objects.create(offer=offer, kind="PLAN", version=1)
        Submission.objects.create(offer=offer, kind="DRAFT", version=1)
        self.assertEqual(offer_next_action(offer, "business")["label"], "기획안 검수")
        self.assert_action_parity()
        plan.status = "CHANGES_REQUESTED"
        plan.save()
        self.assertEqual(offer_next_action(offer, "creator")["submission_kind"], "PLAN")
        self.assert_action_parity()
        plan.status = "APPROVED"
        plan.save()
        self.assertEqual(offer_next_action(offer, "business")["label"], "초안 검수")
        self.assert_action_parity()

    def test_plan_is_required_only_by_latest_confirmed_schedule(self):
        offer = self.offers[0]
        Brief.objects.create(offer=offer, version=1, acknowledged_at=timezone.now())
        now = timezone.now()
        schedule = SchedulePlan.objects.create(
            offer=offer,
            version=1,
            plan_review_due_at=now + timedelta(days=2),
            business_approved_at=now,
            creator_approved_at=now,
        )
        result = offer_next_action(offer, "creator", *schedule_state(offer, "creator"))
        self.assertEqual(result["submission_kind"], "PLAN")
        self.assert_action_parity()
        schedule.plan_review_due_at = None
        schedule.plan_due_at = now + timedelta(days=1)
        schedule.save()
        self.assert_action_parity()
        replacement = SchedulePlan.objects.create(
            offer=offer, version=2, draft_due_at=now + timedelta(days=3)
        )
        result = offer_next_action(offer, "creator", *schedule_state(offer, "creator"))
        self.assertEqual(result["key"], "approve_schedule")
        self.assert_action_parity()
        replacement.business_approved_at = replacement.creator_approved_at = now
        replacement.save()
        result = offer_next_action(offer, "creator", *schedule_state(offer, "creator"))
        self.assertEqual(result["submission_kind"], "DRAFT")
        self.assert_action_parity()

    def test_tie_pagination_covers_both_kinds_and_searches_unloaded_history(self):
        offer = self.offers[0]
        at = timezone.now()
        Message.objects.all().delete()
        MatchOffer.objects.filter(pk=offer.pk).update(updated_at=at, closed_at=at)
        inquiries = InquiryThread.objects.bulk_create(
            [
                InquiryThread(
                    advertiser=self.entry,
                    channel=offer.channel,
                    status="CLOSED",
                    ppl_type="PLANNED",
                )
                for _ in range(25)
            ]
        )
        InquiryThread.objects.filter(pk__in=[row.pk for row in inquiries]).update(updated_at=at)
        seen = []
        cursor = ""
        for _ in range(8):
            page = self.page(
                suffix="?group=history&limit=5" + ("&cursor=" + cursor if cursor else "")
            )["groups"]["history"]
            seen.extend(row["id"] for row in page["items"])
            cursor = page["next_cursor"]
            if not cursor:
                break
        self.assertEqual(len(set(seen)), 26)
        self.assertEqual(len(seen), 26)
        found = self.page(suffix="?view=sidebar&q=문의 종료")
        self.assertEqual(found["counts"]["history"], 25)
        self.assertIn("history", found["groups"])
        self.assertEqual(self.page(suffix="?q=중단")["counts"]["history"], 1)

    def test_read_cursor_and_authorization_recheck(self):
        offer = self.offers[0]
        message = Message.objects.get(offer=offer)
        RoomReadCursor.objects.create(offer=offer, user=self.buser, last_read_id=message.pk)
        self.assertEqual(self.page(suffix="?unread=1")["counts"]["active"], 0)
        offer.share_consented_at = None
        offer.save(update_fields=["share_consented_at"])
        self.assertEqual(self.page()["counts"]["active"], 0)
        self.assertEqual(
            self.business_client.get(f"/api/business/offers/{offer.pk}/").status_code, 404
        )
        self.assertEqual(
            self.business_client.get(
                "/api/business/workspace/", {"thread": f"offer:{offer.pk}"}
            ).status_code,
            404,
        )
        self.assertEqual(
            self.creator_client.get("/api/matching/workspace/").json()["counts"]["active"], 1
        )

    def test_incremental_room_omits_context_and_catches_up_without_gaps(self):
        offer = self.offers[0]
        partial = self.business_client.get(
            f"/api/business/offers/{offer.pk}/room/?include_context=0"
        ).json()
        self.assertIsNone(partial["offer"])
        self.assertNotIn("briefs", partial["room"])
        first = Message.objects.get(offer=offer).pk
        Message.objects.bulk_create(
            [
                Message(offer=offer, author=self.cuser, side="creator", text="증분")
                for _ in range(450)
            ]
        )
        cursor, received = first, []
        for _ in range(3):
            data = self.business_client.get(
                f"/api/business/offers/{offer.pk}/room/", {"after": cursor, "include_context": "0"}
            ).json()["room"]
            self.assertNotIn("briefs", data)
            self.assertNotIn("submissions", data)
            self.assertNotIn("publication", data)
            received.extend(row["id"] for row in data["messages"])
            cursor = data["last_id"]
            if not data["has_newer"]:
                break
        self.assertEqual(len(received), 450)
        self.assertEqual(len(set(received)), 450)
        self.assertIn(
            "submissions",
            self.business_client.get(f"/api/business/offers/{offer.pk}/room/").json()["room"],
        )
