"""성능 개선이 현재 작업·이력·권한·잠금 경계를 보존하는지 검사한다."""

from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection, transaction
from django.test import TestCase, TransactionTestCase
from django.test.utils import CaptureQueriesContext

from . import rooms
from .models import Brief, InquiryThread, Message, ReviewComment, RoomReadCursor, Submission
from .tests_rooms import RoomTests
from .tests_workspace import WorkspaceTests
from .workspace_api import queries, total_unread


class WorkspaceAggregateTests(TestCase):
    setUp = WorkspaceTests.setUp
    add_offer = WorkspaceTests.add_offer

    def test_unread_total_matches_scoped_room_counts_and_filters(self):
        offer = self.offers[0]
        inquiry = InquiryThread.objects.create(advertiser=self.entry, channel=offer.channel)
        Message.objects.create(inquiry=inquiry, author=None, side="operator", text="진행")
        Message.objects.create(inquiry=inquiry, author=self.buser, side="business", text="보냄")
        Message.objects.create(offer=offer, author=self.buser, side="business", text="보냄")
        cursor = RoomReadCursor.objects.create(offer=offer, user=self.buser, last_read_id=0)
        for user, side in ((self.buser, "business"), (self.cuser, "creator")):
            for params in ({}, {"unread": "1"}, {"mine": "1"}, {"q": "목록"}):
                for parent, query in zip(("offer", "inquiry"), queries(user, side, params)):
                    expected = sum(query.values_list("_unread", flat=True))
                    with CaptureQueriesContext(connection) as captured:
                        self.assertEqual(total_unread(query, user, parent), expected)
                    self.assertEqual(len(captured), 1)
        cursor.last_read_id = offer.messages.order_by("-id").first().pk
        cursor.save()
        offers, _ = queries(self.buser, "business", {})
        self.assertEqual(total_unread(offers, self.buser, "offer"), 0)
        offer.share_consented_at = None
        offer.save()
        offers, _ = queries(self.buser, "business", {})
        self.assertEqual(total_unread(offers, self.buser, "offer"), 0)


class RoomContextTests(TestCase):
    setUp = RoomTests.setUp
    room = RoomTests.room

    def test_pages_keep_latest_work_and_all_old_records_accessible(self):
        briefs = Brief.objects.bulk_create(
            [Brief(offer=self.offer, version=i, created_by_side="business") for i in range(1, 66)]
        )
        plan = Submission.objects.create(
            offer=self.offer, kind="PLAN", version=1, status="APPROVED"
        )
        drafts = Submission.objects.bulk_create(
            [
                Submission(offer=self.offer, kind="DRAFT", version=i, status="CHANGES_REQUESTED")
                for i in range(1, 66)
            ]
        )
        path = f"/api/business/offers/{self.offer.pk}/room/"
        data = self.brand.get(path, {"history": "paged"}).json()["room"]
        self.assertEqual(data["brief"]["id"], briefs[-1].pk)
        self.assertEqual(len(data["briefs"]), rooms.ROOM_CONTEXT_PAGE_SIZE)
        self.assertLessEqual(len(data["submissions"]), rooms.ROOM_CONTEXT_PAGE_SIZE + 2)
        self.assertIn(plan.pk, {row["id"] for row in data["submissions"]})
        seen_briefs = {row["id"] for row in data["briefs"]}
        seen_submissions = {row["id"] for row in data["submissions"]}
        history = data["history"]
        while history["brief_before"] or history["submission_before"]:
            page = self.brand.get(
                path,
                {
                    "context_only": "1",
                    "brief_before": history["brief_before"] or 0,
                    "submission_before": history["submission_before"] or 0,
                },
            ).json()["context"]
            self.assertLessEqual(len(page["briefs"]), rooms.ROOM_CONTEXT_PAGE_SIZE)
            self.assertLessEqual(len(page["submissions"]), rooms.ROOM_CONTEXT_PAGE_SIZE)
            seen_briefs.update(row["id"] for row in page["briefs"])
            seen_submissions.update(row["id"] for row in page["submissions"])
            history = page["history"]
        self.assertEqual(seen_briefs, {row.pk for row in briefs})
        self.assertEqual(seen_submissions, {plan.pk, *(row.pk for row in drafts)})
        old = self.brand.get(
            path, {"context_only": "1", "brief_id": briefs[0].pk, "submission_id": drafts[0].pk}
        ).json()["context"]
        self.assertEqual([row["id"] for row in old["briefs"]], [briefs[0].pk])
        self.assertEqual([row["id"] for row in old["submissions"]], [drafts[0].pk])
        legacy = self.brand.get(path).json()["room"]
        self.assertEqual(len(legacy["briefs"]), 65)
        self.assertEqual(len(legacy["submissions"]), 66)

    def test_context_rechecks_permissions_and_scopes_record_ids(self):
        other = Brief.objects.create(offer=self.offer, version=1, created_by_side="business")
        path = f"/api/business/offers/{self.offer.pk}/room/"
        self.assertEqual(
            self.brand.get(path, {"context_only": "1", "brief_id": other.pk + 100}).json()[
                "context"
            ]["briefs"],
            [],
        )
        self.offer.share_consented_at = None
        self.offer.save()
        self.assertEqual(
            self.brand.get(path, {"context_only": "1", "brief_id": other.pk}).status_code, 404
        )
        self.assertEqual(
            self.creator.get(
                f"/api/matching/offers/{self.offer.pk}/room/",
                {"context_only": "1", "brief_id": other.pk},
            ).status_code,
            200,
        )

    def test_resolving_old_comment_returns_updated_submission_in_paged_response(self):
        submissions = Submission.objects.bulk_create(
            [
                Submission(offer=self.offer, kind="DRAFT", version=i, status="CHANGES_REQUESTED")
                for i in range(1, 26)
            ]
        )
        comment = ReviewComment.objects.create(submission=submissions[0], text="과거 수정 요청")
        initial = self.room(self.creator, business=False, history="paged").json()["room"]
        self.assertNotIn(submissions[0].pk, {item["id"] for item in initial["submissions"]})
        for resolved in (True, False):
            response = self.creator.post(
                f"/api/matching/offers/{self.offer.pk}/room/progress/",
                {
                    "action": "resolve_comment",
                    "comment_id": comment.pk,
                    "resolved": resolved,
                    "history": "paged",
                },
                content_type="application/json",
            )
            self.assertEqual(response.status_code, 200, response.content)
            row = next(
                item
                for item in response.json()["room"]["submissions"]
                if item["id"] == submissions[0].pk
            )
            self.assertEqual(row["comments"][0]["resolved"], resolved)
            self.assertLessEqual(
                len(response.json()["room"]["submissions"]), rooms.ROOM_CONTEXT_PAGE_SIZE + 1
            )

    def test_current_message_card_includes_old_target(self):
        briefs = Brief.objects.bulk_create(
            [Brief(offer=self.offer, version=i, created_by_side="business") for i in range(1, 26)]
        )
        Message.objects.create(
            offer=self.offer,
            kind="CARD",
            side="business",
            text="과거 가이드",
            payload={"brief_id": briefs[0].pk},
        )
        data = self.room(self.brand, history="paged").json()["room"]
        self.assertIn(briefs[0].pk, {row["id"] for row in data["briefs"]})


class FilePreparationTests(TransactionTestCase):
    def setUp(self):
        with transaction.atomic():
            RoomTests.setUp(self)

    def test_file_read_happens_before_room_transaction(self):
        original = rooms.prepare_file
        observed = []

        def prepare(upload):
            observed.append(connection.in_atomic_block)
            return original(upload)

        with patch.object(rooms, "prepare_file", side_effect=prepare):
            response = self.brand.post(
                f"/api/business/offers/{self.offer.pk}/room/files/",
                {"file": SimpleUploadedFile("note.txt", b"test")},
            )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(observed, [False])
        self.assertEqual(bytes(self.offer.files.get().content), b"test")

    def test_invalid_file_does_not_lock_room(self):
        with CaptureQueriesContext(connection) as captured:
            response = self.brand.post(
                f"/api/business/offers/{self.offer.pk}/room/files/",
                {"file": SimpleUploadedFile("note.exe", b"test")},
            )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(any("FOR UPDATE" in row["sql"] for row in captured))
        self.assertFalse(self.offer.files.exists())
