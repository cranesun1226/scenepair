"""첫 문의, 협업 전환, 보호된 로고 업로드의 회귀 검사."""

import io
import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from django.conf import settings
from django.contrib.admin import AdminSite
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import close_old_connections, connection
from django.test import Client, RequestFactory, TestCase, TransactionTestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from PIL import Image

from accounts.operator_roles import OPERATIONS_MANAGER, OPERATIONS_VIEWER, sync_operator_roles
from compliance.test_factories import member
from creators.models import CreatorProfile

from .admin import BusinessLogoAdmin, InquiryThreadAdmin
from .models import (
    Block,
    BusinessLogo,
    ChatPin,
    InquiryThread,
    MatchOffer,
    Message,
    Notification,
    RoomFile,
    RoomReadCursor,
)
from .test_factories import advertiser_for
from .tests_discovery import PITCH_BODY, make_business, make_channel


@override_settings(MATCHING_EMAIL_ENABLED=False)
class InquiryTests(TestCase):
    def setUp(self):
        self.buser = get_user_model().objects.create_user(username="inquiry-business")
        self.cuser = get_user_model().objects.create_user(username="inquiry-creator")
        member(self.cuser)
        self.stranger = get_user_model().objects.create_user(username="inquiry-stranger")
        member(self.stranger)
        self.company = make_business(self.buser, "문의 광고주")
        make_business(self.stranger, "다른 광고주")
        CreatorProfile.objects.create(user=self.cuser, consented_at=timezone.now())
        self.channel = make_channel(
            self.cuser, "inquiry-test", "문의 채널", prices={"PLANNED": 500000, "SHORTS": 300000}
        )
        self.advertiser = advertiser_for(self.company)
        self.business = Client(HTTP_HOST="localhost:3200")
        self.business.force_login(self.buser)
        self.business.cookies["porturun_business_session"] = self.business.cookies[
            settings.SESSION_COOKIE_NAME
        ].value
        self.creator = Client(HTTP_HOST="localhost:3100")
        self.creator.force_login(self.cuser)
        self.other = Client(HTTP_HOST="localhost:3200")
        self.other.force_login(self.stranger)
        self.other.cookies["porturun_business_session"] = self.other.cookies[
            settings.SESSION_COOKIE_NAME
        ].value

    def post(self, client, path, data):
        return client.post("/api/" + path, json.dumps(data), content_type="application/json")

    def start(self, advertiser=False, creator=False, **extra):
        data = {
            "channel_id": str(self.channel.pk),
            "ppl_type": "PLANNED",
            "text": "함께 협업해 보고 싶습니다",
            "client_key": str(uuid.uuid4()),
            **extra,
        }
        if creator:
            data["advertiser_id"] = str(self.advertiser.pk)
        response = self.post(
            self.creator if creator else self.business,
            f"{'matching' if creator else 'business'}/inquiries/start/",
            data,
        )
        self.assertIn(response.status_code, [200, 201], response.content)
        return response.json(), data

    def test_inquiry_search_reply_archive_and_restore(self):
        sent, _ = self.start(text="문의 기록 https://example.com/inquiry")
        inquiry_id = sent["thread"]["id"]
        thread = f"inquiry:{inquiry_id}"
        target = sent["message"]["id"]
        result = self.post(
            self.creator,
            "matching/chat-records/",
            {"thread": thread, "operation": "search", "query": "문의 기록"},
        )
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["items"][0]["id"], target)
        reply = self.post(
            self.creator,
            f"matching/inquiries/{inquiry_id}/room/messages/",
            {"text": "문의 답장", "client_key": str(uuid.uuid4()), "reply_to": target},
        )
        self.assertEqual(reply.status_code, 201, reply.content)
        self.assertEqual(reply.json()["message"]["reply_to"]["id"], target)
        self.assertEqual(
            self.post(
                self.business, "business/chat-archive/", {"thread": thread, "archived": True}
            ).status_code,
            200,
        )
        self.assertEqual(
            self.post(
                self.business, f"business/inquiries/{inquiry_id}/room/close/", {}
            ).status_code,
            200,
        )
        self.assertEqual(
            self.post(
                self.business, "business/chat-archive/", {"thread": thread, "archived": True}
            ).status_code,
            200,
        )
        self.assertEqual(
            self.post(
                self.business, "business/chat-archive/", {"thread": thread, "archived": False}
            ).status_code,
            200,
        )
        self.assertEqual(
            self.post(
                self.creator,
                f"matching/inquiries/{inquiry_id}/room/messages/",
                {"text": "닫힌 문의", "client_key": str(uuid.uuid4())},
            ).status_code,
            400,
        )
        self.assertEqual(
            self.post(
                self.other,
                "business/chat-records/",
                {"thread": thread, "operation": "search", "query": "문의"},
            ).status_code,
            404,
        )

    def test_resolve_is_read_only_and_first_message_is_idempotent(self):
        counts = (
            InquiryThread.objects.count(),
            MatchOffer.objects.count(),
            Notification.objects.count(),
        )
        response = self.business.get(
            "/api/business/inquiries/resolve/",
            {"channel_id": str(self.channel.pk), "ppl_type": "SHORTS"},
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIsNone(response.json()["thread"])
        self.assertEqual(
            counts,
            (
                InquiryThread.objects.count(),
                MatchOffer.objects.count(),
                Notification.objects.count(),
            ),
        )
        sent, data = self.start()
        retried = self.post(self.business, "business/inquiries/start/", data)
        self.assertEqual(retried.status_code, 200)
        self.assertEqual(retried.json(), sent)
        self.assertEqual(InquiryThread.objects.count(), 1)
        self.assertEqual(Message.objects.count(), 1)
        self.assertEqual(MatchOffer.objects.count(), 0)
        self.assertEqual(
            self.business.get(
                "/api/business/inquiries/resolve/",
                {"channel_id": str(self.channel.pk), "ppl_type": "SHORTS"},
            ).json()["thread"],
            sent["thread"],
        )

    def test_creator_can_initiate_and_business_can_reply(self):
        sent, _ = self.start(creator=True)
        response = self.post(
            self.business,
            f"business/inquiries/{sent['thread']['id']}/room/messages/",
            {"text": "함께 이야기해 보세요", "client_key": str(uuid.uuid4())},
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertIsNotNone(InquiryThread.objects.get().replied_at)

    def test_expiry_retry_and_new_contact(self):
        sent, data = self.start()
        InquiryThread.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        room = self.business.get(f"/api/business/inquiries/{sent['thread']['id']}/room/").json()
        self.assertFalse(room["room"]["open"])
        self.assertEqual(
            self.post(self.business, "business/inquiries/start/", data).json()["thread"],
            sent["thread"],
        )
        another, _ = self.start()
        self.assertNotEqual(another["thread"], sent["thread"])
        self.assertEqual(InquiryThread.objects.filter(status="OPEN").count(), 1)

    def test_permissions_blocking_csrf_and_invalid_fields(self):
        csrf_client = Client(
            HTTP_HOST="localhost:3200", enforce_csrf_checks=True, HTTP_X_CSRFTOKEN="invalid"
        )
        csrf_client.force_login(self.buser)
        csrf_client.cookies["porturun_business_session"] = csrf_client.cookies[
            settings.SESSION_COOKIE_NAME
        ].value
        self.assertEqual(self.post(csrf_client, "business/inquiries/start/", {}).status_code, 403)
        for data in [{}, {"channel_id": "bad"}, {"channel_id": str(uuid.uuid4())}]:
            result = self.business.get("/api/business/inquiries/resolve/", data)
            self.assertIn(result.status_code, [400, 404])
        self.assertEqual(
            self.other.get(
                "/api/business/inquiries/resolve/",
                {"channel_id": str(self.channel.pk), "advertiser_id": str(self.advertiser.pk)},
            ).status_code,
            200,
        )
        Block.objects.create(user=self.cuser, blocked_user=self.buser)
        self.assertEqual(
            self.business.get(
                "/api/business/inquiries/resolve/", {"channel_id": str(self.channel.pk)}
            ).status_code,
            200,
        )

    def test_draft_file_is_private_until_its_message_is_sent(self):
        sent, _ = self.start()
        inquiry_id = sent["thread"]["id"]
        root = f"inquiries/{inquiry_id}/room/"
        reply = self.post(
            self.creator,
            "matching/" + root + "messages/",
            {"text": "자료를 공유해 주세요", "client_key": str(uuid.uuid4())},
        )
        self.assertEqual(reply.status_code, 201, reply.content)
        for uploader, peer, own_side, peer_side in [
            (self.business, self.creator, "business", "matching"),
            (self.creator, self.business, "matching", "business"),
        ]:
            with self.subTest(side=own_side):
                upload = uploader.post(
                    f"/api/{own_side}/" + root + "files/",
                    {"file": SimpleUploadedFile("작성중.txt", b"private draft")},
                )
                self.assertEqual(upload.status_code, 201, upload.content)
                file_id = upload.json()["file"]["id"]
                file_path = root + f"files/{file_id}/"
                own_path = f"/api/{own_side}/{file_path}"
                peer_path = f"/api/{peer_side}/{file_path}"
                self.assertEqual(uploader.get(own_path).content, b"private draft")
                self.assertEqual(peer.get(peer_path).status_code, 404)
                self.assertEqual(self.other.get("/api/business/" + file_path).status_code, 404)

                shared = self.post(
                    uploader,
                    f"{own_side}/" + root + "messages/",
                    {"text": "", "file_ids": [file_id], "client_key": str(uuid.uuid4())},
                )
                self.assertEqual(shared.status_code, 201, shared.content)
                downloaded = peer.get(peer_path)
                self.assertEqual(downloaded.status_code, 200)
                self.assertEqual(downloaded.content, b"private draft")
                self.assertEqual(uploader.get(own_path).status_code, 200)

    def test_conversion_keeps_messages_files_read_and_pin_and_alias(self):
        sent, original = self.start(advertiser=True, creator=True)
        inquiry_id = sent["thread"]["id"]
        root = f"inquiries/{inquiry_id}/room/"
        self.post(
            self.business,
            "business/" + root + "messages/",
            {"text": "자료를 공유해 주세요", "client_key": str(uuid.uuid4())},
        )
        upload = self.creator.post(
            "/api/matching/" + root + "files/",
            {"file": SimpleUploadedFile("brief.txt", b"proposal")},
        )
        self.assertEqual(upload.status_code, 201, upload.content)
        file_id = upload.json()["file"]["id"]
        self.post(
            self.creator,
            "matching/" + root + "messages/",
            {"text": "참고 자료", "file_ids": [file_id], "client_key": str(uuid.uuid4())},
        )
        draft_upload = self.creator.post(
            "/api/matching/" + root + "files/",
            {"file": SimpleUploadedFile("draft.txt", b"unsent")},
        )
        self.assertEqual(draft_upload.status_code, 201, draft_upload.content)
        draft_id = draft_upload.json()["file"]["id"]
        messages = list(Message.objects.values_list("id", "created_at"))
        self.post(self.creator, "matching/" + root + "read/", {"last_read_id": messages[-1][0]})
        self.post(
            self.creator, "matching/chat-pins/", {"thread": f"inquiry:{inquiry_id}", "pinned": True}
        )
        data = {
            **PITCH_BODY,
            "client_key": str(uuid.uuid4()),
            "delivery_consent": True,
            "shared_fields": [],
        }
        response = self.post(self.creator, f"matching/inquiries/{inquiry_id}/convert/", data)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["thread"]["kind"], "offer")
        offer = MatchOffer.objects.get()
        self.assertEqual(
            list(offer.messages.order_by("id").values_list("id", "created_at"))[: len(messages)],
            messages,
        )
        self.assertEqual(RoomFile.objects.get(pk=file_id).offer_id, offer.pk)
        self.assertEqual(RoomReadCursor.objects.get(user=self.cuser).last_read_id, messages[-1][0])
        self.assertTrue(ChatPin.objects.filter(user=self.cuser, offer=offer).exists())
        self.assertEqual(
            self.creator.get("/api/matching/" + root).json()["thread"], response.json()["thread"]
        )
        self.assertEqual(
            self.creator.get("/api/matching/" + root + f"files/{file_id}/").content, b"proposal"
        )
        for file_root in [root, f"offers/{offer.pk}/room/"]:
            self.assertEqual(
                self.creator.get("/api/matching/" + file_root + f"files/{draft_id}/").content,
                b"unsent",
            )
            self.assertEqual(
                self.business.get("/api/business/" + file_root + f"files/{draft_id}/").status_code,
                404,
            )
            self.assertEqual(
                self.business.get("/api/business/" + file_root + f"files/{file_id}/").content,
                b"proposal",
            )
        self.assertEqual(
            self.post(self.creator, "matching/inquiries/start/", original).json()["thread"],
            response.json()["thread"],
        )
        self.assertEqual(
            self.post(self.creator, f"matching/inquiries/{inquiry_id}/convert/", data).json(),
            response.json(),
        )

    def test_general_inquiry_report_is_valid_and_deduplicated(self):
        sent, _ = self.start()
        payload = {"inquiry_id": sent["thread"]["id"], "reason": "SPAM"}
        self.assertEqual(self.post(self.creator, "matching/reports/", payload).status_code, 201)
        self.assertEqual(self.post(self.creator, "matching/reports/", payload).status_code, 400)

    def test_inquiry_list_queries_do_not_grow_with_rows(self):
        self.start()
        with CaptureQueriesContext(connection) as one:
            response = self.creator.get("/api/matching/inquiries/")
        self.assertEqual(response.status_code, 200, response.content)
        self.start(channel_id=str(make_channel(self.cuser, "query-extra", "다른 문의 채널").pk))
        with CaptureQueriesContext(connection) as many:
            response = self.creator.get("/api/matching/inquiries/")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(len(one), len(many))
        self.assertEqual([row["room"]["unread"] for row in response.json()["inquiries"]], [1, 1])

    def test_logo_normalizes_metadata_and_access(self):
        source = io.BytesIO()
        Image.new("RGB", (800, 400), "orange").save(
            source, format="JPEG", comment=b"private metadata"
        )
        response = self.business.post(
            "/api/business/profile/logo/",
            {
                "payload": '{"logo_authority_confirmed": true}',
                "file": SimpleUploadedFile(
                    "company.jpg", source.getvalue(), content_type="image/jpeg"
                ),
            },
        )
        self.assertEqual(response.status_code, 200, response.content)
        logo = BusinessLogo.objects.get(business=self.company)
        with Image.open(io.BytesIO(bytes(logo.content))) as normalized:
            self.assertEqual(normalized.format, "WEBP")
            self.assertEqual(normalized.size, (256, 128))
            self.assertFalse(normalized.getexif())
        self.assertNotIn(b"private metadata", bytes(logo.content))
        url = response.json()["logo_url"].replace("/business/", "/matching/")
        self.assertEqual(self.creator.get(url).status_code, 200)
        self.assertEqual(Client(HTTP_HOST="localhost:3100").get(url).status_code, 401)
        for content in [b'<svg onload="alert(1)"/>', b"not an image", b"x" * (2 * 1024 * 1024 + 1)]:
            result = self.business.post(
                "/api/business/profile/logo/",
                {
                    "file": SimpleUploadedFile("fake.png", content, content_type="image/png"),
                    "payload": '{"logo_authority_confirmed": true}',
                },
            )
            self.assertEqual(result.status_code, 400)
        old_version = logo.version
        self.business.post(
            "/api/business/profile/logo/",
            {
                "file": SimpleUploadedFile("new.jpg", source.getvalue(), content_type="image/jpeg"),
                "payload": '{"logo_authority_confirmed": true}',
            },
        )
        logo.refresh_from_db()
        self.assertNotEqual(logo.version, old_version)
        self.assertEqual(
            self.post(self.business, "business/profile/logo/delete/", {}).status_code, 400
        )
        self.assertTrue(BusinessLogo.objects.exists())


@override_settings(MATCHING_EMAIL_ENABLED=False)
class InquiryConcurrencyTests(TransactionTestCase):
    setUp = InquiryTests.setUp

    def test_simultaneous_first_message_creates_only_one_thread_and_message(self):
        key = str(uuid.uuid4())
        session = self.business.cookies["porturun_business_session"].value
        data = {
            "channel_id": str(self.channel.pk),
            "ppl_type": "PLANNED",
            "text": "동시 문의",
            "client_key": key,
        }

        def send():
            close_old_connections()
            try:
                client = Client(HTTP_HOST="localhost:3200")
                client.cookies["porturun_business_session"] = session
                response = client.post(
                    "/api/business/inquiries/start/",
                    json.dumps(data),
                    content_type="application/json",
                )
                return response.status_code, response.json()
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: send(), range(2)))
        self.assertEqual(sorted(result[0] for result in results), [200, 201], results)
        self.assertEqual(results[0][1], results[1][1])
        self.assertEqual(InquiryThread.objects.count(), 1)
        self.assertEqual(Message.objects.count(), 1)


class InquiryAdminPermissionTests(TestCase):
    def test_manager_actions_and_viewer_read_only_permissions(self):
        sync_operator_roles()
        for group_name, manager in [(OPERATIONS_MANAGER, True), (OPERATIONS_VIEWER, False)]:
            user = get_user_model().objects.create_user(username=group_name, is_staff=True)
            user.groups.add(Group.objects.get(name=group_name))
            request = RequestFactory().get("/vhxnfjsqnwkehlwk!/")
            request.user = user
            for model, handler, action in [
                (InquiryThread, InquiryThreadAdmin, "close_inquiries"),
                (BusinessLogo, BusinessLogoAdmin, "remove_logos"),
            ]:
                admin = handler(model, AdminSite())
                self.assertTrue(admin.has_view_permission(request))
                self.assertEqual(admin.has_change_permission(request), manager)
                self.assertFalse(admin.has_add_permission(request))
                self.assertFalse(admin.has_delete_permission(request))
                self.assertEqual(action in admin.get_actions(request), manager)
