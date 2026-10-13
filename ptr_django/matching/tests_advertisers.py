"""광고주 등록·역제안·운영 전달·계정 인계의 실제 API 계약."""

import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import close_old_connections, transaction
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from accounts.services import withdraw_user
from config.admin_test_utils import force_admin_login
from creators.models import Channel, CreatorProfile, MetricSnapshot

from .advertiser_services import record_outreach
from .audience import CONSENT_VERSION
from .candidate_import import import_rows, preview_csv
from .directory_services import transition_entries
from .models import (
    AdvertisingCandidate,
    BusinessAccount,
    CollaborationPrice,
    CollaborationProfile,
    CompanyAdvertisingEvidence,
    CompanyDirectoryEntry,
    MatchOffer,
    Message,
    OperationLog,
    OperatorAlert,
    OutreachRecord,
    RoomFile,
    RoomReadCursor,
)
from .services import housekeeping


@override_settings(MATCHING_EMAIL_ENABLED=False)
class AdvertiserTests(TestCase):
    def setUp(self):

        self.user = get_user_model().objects.create_user(username="creator")
        CreatorProfile.objects.create(user=self.user, consented_at=timezone.now())
        self.channel = Channel.objects.create(
            user=self.user,
            youtube_id="creator-channel",
            status="CONNECTED",
            metadata={"title": "크리에이터"},
            next_sync_at=timezone.now() + timedelta(days=100),
        )
        profile = CollaborationProfile.objects.create(
            channel=self.channel, consented_at=timezone.now()
        )
        for code, amount in [
            ("BRANDED", 2000000),
            ("PLANNED", 1000000),
            ("SIMPLE", 500000),
            ("SHORTS", 300000),
        ]:
            CollaborationPrice.objects.create(profile=profile, ppl_type=code, amount=amount)
        self.creator = Client(HTTP_HOST="localhost:3100")
        from compliance.test_factories import member, share

        member(self.user)
        share(self.channel)
        self.creator.force_login(self.user)
        self.operator = get_user_model().objects.create_superuser(
            username="operator", password="synthetic-test-password"
        )
        self.entry = CompanyDirectoryEntry.objects.create(
            name="광고주",
            website="https://brand.example.com",
            description="사업 소개",
            products="주력 제품",
            contact="PRIVATE CONTACT",
            internal_note="PRIVATE NOTE",
        )
        from .test_factories import directory_logo

        directory_logo(self.entry)
        CompanyAdvertisingEvidence.objects.create(
            entry=self.entry,
            source="YOUTUBE",
            url="https://www.youtube.com/watch?v=ABCDEFGHIJK",
            title="제품 사용기",
            channel_name="광고 채널",
            published_on=timezone.localdate() - timedelta(days=30),
        )
        transition_entries(
            self.operator, CompanyDirectoryEntry.objects.filter(pk=self.entry.pk), "publish"
        )
        self.entry.refresh_from_db()
        self.payload = {
            "channel_id": str(self.channel.pk),
            "client_key": str(uuid.uuid4()),
            "ppl_type": "SIMPLE",
            "creator_fee": 700000,
            "idea": "콘텐츠 아이디어",
            "available_schedule": "다음 달",
            "shared_fields": ["summary"],
            "delivery_consent": True,
        }

    def post(self, client, path, data):
        return client.post(path, json.dumps(data), content_type="application/json")

    def pitch(self, **updates):
        return self.post(
            self.creator,
            f"/api/matching/advertisers/{self.entry.pk}/pitch/",
            {**self.payload, **updates},
        )

    @transaction.atomic
    def member(self):
        user = get_user_model().objects.create_user(username="business")
        business = BusinessAccount.objects.create(
            user=user, name=self.entry.name, website=self.entry.website, status="REVIEW_APPROVED"
        )
        from compliance.test_factories import verified

        verified(business)
        transition_entries(
            self.operator,
            CompanyDirectoryEntry.objects.filter(pk=self.entry.pk),
            "link",
            reason="사이트와 기업 실체 확인",
            business_id=business.pk,
        )
        client = Client(HTTP_HOST="localhost:3200")
        client.force_login(user)
        client.cookies["porturun_business_session"] = client.cookies[
            "porturun_influencer_session"
        ].value
        return business, client

    def test_list_bounds_evidence_and_detail_preserves_all_sources(self):
        first = self.creator.get("/api/matching/advertisers/")
        CompanyAdvertisingEvidence.objects.bulk_create(
            [
                CompanyAdvertisingEvidence(
                    entry=self.entry,
                    source="YOUTUBE",
                    url="https://youtu.be/ABCDEFGHIJK",
                    title="old evidence",
                    published_on=timezone.localdate() - timedelta(days=60),
                )
                for _ in range(100)
            ]
        )
        CompanyAdvertisingEvidence.objects.create(
            entry=self.entry,
            source="YOUTUBE",
            url="https://user:secret@example.com",
            published_on=timezone.localdate(),
        )
        CompanyAdvertisingEvidence.objects.create(
            entry=self.entry,
            source="OTHER",
            url="https://example.com",
            published_on=timezone.localdate(),
        )
        response = self.creator.get("/api/matching/advertisers/")
        self.assertEqual(response.status_code, 200)
        listed, before = response.json()["advertisers"][0], first.json()["advertisers"][0]
        self.assertEqual(listed["evidence"], before["evidence"])
        self.assertEqual(len(listed["evidence"]), 1)
        # 목록과 상세는 같은 영상의 반복 근거를 한 편으로 센다. 원본 근거 행은 보존한다.
        self.assertEqual(listed["ppl_videos"], before["ppl_videos"])
        self.assertEqual(listed["last_ppl_checked_on"], timezone.localdate().isoformat())
        detail = self.creator.get(f"/api/matching/advertisers/{self.entry.pk}/")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(len(detail.json()["advertiser"]["evidence"]), 2)
        self.assertEqual(self.entry.evidence.count(), 103)

    def test_list_latest_evidence_preserves_expiry_and_video_timestamp(self):
        from automation.models import EvidenceContext

        candidate = AdvertisingCandidate.objects.create(
            video_id="ABCDEFGHIJK",
            url="https://youtu.be/ABCDEFGHIJK",
        )
        evidence = CompanyAdvertisingEvidence.objects.create(
            entry=self.entry,
            source="YOUTUBE",
            url="https://youtu.be/ABCDEFGHIJK?t=1",
            title="expired metadata",
            channel_name="expired channel",
            published_on=timezone.localdate(),
            candidate=candidate,
        )
        EvidenceContext.objects.create(
            evidence=evidence,
            candidate=candidate,
            company=self.entry,
            reviewed_at=timezone.now(),
            timestamp_seconds=45,
            api_metadata_expires_at=timezone.now() - timedelta(seconds=1),
        )
        # 만료 후 숨겨진 게시일보다 제공 가능한 기존 게시일을 우선한다.
        response = self.creator.get("/api/matching/advertisers/")
        self.assertEqual(response.json()["advertisers"][0]["evidence"][0]["title"], "제품 사용기")
        self.entry.evidence.exclude(pk=evidence.pk).update(published_on=None)
        response = self.creator.get("/api/matching/advertisers/")
        self.assertEqual(response.status_code, 200)
        latest = response.json()["advertisers"][0]["evidence"]
        self.assertEqual(len(latest), 1)
        self.assertEqual(latest[0]["title"], "")
        self.assertEqual(latest[0]["channel_name"], "")
        self.assertIsNone(latest[0]["published_on"])
        self.assertIn("t=45s", latest[0]["url"])

    def test_paginated_stats_and_ppl_order_deduplicate_legacy_video_urls(self):
        from .test_factories import directory_logo

        other = CompanyDirectoryEntry.objects.create(
            name="다른 광고주", website="https://other.example.com"
        )
        directory_logo(other)
        # 이전 슬롯과 bulk import가 남기는 빈 파생 ID도 같은 영상으로 집계한다.
        CompanyAdvertisingEvidence.objects.bulk_create(
            [
                CompanyAdvertisingEvidence(entry=other, source="YOUTUBE", url=url)
                for url in [
                    "https://youtu.be/ABCDEFGHIJK",
                    "https://www.youtube.com/watch?v=ABCDEFGHIJK&t=30s",
                    "https://www.youtube.com/shorts/SECOND00001",
                    "https://www.youtube.com/watch?v=SECOND00001",
                ]
            ]
        )
        transition_entries(
            self.operator, CompanyDirectoryEntry.objects.filter(pk=other.pk), "publish"
        )
        CompanyDirectoryEntry.objects.filter(pk=other.pk).update(
            published_at=timezone.now() + timedelta(days=1)
        )
        first = self.creator.get("/api/matching/advertisers/", {"limit": 1}).json()
        second = self.creator.get("/api/matching/advertisers/", {"limit": 1, "offset": 1}).json()
        self.assertEqual(first["total"], 2)
        self.assertEqual(first["advertisers"][0]["id"], str(other.pk))
        self.assertEqual(first["advertisers"][0]["ppl_videos"], 2)
        self.assertEqual(second["advertisers"][0]["id"], str(self.entry.pk))
        self.assertEqual(second["advertisers"][0]["ppl_videos"], 1)
        videos = self.creator.get(
            "/api/matching/advertisers/", {"ordering": "videos", "limit": 1}
        ).json()
        self.assertEqual(videos["advertisers"][0]["id"], str(other.pk))
        self.assertEqual(videos["advertisers"][0]["ppl_videos"], 2)
        ranked = self.creator.get("/api/matching/advertisers/", {"ordering": "ppl"}).json()
        self.assertEqual(
            [(row["id"], row["ppl_videos"]) for row in ranked["advertisers"]],
            [(str(other.pk), 2), (str(self.entry.pk), 1)],
        )

    def test_video_count_ordering_returns_visible_advertiser(self):
        response = self.creator.get(
            "/api/matching/advertisers/", {"ordering": "videos", "limit": 1}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["advertisers"][0]["id"], str(self.entry.pk))
        self.assertEqual(response.json()["advertisers"][0]["ppl_videos"], 1)

    def test_reviewed_summary_and_detail_serialize_without_extra_database_reads(self):
        from automation.models import EvidenceContext

        from .advertisers import advertiser_data, visible_advertisers

        candidate = AdvertisingCandidate.objects.create(
            video_id="ABCDEFGHIJK", url="https://youtu.be/ABCDEFGHIJK", collected_at=timezone.now()
        )
        evidence = self.entry.evidence.get()
        evidence.candidate = candidate
        evidence.save(update_fields=["candidate"])
        EvidenceContext.objects.create(
            evidence=evidence,
            candidate=candidate,
            company=self.entry,
            product="검수된 제품",
            reviewed_at=timezone.now(),
            timestamp_seconds=45,
            api_metadata_expires_at=timezone.now() + timedelta(days=1),
        )
        for summary in (True, False):
            with self.subTest(summary=summary):
                entry = visible_advertisers(summary=summary).get(pk=self.entry.pk)
                with self.assertNumQueries(0):
                    data = advertiser_data(entry)
                self.assertEqual(data["evidence"][0]["products"], ["검수된 제품"])
                self.assertIn("t=45s", data["evidence"][0]["url"])

    def test_scoped_visibility_excludes_unrequested_and_unpublished_entries(self):
        from .advertisers import visible_advertisers

        draft = CompanyDirectoryEntry.objects.create(
            name="비공개 기업", website="https://draft.example.com"
        )
        with self.assertNumQueries(0):
            self.assertFalse(visible_advertisers(entry_ids=[]).exists())
        self.assertFalse(visible_advertisers(entry_ids=[draft.pk]).exists())
        self.assertFalse(visible_advertisers(entry_ids=[uuid.uuid4()]).exists())
        ids = (pk for pk in [self.entry.pk, draft.pk])
        self.assertEqual(
            list(visible_advertisers(entry_ids=ids).values_list("pk", flat=True)), [self.entry.pk]
        )

    def test_unified_public_response_and_filters(self):
        response = self.creator.get("/api/matching/advertisers/?keyword=주력")
        self.assertEqual(response.status_code, 200)
        item = response.json()["advertisers"][0]
        self.assertEqual(item["id"], str(self.entry.pk))
        self.assertEqual(
            item["evidence"][0]["published_on"],
            (timezone.localdate() - timedelta(days=30)).isoformat(),
        )
        for private in [
            "PRIVATE",
            "budget",
            "campaign",
            "linked_business",
            "candidate",
            "verification",
        ]:
            self.assertNotIn(private, response.content.decode())
        draft = CompanyDirectoryEntry.objects.create(
            name="초안", website="https://draft.example.com"
        )
        self.assertEqual(
            self.creator.get(f"/api/matching/advertisers/{draft.pk}/").status_code, 404
        )
        self.assertEqual(
            self.creator.get("/api/matching/advertisers/?ordering=budget_desc").status_code, 400
        )
        from .test_factories import directory_logo

        quiet = CompanyDirectoryEntry.objects.create(
            name="근거 없는 기업", website="https://quiet.example.com"
        )
        directory_logo(quiet)
        CompanyAdvertisingEvidence.objects.create(
            entry=quiet, source="OTHER", url="https://quiet.example.com/news"
        )
        transition_entries(
            self.operator, CompanyDirectoryEntry.objects.filter(pk=quiet.pk), "publish"
        )
        CompanyDirectoryEntry.objects.filter(pk=quiet.pk).update(
            published_at=timezone.now() + timedelta(days=1)
        )
        recent = self.creator.get("/api/matching/advertisers/").json()["advertisers"]
        self.assertEqual(recent[0]["id"], str(quiet.pk))
        ranked = self.creator.get("/api/matching/advertisers/?ordering=ppl").json()["advertisers"]
        self.assertEqual(ranked[0]["id"], str(self.entry.pk))
        self.assertEqual(ranked[-1]["id"], str(quiet.pk))
        self.assertEqual(ranked[-1]["ppl_videos"], 0)
        self.assertIsNone(ranked[-1]["last_ppl_checked_on"])
        business, _ = self.member()
        legacy = self.creator.get(f"/api/matching/companies/{business.pk}/", follow=True)
        self.assertEqual(legacy.status_code, 200, legacy.content)
        self.assertEqual(legacy.json()["advertiser"]["id"], str(self.entry.pk))

    def test_account_link_disclosure_without_private_business_identity(self):
        detail = self.creator.get(f"/api/matching/advertisers/{self.entry.pk}/")
        self.assertIs(detail.json()["advertiser"]["account_linked"], False)
        self.assertIs(
            self.creator.get("/api/matching/advertisers/").json()["advertisers"][0][
                "account_linked"
            ],
            False,
        )
        self.member()
        detail = self.creator.get(f"/api/matching/advertisers/{self.entry.pk}/")
        self.assertIs(detail.json()["advertiser"]["account_linked"], True)
        self.assertNotIn("linked_business", detail.content.decode())

    def test_delivery_capability_requires_approved_active_business(self):
        endpoint = f"/api/matching/advertisers/{self.entry.pk}/"
        self.assertIs(self.creator.get(endpoint).json()["advertiser"]["delivery_available"], False)
        business, _ = self.member()
        self.assertIs(self.creator.get(endpoint).json()["advertiser"]["delivery_available"], True)
        business.status = "WAITLIST"
        business.save(update_fields=["status"])
        payload = self.creator.get(endpoint).json()["advertiser"]
        self.assertIs(payload["account_linked"], True)
        self.assertIs(payload["delivery_available"], False)
        self.assertIs(payload["eligible"], False)
        business.user.is_active = False
        business.user.save(update_fields=["is_active"])
        self.assertEqual(self.creator.get(endpoint).status_code, 404)

    def test_stale_delivery_route_does_not_create_offer_or_repeat_received_pitch(self):
        response = self.pitch(expected_delivery_available=True)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"], "PROPOSAL_ROUTE_CHANGED")
        self.assertFalse(MatchOffer.objects.exists())
        received = self.pitch(expected_delivery_available=False)
        self.assertEqual(received.status_code, 201, received.content)
        self.member()
        repeated = self.pitch(expected_delivery_available=False)
        self.assertEqual(repeated.status_code, 200, repeated.content)
        self.assertEqual(repeated.json()["offer"]["id"], received.json()["offer"]["id"])
        self.assertEqual(MatchOffer.objects.count(), 1)

    def test_pitch_eligibility_matches_creation_for_legacy_and_disconnected_channels(self):
        CollaborationProfile.objects.filter(channel=self.channel).update(onboarded_at=None)
        endpoint = f"/api/matching/channels/{self.channel.pk}/profile/"
        profile = self.creator.get(endpoint).json()["profile"]
        # Existing participating channels need not have the newer directory onboarding stamp.
        self.assertIs(profile["registered"], False)
        self.assertIs(profile["eligible_for_pitch"], True)
        self.channel.status = "PAUSED"
        self.channel.save(update_fields=["status"])
        # The account still passes the existing connected-channel verification gate.
        Channel.objects.create(
            user=self.user,
            youtube_id="other-connected",
            status="CONNECTED",
            next_sync_at=timezone.now() + timedelta(days=100),
        )
        self.assertIs(self.creator.get(endpoint).json()["profile"]["eligible_for_pitch"], False)

    def test_member_pitch_is_delivered_without_unlinked_alert(self):
        self.member()
        response = self.pitch()
        self.assertEqual(response.status_code, 201, response.content)
        offer = MatchOffer.objects.get()
        self.assertIsNotNone(offer.delivered_at)
        self.assertFalse(OperatorAlert.objects.filter(kind="UNLINKED_PITCH").exists())

    def test_outbox_failure_rolls_back_proposal_and_activity(self):
        from unittest.mock import patch

        before = OperationLog.objects.count()
        with patch("matching.advertisers.log", side_effect=RuntimeError("synthetic rollback")):
            response = self.pitch()
            self.assertEqual(response.status_code, 503)
        self.assertFalse(MatchOffer.objects.exists())
        self.assertFalse(OperatorAlert.objects.exists())
        self.assertEqual(OperationLog.objects.count(), before)

    def test_pitch_external_receipt_idempotency_and_price_preservation(self):
        first = self.pitch()
        self.assertEqual(first.status_code, 201, first.content)
        offer = MatchOffer.objects.get()
        self.assertEqual(offer.advertiser_id, self.entry.pk)
        self.assertIsNone(offer.expires_at)
        self.assertEqual(first.json()["offer"]["delivery_status"], "RECEIVED")
        self.assertEqual(self.pitch().json()["offer"]["id"], str(offer.pk))
        self.assertEqual(
            self.pitch(client_key=str(uuid.uuid4())).json()["offer"]["id"], str(offer.pk)
        )
        self.assertEqual(MatchOffer.objects.count(), 1)
        self.assertEqual(OperatorAlert.objects.filter(offer=offer).count(), 1)
        self.assertEqual(offer.operator_alerts.get().status, "BLOCKED")
        self.assertEqual(self.channel.collaboration.prices.get(ppl_type="SIMPLE").amount, 500000)
        housekeeping()
        offer.refresh_from_db()
        self.assertEqual(offer.status, "APPLIED")
        self.assertEqual(
            self.creator.get("/api/matching/advertisers/?hide_contacted=1").json()["total"], 0
        )
        # 목록 밖에서 연 상세도 진행 중인 대화를 알려 새 제안을 중복으로 열지 않는다.
        listed = self.creator.get("/api/matching/advertisers/").json()["advertisers"][0]
        detail = self.creator.get(f"/api/matching/advertisers/{self.entry.pk}/").json()
        self.assertIsNotNone(listed["contact_thread"])
        self.assertEqual(detail["advertiser"]["contact_thread"], listed["contact_thread"])

    def test_pitch_daily_limit_comes_from_settings(self):
        with override_settings(MATCHING_MAX_PITCHES_PER_DAY=0):
            blocked = self.pitch()
        self.assertEqual(blocked.status_code, 400, blocked.content)
        self.assertIn("오늘 역제안 가능한 횟수를 초과했습니다", blocked.json()["detail"])
        self.assertEqual(MatchOffer.objects.count(), 0)
        with override_settings(MATCHING_MAX_PITCHES_PER_DAY=1):
            self.assertEqual(self.pitch().status_code, 201)

    def test_pitch_without_analytics_preserves_previously_shared_offer(self):
        _, business = self.member()
        profile = self.channel.collaboration
        profile.analytics_consent_version = CONSENT_VERSION
        profile.analytics_consented_at = timezone.now()
        profile.save(update_fields=["analytics_consent_version", "analytics_consented_at"])
        for period in (28, 90):
            MetricSnapshot.objects.create(
                channel=self.channel,
                report="summary",
                period=period,
                payload={"status": "AVAILABLE", "rows": [{"views": 12345}]},
                collected_at=timezone.now(),
            )
        old_response = self.pitch()
        self.assertEqual(old_response.status_code, 201, old_response.content)
        old = MatchOffer.objects.get(pk=old_response.json()["offer"]["id"])
        self.assertEqual(
            self.post(
                self.creator,
                f"/api/matching/offers/{old.pk}/action/",
                {"action": "withdraw"},
            ).status_code,
            200,
        )
        response = self.pitch(shared_fields=[], client_key=str(uuid.uuid4()))
        self.assertEqual(response.status_code, 201, response.content)
        new = MatchOffer.objects.get(pk=response.json()["offer"]["id"])
        self.assertEqual(new.shared_fields, [])
        self.assertIsNotNone(new.delivery_consented_at)
        for enabled in (False, True):
            with (
                self.subTest(analytics_enabled=enabled),
                override_settings(ADVERTISER_AUDIENCE_ENABLED=enabled),
            ):
                rows = business.get("/api/business/offers/").json()["offers"]
                data = {item["id"]: item for item in rows}
                self.assertEqual(data[str(new.pk)]["reports"], {})
                self.assertEqual(data[str(new.pk)]["shared_fields"], [])
                self.assertEqual(data[str(old.pk)]["shared_fields"], ["summary"])
                self.assertEqual(
                    set(data[str(old.pk)]["reports"]),
                    {"summary_28", "summary_90"} if enabled else set(),
                )
        old.refresh_from_db()
        self.assertEqual(old.shared_fields, ["summary"])
        self.assertIsNotNone(old.share_consented_at)

    def test_pitch_without_availability_preserves_terms_and_consent(self):
        for value in ("", None):
            with self.subTest(value=value):
                response = self.pitch(available_schedule=value, client_key=str(uuid.uuid4()))
                self.assertEqual(response.status_code, 201, response.content)
                offer = MatchOffer.objects.get(pk=response.json()["offer"]["id"])
                self.assertEqual(offer.available_schedule, "")
                self.assertEqual(offer.creator_fee, 700000)
                self.assertEqual(offer.status, "APPLIED")
                self.assertIsNotNone(offer.delivery_consented_at)
                self.assertIsNone(offer.confirmed_at)
                # 종료 후 별도 제안으로 다음 입력을 확인한다. 실제 이력은 유지한다.
                offer.status = "WITHDRAWN"
                offer.save()

    def test_guards_and_daily_limit(self):
        for changes in [
            {"delivery_consent": False},
            {"creator_fee": 0},
            {"creator_fee": 1.5},
            {"ppl_type": "OTHER"},
            {"idea": "x" * 5001},
            {"available_schedule": "x" * 301},
            {"shared_fields": ["secret"]},
            {"client_key": "invalid"},
        ]:
            with self.subTest(changes=changes):
                self.assertEqual(self.pitch(**changes).status_code, 400)
        other = Channel.objects.create(
            user=self.operator, youtube_id="not-owned", next_sync_at=timezone.now()
        )
        self.assertEqual(self.pitch(channel_id=str(other.pk)).status_code, 404)
        for _ in range(10):
            OperationLog.objects.create(actor=self.user, action="인플루언서 역제안 접수")
        self.assertEqual(self.pitch().status_code, 400)
        self.assertFalse(MatchOffer.objects.exists())

    def test_completed_offer_rejects_operator_outreach(self):
        self.pitch()
        offer = MatchOffer.objects.get()
        offer.status = "CONFIRMED"
        offer.progress = "SETTLED"
        offer.save(update_fields=["status", "progress"])
        with self.assertRaises(ValidationError):
            record_outreach(self.operator, offer.pk, method="EMAIL", contact="synthetic")
        self.assertFalse(OutreachRecord.objects.filter(offer=offer).exists())

    def test_actual_delivery_response_and_contact_privacy(self):
        self.pitch()
        offer = MatchOffer.objects.get()
        record_outreach(
            self.operator,
            offer.pk,
            method="EMAIL",
            contact="PRIVATE EMAIL",
            response="FAILED DELIVERY",
        )
        offer.refresh_from_db()
        self.assertIsNone(offer.expires_at)
        now = timezone.now()
        key = uuid.uuid4()
        record_outreach(
            self.operator,
            offer.pk,
            client_key=key,
            method="EMAIL",
            contact="PRIVATE EMAIL",
            delivered_at=now,
        )
        record_outreach(
            self.operator,
            offer.pk,
            client_key=key,
            method="EMAIL",
            contact="PRIVATE EMAIL",
            delivered_at=now,
        )
        offer.refresh_from_db()
        self.assertEqual(offer.expires_at, now + timedelta(days=14))
        self.assertEqual(OutreachRecord.objects.count(), 2)
        record_outreach(
            self.operator,
            offer.pk,
            method="EMAIL",
            contact="PRIVATE EMAIL",
            responded_at=timezone.now(),
            response="PRIVATE RESPONSE",
        )
        payload = self.creator.get("/api/matching/offers/").json()
        self.assertEqual(payload["offers"][0]["delivery_status"], "RESPONDED")
        self.assertNotIn("PRIVATE", json.dumps(payload))
        self.assertEqual(set(Message.objects.values_list("side", flat=True)), {"operator"})

    def test_member_handoff_preserves_ids_and_requires_verification(self):
        self.pitch()
        offer = MatchOffer.objects.get()
        message = Message.objects.create(offer=offer, side="creator", text="인계 전 대화")
        attachment = RoomFile.objects.create(
            offer=offer,
            uploader=self.user,
            filename="idea.txt",
            content_type="text/plain",
            content=b"idea",
            size=4,
            message=message,
        )
        cursor = RoomReadCursor.objects.create(offer=offer, user=self.user, last_read_id=message.pk)
        offer.status = "SELECTED"
        offer.final_terms = "조건"
        offer.terms_version = 1
        offer.save()
        path = f"/api/matching/offers/{offer.pk}/action/"
        self.assertEqual(
            self.post(
                self.creator, path, {"action": "approve_terms", "terms_version": 1}
            ).status_code,
            400,
        )
        before_id = offer.pk
        business, client = self.member()
        self.assertEqual(
            client.get("/api/business/offers/").json()["offers"][0]["id"], str(before_id)
        )
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.status, "PUBLISHED")
        self.assertEqual(self.entry.pk, offer.advertiser_id)
        self.assertEqual(
            self.post(
                self.creator, path, {"action": "approve_terms", "terms_version": 1}
            ).status_code,
            200,
        )
        self.assertEqual(
            self.post(
                client,
                f"/api/business/offers/{offer.pk}/action/",
                {"action": "approve_terms", "terms_version": 1},
            ).status_code,
            200,
        )
        offer.refresh_from_db()
        self.assertEqual(offer.status, "CONFIRMED")
        self.assertEqual(business.directory_entry.pk, self.entry.pk)
        attachment.refresh_from_db()
        cursor.refresh_from_db()
        self.assertEqual(attachment.offer_id, before_id)
        self.assertEqual(bytes(attachment.content), b"idea")
        self.assertEqual(cursor.last_read_id, message.pk)
        self.assertEqual(Message.objects.get(pk=message.pk).text, "인계 전 대화")

    def test_contact_without_offer_and_invalid_actual_timestamps(self):
        now = timezone.now()
        record = record_outreach(
            self.operator,
            advertiser_id=self.entry.pk,
            method="FORM",
            contact="PRIVATE FORM",
            delivered_at=now,
            next_contact_at=now + timedelta(days=2),
        )
        self.assertIsNone(record.offer_id)
        self.assertFalse(Message.objects.exists())
        self.assertNotIn("PRIVATE", self.creator.get("/api/matching/advertisers/").content.decode())
        for times in [
            {"delivered_at": now + timedelta(days=1)},
            {"responded_at": now},
            {"delivered_at": now, "responded_at": now - timedelta(days=1)},
        ]:
            with self.subTest(times=times), self.assertRaises(ValidationError):
                record_outreach(
                    self.operator,
                    advertiser_id=self.entry.pk,
                    method="EMAIL",
                    contact="PRIVATE",
                    **times,
                )
        self.assertEqual(OutreachRecord.objects.count(), 1)

    def test_revised_external_pitch_requires_new_actual_delivery(self):
        self.pitch()
        offer = MatchOffer.objects.get()
        record_outreach(
            self.operator, offer.pk, method="EMAIL", contact="PRIVATE", delivered_at=timezone.now()
        )
        response = self.post(
            self.creator,
            f"/api/matching/offers/{offer.pk}/action/",
            {**self.payload, "action": "update_application", "idea": "수정한 아이디어"},
        )
        self.assertEqual(response.status_code, 200, response.content)
        offer.refresh_from_db()
        self.assertIsNone(offer.delivered_at)
        self.assertIsNone(offer.expires_at)
        self.assertEqual(
            self.creator.get("/api/matching/offers/").json()["offers"][0]["delivery_status"],
            "RECEIVED",
        )
        self.assertEqual(OutreachRecord.objects.count(), 1)
        self.assertEqual(self.channel.collaboration.prices.get(ppl_type="SIMPLE").amount, 500000)

    def test_wrong_handoff_rejected_and_withdrawn_business_hidden(self):
        wrong = BusinessAccount.objects.create(
            user=get_user_model().objects.create_user(username="wrong"),
            name="다른 기업",
            website="https://wrong.example.com",
            status="REVIEW_APPROVED",
        )
        from .test_factories import business_logo

        business_logo(wrong)
        with self.assertRaises(ValidationError):
            transition_entries(
                self.operator,
                CompanyDirectoryEntry.objects.filter(pk=self.entry.pk),
                "link",
                reason="확인",
                business_id=wrong.pk,
            )
        business, _ = self.member()
        withdraw_user(business.user_id)
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.status, "HIDDEN")
        self.assertEqual(self.creator.get("/api/matching/advertisers/").json()["total"], 0)

    def test_terminal_offer_new_id_and_independent_channels(self):
        first = self.pitch().json()["offer"]["id"]
        self.assertEqual(
            self.post(
                self.creator, f"/api/matching/offers/{first}/action/", {"action": "withdraw"}
            ).status_code,
            200,
        )
        second = self.pitch(client_key=str(uuid.uuid4())).json()["offer"]["id"]
        self.assertNotEqual(first, second)
        self.assertEqual(self.pitch().json()["offer"]["id"], first)
        other = Channel.objects.create(
            user=self.user,
            youtube_id="another-channel",
            status="CONNECTED",
            next_sync_at=timezone.now(),
        )
        profile = CollaborationProfile.objects.create(channel=other, consented_at=timezone.now())
        CollaborationPrice.objects.create(profile=profile, ppl_type="SIMPLE", amount=100)
        self.assertEqual(
            self.pitch(channel_id=str(other.pk), client_key=str(uuid.uuid4())).status_code, 201
        )
        self.assertEqual(MatchOffer.objects.filter(closed_at=None).count(), 2)

    def test_csv_bom_partial_errors_multiple_guesses_and_duplicate_preservation(self):
        content = "\ufeffvideoId,영상URL,영상제목,추정광고주,게시일,근거발췌\nABCDEFGHIJK,https://youtu.be/ABCDEFGHIJK,한글 영상,가 / 나,2026-09-01,공개 근거\nLMNOPQRSTUV,https://youtu.be/LMNOPQRSTUV,미상,,2026-09-02,\ninvalid,https://evil.example.com/video,오류,,bad,\n".encode()
        rows = preview_csv(content)
        self.assertEqual(
            import_rows(self.operator, rows), {"created": 2, "duplicate": 0, "error": 1}
        )
        candidate = AdvertisingCandidate.objects.get(video_id="ABCDEFGHIJK")
        candidate.status = "IGNORED"
        candidate.save()
        self.assertEqual(import_rows(self.operator, rows)["duplicate"], 2)
        candidate.refresh_from_db()
        self.assertEqual(candidate.status, "IGNORED")
        self.assertEqual(candidate.estimated_advertisers, "가 / 나")
        self.assertEqual(CompanyDirectoryEntry.objects.count(), 1)

    def test_retired_changes_auth_csrf_host_and_no_replay(self):
        anonymous = Client(HTTP_HOST="localhost:3200")
        self.assertEqual(self.post(anonymous, "/api/business/campaigns/save/", {}).status_code, 401)
        _, client = self.member()
        self.assertEqual(self.post(client, "/api/business/campaigns/save/", {}).status_code, 410)
        csrf = Client(HTTP_HOST="localhost:3100", enforce_csrf_checks=True)
        csrf.force_login(self.user)
        csrf.defaults["HTTP_X_CSRFTOKEN"] = "stale"
        self.assertEqual(self.pitch().status_code, 201)
        self.assertEqual(
            self.post(
                csrf,
                f"/api/matching/advertisers/{self.entry.pk}/pitch/",
                self.payload,
            ).status_code,
            403,
        )
        self.assertEqual(self.creator.get("/api/business/creators/").status_code, 404)

    def test_company_report_without_account_and_operator_permissions(self):
        r = self.post(
            self.creator,
            "/api/matching/reports/",
            {"advertiser_id": str(self.entry.pk), "reason": "SPAM"},
        )
        self.assertEqual(r.status_code, 201, r.content)
        self.pitch()
        offer = MatchOffer.objects.get()
        with self.assertRaises(Exception):
            record_outreach(self.user, offer.pk, method="EMAIL", contact="x")
        admin = Client(HTTP_HOST="localhost:8100")
        force_admin_login(admin, self.operator)
        for path in [
            "/vhxnfjsqnwkehlwk!/",
            "/vhxnfjsqnwkehlwk!/matching/matchoffer/",
            "/vhxnfjsqnwkehlwk!/matching/advertisingcandidate/",
            "/vhxnfjsqnwkehlwk!/matching/advertisingcandidate/import/",
            "/vhxnfjsqnwkehlwk!/matching/outreachrecord/add/",
        ]:
            self.assertEqual(admin.get(path).status_code, 200, path)


@override_settings(MATCHING_EMAIL_ENABLED=False)
class AdvertiserConcurrencyTests(TransactionTestCase):
    setUp = AdvertiserTests.setUp

    def test_simultaneous_pitch_and_csv_import_do_not_duplicate(self):
        session = self.creator.cookies["porturun_influencer_session"].value
        rows = preview_csv(b"videoId,\nABCDEFGHIJK,\n")

        def send(_):
            close_old_connections()
            try:
                client = Client(HTTP_HOST="localhost:3100")
                client.cookies["porturun_influencer_session"] = session
                response = client.post(
                    f"/api/matching/advertisers/{self.entry.pk}/pitch/",
                    json.dumps(self.payload),
                    content_type="application/json",
                )
                imported = import_rows(get_user_model().objects.get(pk=self.operator.pk), rows)
                return response.status_code, response.json()["offer"]["id"], imported
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(send, range(2)))
        self.assertEqual(sorted(result[0] for result in results), [200, 201], results)
        self.assertEqual(results[0][1], results[1][1])
        self.assertEqual(MatchOffer.objects.count(), 1)
        self.assertEqual(OperatorAlert.objects.filter(kind="UNLINKED_PITCH").count(), 1)
        self.assertEqual(AdvertisingCandidate.objects.count(), 1)
        self.assertEqual(sum(result[2]["created"] for result in results), 1)
        self.assertEqual(sum(result[2]["duplicate"] for result in results), 1)
