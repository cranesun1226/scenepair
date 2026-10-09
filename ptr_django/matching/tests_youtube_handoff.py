"""승인 가입·독립 사람 근거·같은 UUID·원문 만료의 실제 경계 회귀."""

import io
import uuid
from copy import deepcopy
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.services import withdraw_user
from automation import test_automatic as automatic_cases
from automation.automatic_services import ingest
from automation.models import AutomaticBrand, AutomaticEvidence, AutomaticObservation, VideoSnapshot
from compliance.models import BusinessVerification
from compliance.test_factories import member, verified
from config.admin_test_utils import force_admin_login

from .directory_services import ensure_business_advertiser, transition_entries
from .identity_handoff import handoff_fingerprint, handoff_intent
from .models import (
    BusinessAccount,
    CompanyDirectoryEntry,
    CompanyDirectoryLogo,
    CompanyIdentityHandoffReview,
    ContactPreference,
    MatchOffer,
    Message,
    OperationLog,
    RoomFile,
    RoomReadCursor,
)
from .tests_discovery import make_channel


@override_settings(
    ADVERTISER_AUTOMATIC_ENABLED=True,
    ADVERTISER_AUTOMATIC_PUBLISH_ENABLED=True,
    ADVERTISER_RESEARCH_ENABLED=True,
    MATCHING_EMAIL_ENABLED=False,
)
class YoutubeIdentityHandoffTests(TestCase):
    payload = automatic_cases.AutomaticTests.payload

    def setUp(self):
        if connection.vendor == "postgresql":
            with connection.cursor() as sql:
                sql.execute(
                    "SET CONSTRAINTS identity_handoff_completion, identity_handoff_review_completion DEFERRED"
                )
        automatic_cases.AutomaticTests.setUp(self)
        ingest(self.job, self.payload())
        self.source = CompanyDirectoryEntry.objects.get(origin="YOUTUBE")
        self.owner = get_user_model().objects.create_user(username="handoff-owner")
        self.business = BusinessAccount.objects.create(
            user=self.owner,
            name="독립 확인 법인",
            website="https://verified.example.test",
            status="UNVERIFIED",
            reviewed_by=self.operator,
            reviewed_at=timezone.now(),
            review_note="독립 관계·대표 권한 확인",
            login_email="owner@verified.example.test",
            representative="담당자",
            contact_phone="01012345678",
            contact_email="owner@verified.example.test",
        )
        verified(self.business)
        self.business.status = "REVIEW_APPROVED"
        self.business.save(update_fields=["status"])
        ContactPreference.objects.create(
            user=self.owner, email=self.business.login_email, email_verified=True
        )
        self.creator_user = get_user_model().objects.create_user(username="handoff-creator")
        member(self.creator_user)
        self.channel = make_channel(self.creator_user, "handoff-channel", "합성 채널")
        self.admin = Client()
        force_admin_login(self.admin, self.operator)

    def form_values(self):
        return {
            "handoff_name": "직접 확인한 브랜드A",
            "handoff_confirmed": True,
            "handoff_evidence": "독립 운영 문서 확인 참조 H-1 · 브랜드 운영 권한과 담당자 위임 확인",
            "handoff_fingerprint": handoff_fingerprint(self.source),
        }

    def link(self, *, actor=None, intent=None):
        return transition_entries(
            actor or self.operator,
            CompanyDirectoryEntry.objects.filter(pk=self.source.pk),
            "link",
            "독립 관계·권한 확인 후 기존 업무 인계",
            self.business.pk,
            handoff=intent or handoff_intent(self.source, self.business, self.form_values()),
        )

    def offer(self):
        offer = MatchOffer.objects.create(
            advertiser=self.source,
            channel=self.channel,
            status="APPLIED",
            source="CREATOR_PITCHED",
            shared_fields=["summary"],
            share_consented_at=timezone.now(),
            delivery_consented_at=timezone.now(),
        )
        message = Message.objects.create(offer=offer, side="creator", text="인계 전 대화")
        file = RoomFile.objects.create(
            offer=offer,
            message=message,
            uploader=self.creator_user,
            filename="idea.txt",
            content_type="text/plain",
            content=b"idea",
            size=4,
        )
        cursor = RoomReadCursor.objects.create(
            offer=offer, user=self.creator_user, last_read_id=message.pk
        )
        return offer, message, file, cursor

    def test_same_uuid_handoff_delivers_existing_offer_and_preserves_all_room_ids(self):
        offer, message, file, cursor = self.offer()
        source_id, key = self.source.pk, self.source.observed_identity_key
        try:
            with transaction.atomic():
                if connection.vendor == "postgresql":
                    with connection.cursor() as sql:
                        sql.execute(
                            "SET CONSTRAINTS identity_handoff_completion, identity_handoff_review_completion IMMEDIATE"
                        )
                self.assertEqual(self.link(), 1)
                if connection.vendor == "postgresql":
                    with connection.cursor() as sql:
                        sql.execute("SET CONSTRAINTS ALL IMMEDIATE")
        finally:
            # TestCase shares its outer transaction across test savepoints.
            if connection.vendor == "postgresql":
                with connection.cursor() as sql:
                    sql.execute("SET CONSTRAINTS ALL DEFERRED")
        self.source.refresh_from_db()
        offer.refresh_from_db()
        self.assertEqual((self.source.pk, self.source.observed_identity_key), (source_id, key))
        self.assertEqual(
            (self.source.origin, self.source.name, self.source.website),
            ("MANUAL", "직접 확인한 브랜드A", self.business.website),
        )
        self.assertEqual(self.source.linked_business_id, self.business.pk)
        self.assertTrue(self.source.logo_required)
        self.assertTrue(CompanyDirectoryLogo.objects.filter(entry=self.source).exists())
        self.assertIsNotNone(offer.delivered_at)
        self.assertEqual(offer.advertiser_id, source_id)
        self.assertEqual(Message.objects.get(pk=message.pk).offer_id, offer.pk)
        self.assertEqual(RoomFile.objects.get(pk=file.pk).message_id, message.pk)
        self.assertEqual(RoomReadCursor.objects.get(pk=cursor.pk).last_read_id, message.pk)
        self.assertEqual(ensure_business_advertiser(self.business).pk, source_id)
        self.assertEqual(self.link(), 0)
        self.assertEqual(CompanyIdentityHandoffReview.objects.count(), 1)
        self.assertTrue(
            OperationLog.objects.filter(
                directory_entry=self.source, action="영상 광고주 사람 검증·가입 인계"
            ).exists()
        )
        owner_client = Client(HTTP_HOST="localhost:3200")
        owner_client.force_login(self.owner)
        owner_client.cookies["porturun_business_session"] = owner_client.cookies[
            "porturun_influencer_session"
        ].value
        response = owner_client.get("/api/business/offers/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(str(offer.pk), [item["id"] for item in response.json()["offers"]])

    def test_explicit_human_confirmation_and_current_legal_proof_are_required(self):
        for change in (
            {"handoff_confirmed": False},
            {"handoff_evidence": ""},
            {"handoff_name": ""},
        ):
            with self.subTest(change=change), self.assertRaises(ValidationError):
                handoff_intent(self.source, self.business, {**self.form_values(), **change})
        BusinessVerification.objects.filter(business=self.business).update(identity_hash="")
        with self.assertRaises(ValidationError):
            self.link()
        self.assertFalse(CompanyIdentityHandoffReview.objects.exists())

    def test_direct_service_denies_viewer_unconfirmed_and_stale_target(self):
        with self.assertRaises(PermissionDenied):
            self.link(actor=self.viewer)
        with self.assertRaises(ValidationError):
            transition_entries(
                self.operator,
                CompanyDirectoryEntry.objects.filter(pk=self.source.pk),
                "link",
                "확인",
                self.business.pk,
            )
        intent = handoff_intent(self.source, self.business, self.form_values())
        CompanyDirectoryEntry.objects.filter(pk=self.source.pk).update(name="변경된 영상 명칭")
        with self.assertRaises(ValidationError):
            self.link(intent=intent)
        self.assertFalse(CompanyIdentityHandoffReview.objects.exists())

    def test_business_review_admin_claim_requires_proof_and_keeps_existing_uuid(self):
        self.business.status = "WAITLIST"
        self.business.save(update_fields=["status"])
        values = {
            "status": "REVIEW_APPROVED",
            "claim_entry": str(self.source.pk),
            "review_note": "등록증·담당자 심사 완료",
            "login_email": self.business.login_email,
        }
        url = reverse("admin:matching_businessaccount_change", args=[self.business.pk])
        response = self.admin.post(url, values)
        self.assertContains(response, "독립적인 기업 관계 근거")
        self.business.refresh_from_db()
        self.assertEqual(self.business.status, "WAITLIST")
        response = self.admin.post(url, {**values, **self.form_values()})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.business.directory_entry.pk, self.source.pk)
        self.assertEqual(CompanyIdentityHandoffReview.objects.count(), 1)

    def test_company_link_admin_requires_fingerprint_confirmation_permission_and_csrf(self):
        url = reverse("admin:matching_companydirectoryentry_operate", args=[self.source.pk, "link"])
        self.assertContains(self.admin.get(url), "독립 근거로 확인한 공개 광고주명")
        values = {"business": self.business.pk, "reason": "독립 확인", **self.form_values()}
        self.admin.post(url, values)
        self.assertFalse(CompanyIdentityHandoffReview.objects.exists())
        csrf = Client(enforce_csrf_checks=True)
        force_admin_login(csrf, self.operator)
        self.assertEqual(
            csrf.post(url, {**values, "confirm_action": "directory_link"}).status_code, 403
        )
        force_admin_login(self.admin, self.viewer)
        self.assertEqual(
            self.admin.post(url, {**values, "confirm_action": "directory_link"}).status_code, 403
        )
        force_admin_login(self.admin, self.operator)
        response = self.admin.post(url, {**values, "confirm_action": "directory_link"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(CompanyIdentityHandoffReview.objects.count(), 1)

    def test_recollection_reuses_handoff_only_and_does_not_overwrite_or_republish(self):
        self.link()
        self.source.refresh_from_db()
        transition_entries(
            self.operator,
            CompanyDirectoryEntry.objects.filter(pk=self.source.pk),
            "hide",
            "사람 검수 중",
        )
        ingest(self.job, self.payload("LMNOPQRSTUV"))
        self.source.refresh_from_db()
        self.assertEqual(
            CompanyDirectoryEntry.objects.filter(
                observed_identity_key=self.source.observed_identity_key
            ).count(),
            1,
        )
        self.assertEqual(
            AutomaticBrand.objects.get(identity_key=self.source.observed_identity_key).company_id,
            self.source.pk,
        )
        self.assertEqual(
            (self.source.name, self.source.website, self.source.status),
            ("직접 확인한 브랜드A", self.business.website, "HIDDEN"),
        )

    def test_api_expiry_preserves_independent_company_and_offer_but_deletes_source_values(self):
        offer, _, _, _ = self.offer()
        self.link()
        past = timezone.now() - timedelta(seconds=1)
        AutomaticBrand.objects.filter(company=self.source).update(expires_at=past)
        AutomaticEvidence.objects.filter(brand__company=self.source).update(expires_at=past)
        VideoSnapshot.objects.update(expires_at=past)
        call_command("expire_advertiser_research", stdout=io.StringIO())
        self.source.refresh_from_db()
        self.assertEqual(
            (self.source.name, self.source.status), ("직접 확인한 브랜드A", "PUBLISHED")
        )
        self.assertEqual(AutomaticBrand.objects.get(company=self.source).brand, "")
        edge = AutomaticEvidence.objects.get(brand__company=self.source)
        self.assertEqual(
            (edge.excerpt, edge.source_links, edge.promoted_names, edge.active), ("", [], [], False)
        )
        self.assertEqual(MatchOffer.objects.get(pk=offer.pk).advertiser_id, self.source.pk)
        self.assertTrue(CompanyIdentityHandoffReview.objects.get(company=self.source).evidence)

    def test_already_linked_business_is_rejected_without_implicit_merge(self):
        other = ensure_business_advertiser(self.business)
        with self.assertRaisesMessage(ValidationError, "이미 다른 기업에 연결"):
            self.link()
        self.source.refresh_from_db()
        self.assertEqual((self.source.origin, self.source.linked_business_id), ("YOUTUBE", None))
        self.assertEqual(self.business.directory_entry.pk, other.pk)

    def test_unlink_and_withdraw_keep_audit_and_revoke_original_member_access(self):
        self.link()
        transition_entries(
            self.operator,
            CompanyDirectoryEntry.objects.filter(pk=self.source.pk),
            "unlink",
            "인계 관계 철회",
        )
        self.source.refresh_from_db()
        self.assertEqual(
            (self.source.origin, self.source.linked_business_id, self.source.status),
            ("MANUAL", None, "HIDDEN"),
        )
        self.assertTrue(CompanyIdentityHandoffReview.objects.filter(company=self.source).exists())
        self.link()
        withdraw_user(self.owner.pk)
        self.source.refresh_from_db()
        self.assertEqual(self.source.status, "HIDDEN")

    def test_database_blocks_unreviewed_origin_change_and_audit_mutation(self):
        if connection.vendor != "postgresql":
            self.skipTest("운영 PostgreSQL 무결성")
        with self.assertRaises(IntegrityError), transaction.atomic():
            CompanyDirectoryEntry.objects.filter(pk=self.source.pk).update(
                origin="MANUAL", website=self.business.website, logo_required=True
            )
        self.link()
        for change in (
            {"origin": "YOUTUBE"},
            {"observed_identity_key": "0" * 64},
            {"logo_required": False},
        ):
            with (
                self.subTest(change=change),
                self.assertRaises(IntegrityError),
                transaction.atomic(),
            ):
                CompanyDirectoryEntry.objects.filter(pk=self.source.pk).update(**change)
        with self.assertRaises(IntegrityError), transaction.atomic():
            CompanyIdentityHandoffReview.objects.filter(company=self.source).update(evidence="변경")
        with self.assertRaises(IntegrityError), transaction.atomic():
            CompanyIdentityHandoffReview.objects.filter(company=self.source).delete()

    def test_server_alias_conflict_diagnostics_preserve_omitted_relation_without_renewing_ttl(self):
        body = self.payload()
        a = body["result"]["advertisers"][0]
        text = "브랜드A가 운영하는 브랜드B를 소개합니다. 브랜드B가 운영하는 브랜드A를 소개합니다. 브랜드C의 유료광고입니다."
        body["result"]["record"]["description"] = text
        a.update(excerpt=text, link_indexes=[])
        b = {**deepcopy(a), "name": "브랜드B"}
        c = {**deepcopy(a), "name": "브랜드C"}
        body["result"]["advertisers"] = [a, b, c]
        ingest(self.job, body)
        old_c = AutomaticEvidence.objects.get(brand__brand="브랜드C")
        prior_ttl = old_c.expires_at
        next_body = deepcopy(body)
        next_body["key"] = str(uuid.uuid4())
        next_body["result"]["advertisers"] = [a, b]
        a["aliases"] = [
            {
                "name": "브랜드B",
                "kind": "SERVICE_ALIAS",
                "source_field": "description",
                "excerpt": text,
            }
        ]
        b["aliases"] = [
            {
                "name": "브랜드A",
                "kind": "SERVICE_ALIAS",
                "source_field": "description",
                "excerpt": text,
            }
        ]
        counts = ingest(self.job, next_body)
        old_c.refresh_from_db()
        self.assertTrue(old_c.active)
        self.assertEqual(old_c.expires_at, prior_ttl)
        self.assertEqual(counts["partial"], 1)
        observation = AutomaticObservation.objects.get(candidate__video_id="ABCDEFGHIJK")
        self.assertIn(
            "cyclic_advertiser_alias", observation.payload["diagnostics"]["normalization"]
        )

    def scoped_payload(self):
        body = self.payload("LMNOPQRSTUV")
        lines = [
            "상위브랜드가 운영하는 동명브랜드의 서울 지점 유료광고 https://seoul-cafe.example/offer",
            "동명브랜드의 부산 지점 유료광고 https://busan-cafe.example/offer",
        ]
        body["result"]["record"]["description"] = "\n".join(lines)
        first = body["result"]["advertisers"][0]
        first.update(name="동명브랜드", excerpt=lines[0], link_indexes=[0], keywords=[])
        second = deepcopy(first)
        second.update(excerpt=lines[1], link_indexes=[1])
        body["result"]["advertisers"] = [first, second]
        return body

    def test_partial_homonym_update_and_role_correction_preserve_other_link_scope_ttl(self):
        body = self.scoped_payload()
        self.assertEqual(ingest(self.job, body)["completed"], 2)
        edges = {
            edge.source_links[0]["url"]: edge
            for edge in AutomaticEvidence.objects.filter(candidate__video_id="LMNOPQRSTUV")
        }
        seoul = edges["https://seoul-cafe.example/offer"]
        busan = edges["https://busan-cafe.example/offer"]
        seoul_ttl, busan_ttl, busan_verified = seoul.expires_at, busan.expires_at, busan.verified_at
        refreshed = deepcopy(body)
        refreshed["key"] = str(uuid.uuid4())
        refreshed["result"]["record"]["fetched_at"] = timezone.now().isoformat()
        refreshed["result"]["advertisers"] = refreshed["result"]["advertisers"][:1]
        refreshed["result"]["diagnostics"] = {"rejected_count": 1}
        counts = ingest(self.job, refreshed)
        seoul.refresh_from_db()
        busan.refresh_from_db()
        self.assertEqual((counts["completed"], counts["partial"]), (1, 1))
        self.assertTrue(seoul.active and busan.active)
        self.assertGreater(seoul.expires_at, seoul_ttl)
        self.assertEqual((busan.expires_at, busan.verified_at), (busan_ttl, busan_verified))
        refreshed["key"] = str(uuid.uuid4())
        refreshed["result"]["record"]["fetched_at"] = timezone.now().isoformat()
        refreshed["result"]["advertisers"][0]["kind"] = "SELF_PROMO"
        ingest(self.job, refreshed)
        seoul.refresh_from_db()
        busan.refresh_from_db()
        self.assertFalse(seoul.active)
        self.assertTrue(busan.active)
        self.assertEqual((busan.expires_at, busan.verified_at), (busan_ttl, busan_verified))

    def test_partial_explicit_alias_restructures_only_its_resolved_link_scope(self):
        body = self.scoped_payload()
        ingest(self.job, body)
        prior = {
            edge.source_links[0]["url"]: edge
            for edge in AutomaticEvidence.objects.filter(candidate__video_id="LMNOPQRSTUV")
        }
        busan_ttl = prior["https://busan-cafe.example/offer"].expires_at
        refreshed = deepcopy(body)
        refreshed["key"] = str(uuid.uuid4())
        refreshed["result"]["record"]["fetched_at"] = timezone.now().isoformat()
        parent = refreshed["result"]["advertisers"][0]
        parent.update(
            name="상위브랜드",
            aliases=[
                {
                    "name": "동명브랜드",
                    "kind": "SERVICE_ALIAS",
                    "source_field": "description",
                    "excerpt": parent["excerpt"],
                }
            ],
        )
        refreshed["result"]["advertisers"] = [parent]
        refreshed["result"]["diagnostics"] = {"rejected_count": 1}
        ingest(self.job, refreshed)
        for edge in prior.values():
            edge.refresh_from_db()
        self.assertFalse(prior["https://seoul-cafe.example/offer"].active)
        self.assertTrue(prior["https://busan-cafe.example/offer"].active)
        self.assertEqual(prior["https://busan-cafe.example/offer"].expires_at, busan_ttl)
        self.assertTrue(
            AutomaticEvidence.objects.get(
                candidate__video_id="LMNOPQRSTUV", brand__brand="상위브랜드"
            ).active
        )

    def test_partial_linkless_alias_does_not_retire_ambiguous_homonym_profiles(self):
        body = self.scoped_payload()
        ingest(self.job, body)
        prior = list(AutomaticEvidence.objects.filter(candidate__video_id="LMNOPQRSTUV"))
        ttls = {edge.pk: edge.expires_at for edge in prior}
        refreshed = deepcopy(body)
        refreshed["key"] = str(uuid.uuid4())
        refreshed["result"]["record"]["fetched_at"] = timezone.now().isoformat()
        parent = refreshed["result"]["advertisers"][0]
        parent.update(
            name="상위브랜드",
            link_indexes=[],
            aliases=[
                {
                    "name": "동명브랜드",
                    "kind": "SERVICE_ALIAS",
                    "source_field": "description",
                    "excerpt": parent["excerpt"],
                }
            ],
        )
        refreshed["result"]["advertisers"] = [parent]
        refreshed["result"]["diagnostics"] = {"rejected_count": 1}
        ingest(self.job, refreshed)
        for edge in prior:
            edge.refresh_from_db()
            self.assertTrue(edge.active)
            self.assertEqual(edge.expires_at, ttls[edge.pk])

    def test_partial_product_path_change_replaces_same_unique_channel_host_profile(self):
        body = self.payload("LMNOPQRSTUV")
        text = "단일브랜드의 유료광고 https://scope.example/old https://scope.example/new"
        body["result"]["record"]["description"] = text
        item = body["result"]["advertisers"][0]
        item.update(name="단일브랜드", excerpt=text, link_indexes=[0])
        ingest(self.job, body)
        prior = AutomaticEvidence.objects.get(candidate__video_id="LMNOPQRSTUV")
        company_id = prior.brand.company_id
        refreshed = deepcopy(body)
        refreshed["key"] = str(uuid.uuid4())
        refreshed["result"]["record"]["fetched_at"] = timezone.now().isoformat()
        refreshed["result"]["advertisers"][0].update(link_indexes=[1], kind="UNKNOWN")
        refreshed["result"]["diagnostics"] = {"rejected_count": 1}
        ingest(self.job, refreshed)
        prior.refresh_from_db()
        self.assertFalse(prior.active)
        self.assertEqual(prior.brand.company_id, company_id)
        self.assertEqual(
            AutomaticEvidence.objects.filter(candidate__video_id="LMNOPQRSTUV").count(), 1
        )
