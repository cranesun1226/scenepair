"""이전 자동 법인의 종료, 독립 기업 보존, 제안·대화 연속성."""

import hashlib
import json
import uuid
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from automation.models import (
    AutomaticBrand,
    AutomaticEvidence,
    BrandSuggestion,
    EvidenceContext,
    OfficialSourceCandidate,
    OfficialSourceReview,
    VideoSnapshot,
)
from automation.youtube_advertiser_contract import observed_identity
from compliance.test_factories import member, share
from creators.models import CreatorProfile

from .advertisers import visible_advertisers
from .directory_services import transition_entries
from .legacy_automatic_profiles import (
    LEGACY_AUTOMATIC_ORIGIN_ACTION,
    LEGACY_MANUAL_ORIGIN_ACTION,
    LEGACY_PUBLICATION_ACTION,
    LEGACY_PUBLICATION_REASON,
    RETIREMENT_REASON,
    legacy_automatic_profiles,
    remember_legacy_automatic_origins,
    retire_legacy_automatic_profiles,
)
from .models import (
    AdvertisingCandidate,
    CompanyAdvertisingEvidence,
    CompanyDirectoryEntry,
    InquiryThread,
    MatchOffer,
    Message,
    OperationLog,
)
from .services import housekeeping
from .test_factories import directory_logo
from .tests_discovery import PITCH_BODY, make_business, make_channel


@override_settings(MATCHING_EMAIL_ENABLED=False)
class LegacyAutomaticProfileTests(TestCase):
    def setUp(self):
        self.operator = get_user_model().objects.create_superuser(
            username="legacy-operator", password="synthetic-test-password"
        )
        self.user = get_user_model().objects.create_user(username="legacy-creator")
        member(self.user)
        CreatorProfile.objects.create(user=self.user, consented_at=timezone.now())
        self.channel = make_channel(self.user, "legacy-creator", "이전 제안 제작자")
        share(self.channel)
        self.client = Client(HTTP_HOST="localhost:3100")
        self.client.force_login(self.user)
        self.serial = 0

    def legacy(self, *, active=True, observed_key=None):
        self.serial += 1
        identifier = f"LEGACY{self.serial:05d}"
        entry = CompanyDirectoryEntry.objects.create(
            name=f"이전 자동 법인 {self.serial}",
            website=f"https://legacy-{self.serial}.example.test",
            created_by=self.operator,
            observed_identity_key=observed_key,
        )
        directory_logo(entry)
        candidate = AdvertisingCandidate.objects.create(
            video_id=identifier, url=f"https://www.youtube.com/watch?v={identifier}"
        )
        evidence = CompanyAdvertisingEvidence.objects.create(
            entry=entry,
            candidate=candidate,
            source="YOUTUBE",
            url=candidate.url,
            title="기존 영상",
            checked_on=timezone.localdate(),
        )
        brand = AutomaticBrand.objects.create(
            identity_key=hashlib.sha256(identifier.encode()).hexdigest(),
            brand=entry.name,
            company=entry,
            website=entry.website,
            verified_at=timezone.now(),
            expires_at=timezone.now() + timedelta(days=30),
        )
        automatic = AutomaticEvidence.objects.create(
            evidence=evidence,
            candidate=candidate,
            brand=brand,
            excerpt="기존 광고 근거",
            policy_version=1,
            active=True,
            verified_at=timezone.now(),
            expires_at=timezone.now() + timedelta(days=30),
        )
        transition_entries(
            self.operator,
            CompanyDirectoryEntry.objects.filter(pk=entry.pk),
            "publish",
            reason=LEGACY_PUBLICATION_REASON,
        )
        if not active:
            automatic.active = False
            automatic.save(update_fields=["active"])
        return entry, automatic

    def observed(self, candidate, name):
        key = observed_identity(name, [], "creator-channel")
        entry = CompanyDirectoryEntry.objects.create(
            name=name,
            origin="YOUTUBE",
            observed_identity_key=key,
            website="",
            logo_required=False,
        )
        VideoSnapshot.objects.update_or_create(
            candidate=candidate,
            defaults={
                "channel_id": "creator-channel",
                "available": True,
                "paid_promotion": True,
                "fetched_at": timezone.now(),
                "expires_at": timezone.now() + timedelta(days=30),
                "payload": {"description": f"{name} 유료광고", "supplemental_sources": []},
            },
        )
        brand = AutomaticBrand.objects.create(
            identity_key=key,
            brand=name,
            company=entry,
            verified_at=timezone.now(),
            expires_at=timezone.now() + timedelta(days=30),
        )
        evidence = CompanyAdvertisingEvidence.objects.create(
            entry=entry,
            candidate=candidate,
            source="YOUTUBE",
            url=candidate.url,
            title="새 원문 광고 영상",
            checked_on=timezone.localdate(),
        )
        AutomaticEvidence.objects.create(
            evidence=evidence,
            candidate=candidate,
            brand=brand,
            excerpt=f"{name} 유료광고",
            source_field="description",
            policy_version=2,
            active=True,
            verified_at=timezone.now(),
            expires_at=timezone.now() + timedelta(days=30),
        )
        transition_entries(
            self.operator,
            CompanyDirectoryEntry.objects.filter(pk=entry.pk),
            "publish",
            reason="YouTube 원문에서 광고주 확인",
        )
        return entry

    def test_last_fresh_v1_video_is_required_and_retirement_is_audited_once(self):
        entry, first = self.legacy()
        candidate = AdvertisingCandidate.objects.create(
            video_id="LEGACY99999", url="https://youtu.be/LEGACY99999"
        )
        evidence = CompanyAdvertisingEvidence.objects.create(
            entry=entry,
            candidate=candidate,
            source="YOUTUBE",
            url=candidate.url,
        )
        second = AutomaticEvidence.objects.create(
            evidence=evidence,
            candidate=candidate,
            brand=first.brand,
            policy_version=1,
            excerpt="다른 영상 근거",
            verified_at=timezone.now(),
            expires_at=timezone.now() + timedelta(days=30),
            active=True,
        )
        first.active = False
        first.save(update_fields=["active"])
        self.assertEqual(retire_legacy_automatic_profiles(self.operator, [entry.pk]), 0)
        self.assertTrue(visible_advertisers().filter(pk=entry.pk).exists())
        second.active = False
        second.save(update_fields=["active"])
        self.assertEqual(retire_legacy_automatic_profiles(self.operator, [entry.pk]), 1)
        self.assertEqual(retire_legacy_automatic_profiles(self.operator, [entry.pk]), 0)
        entry.refresh_from_db()
        self.assertEqual(entry.status, "HIDDEN")
        self.assertEqual(
            OperationLog.objects.filter(
                directory_entry=entry,
                action="미가입 기업 비공개",
                reason=RETIREMENT_REASON,
                actor=self.operator,
            ).count(),
            1,
        )
        self.assertEqual(entry.evidence.count(), 2)

    def test_visibility_fails_closed_without_operator_or_ttl_execution(self):
        for condition in ["inactive", "evidence_expired", "brand_expired", "invalid_video_host"]:
            with self.subTest(condition=condition):
                entry, automatic = self.legacy()
                if condition == "inactive":
                    AutomaticEvidence.objects.filter(pk=automatic.pk).update(active=False)
                elif condition == "evidence_expired":
                    AutomaticEvidence.objects.filter(pk=automatic.pk).update(
                        expires_at=timezone.now()
                    )
                elif condition == "brand_expired":
                    AutomaticBrand.objects.filter(pk=automatic.brand_id).update(
                        expires_at=timezone.now()
                    )
                else:
                    CompanyAdvertisingEvidence.objects.filter(pk=automatic.evidence_id).update(
                        url="https://youtube.com.spoof.example/watch?v=LEGACY00001"
                    )
                self.assertFalse(visible_advertisers().filter(pk=entry.pk).exists())
                self.assertEqual(retire_legacy_automatic_profiles(None, [entry.pk]), 0)
                entry.refresh_from_db()
                self.assertEqual(entry.status, "PUBLISHED")
                marker = OperationLog.objects.get(
                    directory_entry=entry, action=LEGACY_AUTOMATIC_ORIGIN_ACTION
                )
                self.assertEqual(
                    (marker.actor_id, marker.business_id, marker.offer_id, marker.reason),
                    (None, None, None, ""),
                )

    def test_missing_permissions_do_not_impersonate_original_creator(self):
        entry, _ = self.legacy(active=False)
        viewer = get_user_model().objects.create_user(username="legacy-viewer", is_staff=True)
        with self.assertRaises(PermissionDenied):
            retire_legacy_automatic_profiles(viewer, [entry.pk])
        self.assertFalse(visible_advertisers().filter(pk=entry.pk).exists())
        entry.refresh_from_db()
        self.assertEqual(entry.status, "PUBLISHED")
        self.assertFalse(
            OperationLog.objects.filter(directory_entry=entry, action="미가입 기업 비공개").exists()
        )

    def test_known_invalid_source_does_not_keep_v1_publication_or_feed_alive(self):
        from .advertisers import advertiser_data, visible_ppl_q

        for state in [
            "missing_snapshot",
            "current",
            "ignored",
            "unavailable",
            "not_paid",
            "expired",
            "old_fetched",
            "future_fetched",
        ]:
            with self.subTest(state=state):
                entry, automatic = self.legacy()
                managed, managed_automatic = self.legacy()
                OperationLog.objects.create(
                    directory_entry=managed,
                    action=LEGACY_PUBLICATION_ACTION,
                    actor=self.operator,
                    reason="독립 공식 기업 자료 확인",
                )
                for item in [automatic, managed_automatic]:
                    if state != "missing_snapshot":
                        snapshot = VideoSnapshot.objects.create(
                            candidate=item.candidate,
                            available=True,
                            paid_promotion=True,
                            fetched_at=timezone.now(),
                            expires_at=timezone.now() + timedelta(days=30),
                        )
                        values = {
                            "unavailable": {"available": False},
                            "not_paid": {"paid_promotion": False},
                            "expired": {"expires_at": timezone.now() - timedelta(seconds=1)},
                            "old_fetched": {"fetched_at": timezone.now() - timedelta(days=31)},
                            "future_fetched": {"fetched_at": timezone.now() + timedelta(days=1)},
                        }.get(state)
                        if values:
                            VideoSnapshot.objects.filter(pk=snapshot.pk).update(**values)
                    if state == "ignored":
                        AdvertisingCandidate.objects.filter(pk=item.candidate_id).update(
                            status="IGNORED"
                        )
                valid = state in {"missing_snapshot", "current"}
                self.assertEqual(visible_advertisers().filter(pk=entry.pk).exists(), valid)
                self.assertEqual(visible_advertisers(entry_ids=[entry.pk]).exists(), valid)
                self.assertEqual(
                    CompanyAdvertisingEvidence.objects.filter(
                        visible_ppl_q(prefix=""),
                        pk__in=[automatic.evidence_id, managed_automatic.evidence_id],
                    ).count(),
                    2 if valid else 0,
                )
                # 독립 관리 기업은 PPL0으로 공개 가능하지만 무효 자동 영상은 상세에도 보이지 않는다.
                profile = visible_advertisers().get(pk=managed.pk)
                self.assertEqual(len(advertiser_data(profile)["evidence"]), 1 if valid else 0)
                self.assertEqual(
                    retire_legacy_automatic_profiles(self.operator, [entry.pk]),
                    0 if valid else 1,
                )
                self.assertTrue(visible_advertisers().filter(pk=managed.pk).exists())

    def test_manual_and_observed_handoff_profiles_with_zero_ppl_are_preserved(self):
        normal, automatic = self.legacy(active=False)
        OperationLog.objects.filter(
            directory_entry=normal, action=LEGACY_PUBLICATION_ACTION
        ).update(reason="사람이 독립 기업 자료 검수 후 공개")
        handed_off, _ = self.legacy(active=False, observed_key="a" * 64)
        self.assertEqual(retire_legacy_automatic_profiles(self.operator), 0)
        self.assertEqual(
            set(visible_advertisers().values_list("pk", flat=True)), {normal.pk, handed_off.pk}
        )
        self.assertEqual(automatic.policy_version, 1)

    def test_independent_human_and_member_provenance_always_preserves_company(self):
        for kind in [
            "registration",
            "edit",
            "publication",
            "manual_evidence",
            "reviewed_evidence",
            "confirmed_suggestion",
            "official_review",
            "member",
        ]:
            with self.subTest(kind=kind):
                entry, automatic = self.legacy(active=False)
                if kind in {"registration", "edit", "publication"}:
                    action = {
                        "registration": "광고주 기업 등록",
                        "edit": "광고주 기업 수정",
                        "publication": LEGACY_PUBLICATION_ACTION,
                    }[kind]
                    OperationLog.objects.create(
                        directory_entry=entry,
                        action=action,
                        reason="독립 운영 검수",
                        actor=self.operator,
                    )
                elif kind == "manual_evidence":
                    CompanyAdvertisingEvidence.objects.create(
                        entry=entry, source="OTHER", url="https://official.example/campaign"
                    )
                elif kind == "reviewed_evidence":
                    EvidenceContext.objects.create(
                        evidence=automatic.evidence,
                        company=entry,
                        candidate=automatic.candidate,
                        excerpt="사람이 검수한 관계",
                        reviewed_by=self.operator,
                        reviewed_at=timezone.now(),
                    )
                elif kind == "confirmed_suggestion":
                    BrandSuggestion.objects.create(
                        candidate=automatic.candidate,
                        company=entry,
                        brand=entry.name,
                        status="CONFIRMED",
                        evidence_excerpt="사람이 검수한 관계",
                        reviewed_by=self.operator,
                        reviewed_at=timezone.now(),
                        fetched_at=timezone.now(),
                    )
                elif kind == "official_review":
                    source = OfficialSourceCandidate.objects.create(
                        company=entry,
                        brand=entry.name,
                        digest="b" * 64,
                    )
                    review = OfficialSourceReview.objects.create(
                        candidate=source,
                        revision=0,
                        action="APPROVE",
                        payload={},
                        digest="b" * 64,
                        reason="독립 공식 자료 승인",
                        actor=self.operator,
                    )
                    source.approved_review = review
                    source.save(update_fields=["approved_review"])
                else:
                    user = get_user_model().objects.create_user(username=f"member-{self.serial}")
                    business = make_business(user, entry.name)
                    CompanyDirectoryEntry.objects.filter(pk=entry.pk).update(
                        linked_business=business
                    )
                self.assertEqual(retire_legacy_automatic_profiles(self.operator, [entry.pk]), 0)
                self.assertTrue(visible_advertisers().filter(pk=entry.pk).exists())
                self.assertFalse(
                    legacy_automatic_profiles(include_current=True).filter(pk=entry.pk).exists()
                )

    def test_three_year_purge_keeps_only_static_nonpersonal_provenance(self):
        entry, _ = self.legacy(active=False)
        old = timezone.now() - timedelta(days=365 * 4)
        original = OperationLog.objects.get(
            directory_entry=entry,
            action=LEGACY_PUBLICATION_ACTION,
            reason=LEGACY_PUBLICATION_REASON,
        )
        OperationLog.objects.filter(pk=original.pk).update(created_at=old)
        housekeeping()
        self.assertFalse(OperationLog.objects.filter(pk=original.pk).exists())
        marker = OperationLog.objects.get(
            directory_entry=entry, action=LEGACY_AUTOMATIC_ORIGIN_ACTION
        )
        self.assertEqual(
            (marker.actor_id, marker.business_id, marker.offer_id, marker.reason),
            (None, None, None, ""),
        )
        OperationLog.objects.filter(pk=marker.pk).update(created_at=old)
        human = OperationLog.objects.create(
            directory_entry=entry,
            action=LEGACY_AUTOMATIC_ORIGIN_ACTION,
            actor=self.operator,
            reason="PRIVATE HUMAN CONTENT",
        )
        OperationLog.objects.filter(pk=human.pk).update(created_at=old)
        housekeeping()
        self.assertTrue(OperationLog.objects.filter(pk=marker.pk).exists())
        self.assertFalse(OperationLog.objects.filter(pk=human.pk).exists())
        self.assertFalse(visible_advertisers().filter(pk=entry.pk).exists())
        CompanyAdvertisingEvidence.objects.create(
            entry=entry, source="OTHER", url="https://official.example/independent"
        )
        self.assertTrue(visible_advertisers().filter(pk=entry.pk).exists())
        self.assertEqual(retire_legacy_automatic_profiles(self.operator, [entry.pk]), 0)

    def test_current_profile_source_marker_survives_personal_log_ttl(self):
        entry, automatic = self.legacy()
        OperationLog.objects.filter(directory_entry=entry, action=LEGACY_PUBLICATION_ACTION).update(
            created_at=timezone.now() - timedelta(days=365 * 4)
        )
        housekeeping()
        self.assertTrue(visible_advertisers().filter(pk=entry.pk).exists())
        AutomaticEvidence.objects.filter(pk=automatic.pk).update(active=False)
        self.assertFalse(visible_advertisers().filter(pk=entry.pk).exists())
        self.assertEqual(retire_legacy_automatic_profiles(self.operator, [entry.pk]), 1)

    def test_human_management_survives_three_year_personal_audit_ttl(self):
        for action in ["광고주 기업 등록", "광고주 기업 수정", LEGACY_PUBLICATION_ACTION]:
            with self.subTest(action=action):
                entry, _ = self.legacy(active=False)
                self.assertEqual(remember_legacy_automatic_origins([entry.pk]), 1)
                human = OperationLog.objects.create(
                    directory_entry=entry,
                    action=action,
                    actor=self.operator,
                    reason="PRIVATE HUMAN REVIEW",
                )
                # 등록이 자동 공개보다 먼저였던 경우도 같은 독립 관리 사실이다.
                old = timezone.now() - timedelta(days=365 * 4)
                OperationLog.objects.filter(pk=human.pk).update(created_at=old - timedelta(days=1))
                OperationLog.objects.filter(
                    directory_entry=entry,
                    action=LEGACY_PUBLICATION_ACTION,
                    reason=LEGACY_PUBLICATION_REASON,
                ).update(created_at=old)
                housekeeping()
                self.assertFalse(OperationLog.objects.filter(pk=human.pk).exists())
                marker = OperationLog.objects.get(
                    directory_entry=entry,
                    action=LEGACY_MANUAL_ORIGIN_ACTION,
                )
                self.assertEqual(
                    (marker.actor_id, marker.business_id, marker.offer_id, marker.reason),
                    (None, None, None, ""),
                )
                OperationLog.objects.filter(pk=marker.pk).update(created_at=old)
                ordinary = OperationLog.objects.create(
                    directory_entry=entry,
                    action=LEGACY_MANUAL_ORIGIN_ACTION,
                    actor=self.operator,
                    reason="PRIVATE ORDINARY AUDIT",
                )
                OperationLog.objects.filter(pk=ordinary.pk).update(created_at=old)
                housekeeping()
                self.assertTrue(OperationLog.objects.filter(pk=marker.pk).exists())
                self.assertFalse(OperationLog.objects.filter(pk=ordinary.pk).exists())
                self.assertTrue(visible_advertisers().filter(pk=entry.pk).exists())
                self.assertEqual(retire_legacy_automatic_profiles(self.operator, [entry.pk]), 0)
                body = {
                    **PITCH_BODY,
                    "channel_id": str(self.channel.pk),
                    "client_key": str(uuid.uuid4()),
                    "delivery_consent": True,
                }
                response = self.client.post(
                    f"/api/matching/advertisers/{entry.pk}/pitch/",
                    json.dumps(body),
                    content_type="application/json",
                )
                self.assertEqual(response.status_code, 201, response.content)

    def test_source_marker_is_not_created_for_ambiguous_or_human_profiles(self):
        entry, _ = self.legacy(active=False)
        OperationLog.objects.create(
            directory_entry=entry, action="광고주 기업 등록", actor=self.operator
        )
        self.assertEqual(remember_legacy_automatic_origins([entry.pk]), 0)
        self.assertFalse(
            OperationLog.objects.filter(
                directory_entry=entry,
                action=LEGACY_AUTOMATIC_ORIGIN_ACTION,
            ).exists()
        )

    def test_retirement_keeps_existing_offers_and_inquiries_but_blocks_new_proposals(self):
        entry, automatic = self.legacy()
        offer = MatchOffer.objects.create(
            advertiser=entry,
            channel=self.channel,
            status="APPLIED",
            source="CREATOR_PITCHED",
            creator_fee=1000000,
            ppl_type="PLANNED",
            idea="이전 제안",
            available_schedule="다음 달",
        )
        inquiry = InquiryThread.objects.create(
            advertiser=entry, channel=self.channel, started_by=self.user, ppl_type="PLANNED"
        )
        message = Message.objects.create(inquiry=inquiry, author=self.user, text="이전 문의")
        AutomaticEvidence.objects.filter(pk=automatic.pk).update(active=False)
        first = self.observed(automatic.candidate, "영상 홍보명 가")
        second = self.observed(automatic.candidate, "영상 홍보명 나")
        # 공유 snapshot에 두 원문 명칭을 모두 둔다.
        VideoSnapshot.objects.filter(candidate=automatic.candidate).update(
            payload={
                "description": "영상 홍보명 가 유료광고\n영상 홍보명 나 유료광고",
                "supplemental_sources": [],
            }
        )
        self.assertEqual(retire_legacy_automatic_profiles(self.operator, [entry.pk]), 1)
        payload = self.client.get("/api/matching/home/").json()
        self.assertEqual(len(payload["feed"]["items"]), 1)
        self.assertEqual(
            {item["id"] for item in payload["feed"]["items"][0]["advertisers"]},
            {str(first.pk), str(second.pk)},
        )
        self.assertEqual(self.client.get(f"/api/matching/advertisers/{entry.pk}/").status_code, 404)
        body = {
            **PITCH_BODY,
            "channel_id": str(self.channel.pk),
            "client_key": str(uuid.uuid4()),
            "delivery_consent": True,
        }
        self.assertEqual(
            self.client.post(
                f"/api/matching/advertisers/{entry.pk}/pitch/",
                json.dumps(body),
                content_type="application/json",
            ).status_code,
            404,
        )
        self.assertEqual(self.client.get(f"/api/matching/offers/{offer.pk}/room/").status_code, 200)
        self.assertEqual(
            self.client.get(f"/api/matching/inquiries/{inquiry.pk}/room/").status_code, 200
        )
        self.assertEqual(
            self.client.post(
                f"/api/matching/inquiries/{inquiry.pk}/room/messages/",
                json.dumps({"text": "이어지는 문의", "client_key": str(uuid.uuid4())}),
                content_type="application/json",
            ).status_code,
            201,
        )
        offer.refresh_from_db()
        inquiry.refresh_from_db()
        self.assertEqual((offer.advertiser_id, inquiry.advertiser_id), (entry.pk, entry.pk))
        self.assertTrue(Message.objects.filter(pk=message.pk, inquiry=inquiry).exists())
