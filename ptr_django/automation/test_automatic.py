"""영상 1개:광고주 여러 개 계약과 출처·공개·감사 회귀."""

import io
import uuid
from copy import deepcopy
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.test import TestCase, override_settings
from django.utils import timezone

from matching.directory_services import transition_entries, validate_link
from matching.models import (
    AdvertisingCandidate,
    CompanyDirectoryEntry,
    CompanyDirectoryLogo,
)

from .automatic_contract import fingerprint
from .automatic_services import ingest, schedule_if_due, supply_totals
from .collection import claim, control_job, report_capabilities, start_job
from .models import (
    AutomaticBrand,
    AutomaticDecision,
    AutomaticEvidence,
    AutomaticIdentityAnchor,
    AutomaticObservation,
    CollectionBatch,
    CollectionJob,
    EvidenceContext,
)
from .tests import ResearchTests
from .youtube_advertiser_contract import (
    VERSION,
    extract_source_links,
    observed_identity,
    safe_source_url,
)


@override_settings(
    ADVERTISER_AUTOMATIC_ENABLED=True,
    ADVERTISER_AUTOMATIC_PUBLISH_ENABLED=True,
    ADVERTISER_RESEARCH_ENABLED=True,
)
class AutomaticTests(TestCase):
    def setUp(self):
        ResearchTests.setUp(self)
        self.job = CollectionJob.objects.create(
            requested_by=self.operator,
            kind="automatic",
            options={"version": VERSION, "min_views": 10000},
        )

    def payload(self, video_id="ABCDEFGHIJK"):
        text = "브랜드A의 유료광고를 포함합니다. 브랜드A 구매 혜택 https://brand.example/buy?token=private"
        return {
            "key": str(uuid.uuid4()),
            "result": {
                "version": VERSION,
                "model": "gpt-6-luna",
                "record": {
                    "video_id": video_id,
                    "url": "https://www.youtube.com/watch?v=" + video_id,
                    "available": True,
                    "paid_promotion": True,
                    "views": 20000,
                    "fetched_at": timezone.now().isoformat(),
                    "title": "새로운 하루",
                    "description": text,
                    "channel_name": "채널A",
                    "channel_id": "owner-channel",
                    "published_on": "2026-09-01",
                },
                "advertisers": [
                    {
                        "name": "브랜드A",
                        "product": "",
                        "kind": "PROMOTION",
                        "source_field": "description",
                        "excerpt": text,
                        "link_indexes": [0],
                        "aliases": [],
                        "keywords": ["구매 혜택"],
                    }
                ],
                "reason": "",
            },
        }

    promotion_payload = payload

    def test_ninth_verified_creator_comment_is_accepted_as_evidence(self):
        body = self.payload()
        record = body["result"]["record"]
        text = "브랜드A의 유료광고입니다."
        record["supplemental_sources"] = [
            {
                "kind": "creator_comment",
                "text": text,
                "author_channel_id": record["channel_id"],
                "video_id": record["video_id"],
                "comment_id": str(i),
                "checked_at": record["fetched_at"],
            }
            for i in range(9)
        ]
        item = body["result"]["advertisers"][0]
        item.update(source_field="creator_comment:8", excerpt=text, link_indexes=[], kind="PAID")
        ingest(self.job, body)
        self.assertTrue(AutomaticEvidence.objects.filter(source_field="creator_comment:8").exists())

    def caps(self):
        return {
            "policy_version": 2,
            "automatic_ready": True,
            "advertiser_identity_version": VERSION,
            "refresh_feed_version": 1,
            "paid_discovery_version": 1,
        }

    def test_canonical_supply_uses_receipt_identity_and_replay_does_not_add_supply(self):
        first = self.payload()
        counts = ingest(self.job, first)
        self.assertEqual((counts["newly_public_videos"], counts["new_relations"]), (1, 1))
        self.assertEqual(ingest(self.job, first), counts)
        second = self.payload("SECONDVID12")
        other_counts = ingest(self.job, second)
        self.assertEqual(other_counts["newly_public_videos"], 1)
        self.assertEqual(counts, other_counts)
        self.assertEqual(
            supply_totals(CollectionBatch.objects.filter(job=self.job)),
            {
                "newly_acquired_videos": 2,
                "newly_public_videos": 2,
                "updated_public_videos": 0,
                "new_relations": 2,
            },
        )
        update = self.payload()
        refreshed = ingest(self.job, update)
        self.assertEqual(
            (
                refreshed["newly_public_videos"],
                refreshed["updated_public_videos"],
                refreshed["new_relations"],
            ),
            (0, 1, 0),
        )

    def test_supply_reactivation_is_new_public_but_existing_relation(self):
        ingest(self.job, self.payload())
        AutomaticEvidence.objects.update(active=False)
        counts = ingest(self.job, self.payload())
        self.assertEqual(
            (
                counts["newly_public_videos"],
                counts["updated_public_videos"],
                counts["new_relations"],
            ),
            (1, 0, 0),
        )

    def test_no_supply_when_publication_disabled(self):
        with override_settings(ADVERTISER_AUTOMATIC_PUBLISH_ENABLED=False):
            counts = ingest(self.job, self.payload())
        self.assertEqual((counts["newly_public_videos"], counts["new_relations"]), (0, 0))

    def test_brand_and_public_video_need_no_company_site_logo_or_cash_claim(self):
        counts = ingest(self.job, self.payload())
        self.assertEqual(counts["completed"], 1)
        self.assertEqual(counts["videos"], 1)
        entry = CompanyDirectoryEntry.objects.get(origin="YOUTUBE")
        self.assertEqual(
            (entry.name, entry.website, entry.status, entry.logo_required),
            ("브랜드A", "", "PUBLISHED", False),
        )
        self.assertFalse(CompanyDirectoryLogo.objects.filter(entry=entry).exists())
        self.assertEqual(
            AutomaticEvidence.objects.get().source_links,
            [{"url": "https://brand.example/buy", "source": "DESCRIPTION"}],
        )
        self.assertEqual(AutomaticEvidence.objects.get().promoted_names, ["브랜드A"])

    def test_multiple_independent_advertisers_share_one_video_and_separate_profiles(self):
        body = self.payload()
        second = deepcopy(body["result"]["advertisers"][0])
        second.update(name="브랜드B", excerpt="브랜드B의 홍보 혜택을 확인하세요.", link_indexes=[])
        body["result"]["record"]["description"] += "\n" + second["excerpt"]
        body["result"]["advertisers"].append(second)
        self.assertEqual(ingest(self.job, body)["completed"], 2)
        self.assertEqual(AdvertisingCandidate.objects.filter(video_id="ABCDEFGHIJK").count(), 1)
        self.assertEqual(AutomaticEvidence.objects.count(), 2)
        self.assertEqual(CompanyDirectoryEntry.objects.filter(origin="YOUTUBE").count(), 2)

    def test_two_videos_accumulate_under_same_exact_brand_and_link_scope(self):
        ingest(self.job, self.payload())
        ingest(self.job, self.payload("LMNOPQRSTUV"))
        self.assertEqual(CompanyDirectoryEntry.objects.filter(origin="YOUTUBE").count(), 1)
        self.assertEqual(AutomaticBrand.objects.count(), 1)
        self.assertEqual(AutomaticEvidence.objects.count(), 2)

    def test_duplicate_role_payload_keeps_grounded_public_candidate_and_is_partial(self):
        for reverse in (False, True):
            with self.subTest(reverse=reverse):
                body = self.payload()
                public = body["result"]["advertisers"][0]
                affiliate_text = "브랜드A의 제휴 수수료 안내 https://affiliate.example/code"
                body["result"]["record"]["description"] += "\n" + affiliate_text
                affiliate = {
                    **deepcopy(public),
                    "kind": "AFFILIATE",
                    "excerpt": affiliate_text,
                    "link_indexes": [1],
                }
                body["result"]["advertisers"] = (
                    [public, affiliate] if reverse else [affiliate, public]
                )
                counts = ingest(self.job, body)
                self.assertEqual((counts["completed"], counts["partial"]), (1, 1))
                self.assertEqual(ingest(self.job, body), counts)
                self.assertEqual(AutomaticEvidence.objects.count(), 1)
                edge = AutomaticEvidence.objects.get()
                self.assertTrue(edge.active)
                self.assertEqual(
                    edge.source_links,
                    [{"url": "https://brand.example/buy", "source": "DESCRIPTION"}],
                )
                observation = AutomaticObservation.objects.get()
                self.assertEqual(observation.state, "PARTIAL")
                self.assertEqual(
                    observation.payload["diagnostics"]["normalization"],
                    ["conflicting_duplicate_advertiser_role"],
                )
                self.assertEqual(
                    AutomaticDecision.objects.get(receipt__key=body["key"]).state, "PARTIAL"
                )

    def test_same_name_disjoint_scopes_create_two_profiles_for_one_video_and_are_partial(self):
        first = "브랜드A 서울 매장 할인 https://seoul-cafe.example/offer"
        second = "브랜드A 부산 매장 예약 https://busan-cafe.example/offer"
        identities = None
        for reverse in (False, True):
            with self.subTest(reverse=reverse):
                body = self.payload()
                body["result"]["record"]["description"] = first + "\n" + second
                base = body["result"]["advertisers"][0]
                rows = [
                    {**deepcopy(base), "excerpt": first, "link_indexes": [0], "keywords": ["할인"]},
                    {
                        **deepcopy(base),
                        "excerpt": second,
                        "link_indexes": [1],
                        "keywords": ["예약"],
                    },
                ]
                body["result"]["advertisers"] = rows[::-1] if reverse else rows
                counts = ingest(self.job, body)
                self.assertEqual(
                    (counts["completed"], counts["videos"], counts["partial"]), (2, 1, 1)
                )
                self.assertEqual(ingest(self.job, body), counts)
                self.assertEqual(AdvertisingCandidate.objects.count(), 1)
                self.assertEqual(AutomaticEvidence.objects.filter(active=True).count(), 2)
                profiles = set(
                    CompanyDirectoryEntry.objects.filter(origin="YOUTUBE").values_list(
                        "id", flat=True
                    )
                )
                self.assertEqual(len(profiles), 2)
                if identities is not None:
                    self.assertEqual(profiles, identities)
                identities = profiles
                self.assertEqual(
                    {
                        tuple(link["url"] for link in edge.source_links)
                        for edge in AutomaticEvidence.objects.all()
                    },
                    {("https://seoul-cafe.example/offer",), ("https://busan-cafe.example/offer",)},
                )
                observation = AutomaticObservation.objects.get()
                self.assertEqual(observation.state, "PARTIAL")
                self.assertEqual(
                    observation.payload["diagnostics"]["normalization"],
                    ["ambiguous_same_name_scope"],
                )
                self.assertEqual(
                    AutomaticDecision.objects.get(receipt__key=body["key"]).state, "PARTIAL"
                )

    def test_query_tokens_never_change_identity_or_appear_in_public_links(self):
        first, second = self.payload(), self.payload("LMNOPQRSTUV")
        second["result"]["record"]["description"] = second["result"]["record"][
            "description"
        ].replace("token=private", "signature=other")
        second["result"]["advertisers"][0]["excerpt"] = second["result"]["record"]["description"]
        ingest(self.job, first)
        ingest(self.job, second)
        self.assertEqual(AutomaticBrand.objects.count(), 1)
        self.assertTrue(
            all("?" not in item.source_links[0]["url"] for item in AutomaticEvidence.objects.all())
        )

    def test_linkless_brand_repeats_within_channel_and_separates_other_channel(self):
        for video_id, channel in (
            ("ABCDEFGHIJK", "channel-a"),
            ("LMNOPQRSTUV", "channel-a"),
            ("WXYZabcdefg", "channel-b"),
        ):
            body = self.payload(video_id)
            body["result"]["record"]["channel_id"] = channel
            body["result"]["advertisers"][0]["link_indexes"] = []
            ingest(self.job, body)
        self.assertEqual(CompanyDirectoryEntry.objects.filter(origin="YOUTUBE").count(), 2)
        self.assertEqual(AutomaticEvidence.objects.count(), 3)

    def test_product_path_and_extra_link_preserve_profile_id(self):
        first = self.payload()
        ingest(self.job, first)
        original = AutomaticBrand.objects.get().company_id
        body = self.payload("LMNOPQRSTUV")
        body["result"]["record"]["description"] = (
            "브랜드A 홍보 https://brand.example/other-product?id=5 https://other.example/brand"
        )
        body["result"]["advertisers"][0].update(
            excerpt=body["result"]["record"]["description"], link_indexes=[0, 1]
        )
        ingest(self.job, body)
        self.assertEqual(CompanyDirectoryEntry.objects.filter(origin="YOUTUBE").count(), 1)
        self.assertEqual(AutomaticBrand.objects.get().company_id, original)

    def test_partial_analysis_preserves_unchanged_prior_edge_without_extending_ttl(self):
        ingest(self.job, self.payload())
        original = AutomaticEvidence.objects.get()
        body = self.payload()
        body["result"]["advertisers"] = []
        body["result"]["diagnostics"] = {"rejected_count": 1}
        ingest(self.job, body)
        original.refresh_from_db()
        self.assertTrue(original.active)
        self.assertLess(
            original.verified_at,
            timezone.datetime.fromisoformat(body["result"]["record"]["fetched_at"]),
        )
        next_body = self.payload()
        next_body["result"]["advertisers"] = []
        ingest(self.job, next_body)
        original.refresh_from_db()
        # 정상 빈 판정도 미식별 상태다. 동일한 원문 근거는 원래 기한까지 보존한다.
        self.assertTrue(original.active)

    def test_partial_analysis_does_not_keep_now_ineligible_relation(self):
        ingest(self.job, self.payload())
        body = self.payload()
        body["result"]["record"]["default_audio_language"] = "en"
        body["result"]["advertisers"] = []
        body["result"]["diagnostics"] = {"rejected_count": 1}
        ingest(self.job, body)
        self.assertFalse(AutomaticEvidence.objects.get().active)

    def test_acquired_unidentified_video_has_its_own_idempotent_supply_count(self):
        body = self.payload()
        body["result"]["advertisers"] = []
        body["result"]["reason"] = "advertiser_unidentified"
        counts = ingest(self.job, body)
        self.assertEqual((counts["newly_acquired_videos"], counts["newly_public_videos"]), (1, 0))
        self.assertEqual(ingest(self.job, body), counts)
        self.assertEqual(CollectionBatch.objects.count(), 1)
        next_body = self.payload()
        next_counts = ingest(self.job, next_body)
        self.assertEqual(
            (next_counts["newly_acquired_videos"], next_counts["newly_public_videos"]), (0, 1)
        )

    def test_explicit_paid_title_is_visible_and_ambiguous_title_is_rejected(self):
        from matching.advertisers import public_advertiser_ids

        body = self.payload()
        body["result"]["record"].update(title="브랜드A [유료광고]", description="")
        body["result"]["advertisers"][0].update(
            source_field="title", excerpt="브랜드A [유료광고]", kind="PAID", link_indexes=[]
        )
        ingest(self.job, body)
        self.assertEqual(
            list(public_advertiser_ids().values_list("pk", flat=True)),
            [AutomaticBrand.objects.get().company_id],
        )
        ambiguous = self.payload("TITLEVIDEO1")
        ambiguous["result"]["record"].update(
            title="브랜드A 브랜드B 비교 [유료광고]", description=""
        )
        ambiguous["result"]["advertisers"][0].update(
            source_field="title",
            excerpt=ambiguous["result"]["record"]["title"],
            kind="PAID",
            link_indexes=[],
        )
        with self.assertRaises(ValidationError):
            ingest(self.job, ambiguous)

    def test_description_first_partial_preserves_unchanged_omitted_brand(self):
        ingest(self.job, self.payload())
        original = AutomaticEvidence.objects.get()
        expires, verified = original.expires_at, original.verified_at
        body = self.payload()
        body["result"]["advertisers"] = []
        body["result"]["diagnostics"] = {"comments": {"scope": "deferred"}}
        ingest(self.job, body)
        original.refresh_from_db()
        self.assertTrue(original.active)
        self.assertEqual((original.expires_at, original.verified_at), (expires, verified))
        body = self.payload()
        body["result"]["record"]["description"] = "홍보 원문이 삭제됐습니다."
        body["result"]["advertisers"] = []
        ingest(self.job, body)
        original.refresh_from_db()
        self.assertFalse(original.active)

    def test_partial_reclassification_replaces_only_accounted_advertiser(self):
        first = self.payload()
        second = deepcopy(first["result"]["advertisers"][0])
        second.update(name="브랜드B", excerpt="브랜드B의 홍보 혜택을 확인하세요.", link_indexes=[])
        first["result"]["record"]["description"] += "\n" + second["excerpt"]
        first["result"]["advertisers"].append(second)
        for kind in ("SELF_PROMO", "RETAILER", "UNKNOWN"):
            with self.subTest(kind=kind):
                current = deepcopy(first)
                current["key"] = str(uuid.uuid4())
                current["result"]["record"]["fetched_at"] = timezone.now().isoformat()
                ingest(self.job, current)
                refreshed = deepcopy(current)
                refreshed["key"] = str(uuid.uuid4())
                refreshed["result"]["record"]["fetched_at"] = timezone.now().isoformat()
                refreshed["result"]["advertisers"] = [
                    {**refreshed["result"]["advertisers"][0], "kind": kind}
                ]
                refreshed["result"]["diagnostics"] = {"comments": {"errors": ["network_error"]}}
                ingest(self.job, refreshed)
                self.assertFalse(AutomaticEvidence.objects.get(brand__brand="브랜드A").active)
                self.assertTrue(AutomaticEvidence.objects.get(brand__brand="브랜드B").active)

    def test_partial_alias_restructure_does_not_preserve_old_representative(self):
        body = self.payload()
        description = (
            "브랜드B의 서비스 브랜드A를 소개합니다. 브랜드A 구매 혜택 https://brand.example/buy"
        )
        body["result"]["record"]["description"] = description
        body["result"]["advertisers"][0]["excerpt"] = description
        ingest(self.job, body)
        replacement = deepcopy(body)
        replacement["key"] = str(uuid.uuid4())
        replacement["result"]["record"]["fetched_at"] = timezone.now().isoformat()
        replacement["result"]["advertisers"][0].update(
            name="브랜드B",
            aliases=[
                {
                    "name": "브랜드A",
                    "kind": "SERVICE_ALIAS",
                    "source_field": "description",
                    "excerpt": description,
                }
            ],
        )
        replacement["result"]["diagnostics"] = {"rejected_count": 1}
        ingest(self.job, replacement)
        self.assertFalse(AutomaticEvidence.objects.get(brand__brand="브랜드A").active)
        current = AutomaticEvidence.objects.get(brand__brand="브랜드B")
        self.assertTrue(current.active)
        self.assertEqual(current.promoted_names, ["브랜드B", "브랜드A"])

    def test_video_invalidity_deactivates_dual_reviewed_relation_without_deleting_audit(self):
        for values in (
            {"available": False},
            {"paid_promotion": False},
            {"views": 9999},
            {"default_audio_language": "en"},
        ):
            with self.subTest(values=values):
                ingest(self.job, self.payload())
                automatic = AutomaticEvidence.objects.get()
                reviewed, _ = EvidenceContext.objects.get_or_create(
                    evidence=automatic.evidence,
                    defaults={
                        "candidate": automatic.candidate,
                        "company": automatic.brand.company,
                        "kind": "PAID",
                        "excerpt": automatic.excerpt,
                        "reviewed_by": self.operator,
                        "reviewed_at": timezone.now(),
                    },
                )
                body = self.payload()
                body["result"]["record"].update(values)
                body["result"]["advertisers"] = []
                ingest(self.job, body)
                automatic.refresh_from_db()
                self.assertFalse(automatic.active)
                self.assertTrue(EvidenceContext.objects.filter(pk=reviewed.pk).exists())
                reviewed.refresh_from_db()
                self.assertEqual(reviewed.reviewed_by, self.operator)

    def test_partial_analysis_does_not_preserve_removed_original_text(self):
        ingest(self.job, self.payload())
        body = self.payload()
        body["result"]["record"]["description"] = "새로운 설명"
        body["result"]["advertisers"] = []
        body["result"]["diagnostics"] = {"rejected_count": 1}
        ingest(self.job, body)
        self.assertFalse(AutomaticEvidence.objects.get().active)

    def test_minimal_unavailable_refresh_deactivates_without_channel(self):
        ingest(self.job, self.payload())
        body = {
            "key": str(uuid.uuid4()),
            "result": {
                "version": VERSION,
                "model": "gpt-6-luna",
                "record": {
                    "video_id": "ABCDEFGHIJK",
                    "url": "https://www.youtube.com/watch?v=ABCDEFGHIJK",
                    "available": False,
                    "fetched_at": timezone.now().isoformat(),
                },
                "advertisers": [],
            },
        }
        self.assertEqual(ingest(self.job, body)["held"], 1)
        self.assertFalse(AutomaticEvidence.objects.get().active)

    def test_old_video_cannot_shorten_recent_brand_verification_ttl(self):
        ingest(self.job, self.payload())
        original = AutomaticBrand.objects.get()
        body = self.payload("LMNOPQRSTUV")
        body["result"]["record"]["fetched_at"] = (timezone.now() - timedelta(days=29)).isoformat()
        ingest(self.job, body)
        refreshed = AutomaticBrand.objects.get()
        self.assertEqual(refreshed.expires_at, original.expires_at)
        self.assertEqual(refreshed.verified_at, original.verified_at)

    def test_server_policy_rechecks_views_and_language_before_publication(self):
        for values in ({"views": 9999}, {"default_audio_language": "en"}):
            body = self.payload()
            body["result"]["record"].update(values)
            self.assertEqual(ingest(self.job, body)["held"], 1)
        self.assertFalse(CompanyDirectoryEntry.objects.filter(origin="YOUTUBE").exists())

    def test_added_anchor_survives_raw_expiry_and_restores_same_profile_id(self):
        ingest(self.job, self.payload())
        original = AutomaticBrand.objects.get().company_id
        body = self.payload("LMNOPQRSTUV")
        record = body["result"]["record"]
        record["description"] += " https://second.example/brand"
        body["result"]["advertisers"][0].update(excerpt=record["description"], link_indexes=[0, 1])
        ingest(self.job, body)
        past = timezone.now() - timedelta(seconds=1)
        AutomaticBrand.objects.update(expires_at=past)
        AutomaticEvidence.objects.update(expires_at=past)
        call_command("expire_advertiser_research", stdout=io.StringIO())
        self.assertEqual(
            CompanyDirectoryEntry.objects.get(pk=original).name, "영상 광고주 확인 필요"
        )
        body = self.payload("WXYZabcdefg")
        body["result"]["record"]["description"] = "브랜드A 홍보 https://second.example/new-product"
        body["result"]["advertisers"][0]["excerpt"] = body["result"]["record"]["description"]
        ingest(self.job, body)
        self.assertEqual(AutomaticBrand.objects.get().company_id, original)
        self.assertEqual(CompanyDirectoryEntry.objects.get(pk=original).name, "브랜드A")
        self.assertTrue(AutomaticIdentityAnchor.objects.filter(company_id=original).exists())

    def test_linkless_to_linked_and_missing_link_retain_single_unambiguous_profile(self):
        first = self.payload()
        first["result"]["advertisers"][0]["link_indexes"] = []
        ingest(self.job, first)
        original = AutomaticBrand.objects.get().company_id
        ingest(self.job, self.payload("LMNOPQRSTUV"))
        third = self.payload("WXYZabcdefg")
        third["result"]["advertisers"][0]["link_indexes"] = []
        ingest(self.job, third)
        self.assertEqual(CompanyDirectoryEntry.objects.filter(origin="YOUTUBE").count(), 1)
        self.assertEqual(AutomaticBrand.objects.get().company_id, original)

    def test_conflicting_anchors_never_merge_existing_profiles(self):
        first, second = self.payload(), self.payload("LMNOPQRSTUV")
        second["result"]["record"]["description"] = "브랜드A 홍보 https://other.example/buy"
        second["result"]["advertisers"][0]["excerpt"] = second["result"]["record"]["description"]
        ingest(self.job, first)
        ingest(self.job, second)
        original_ids = set(
            CompanyDirectoryEntry.objects.filter(origin="YOUTUBE").values_list("pk", flat=True)
        )
        combined = self.payload("WXYZabcdefg")
        combined["result"]["record"]["description"] += " https://other.example/buy"
        combined["result"]["advertisers"][0].update(
            excerpt=combined["result"]["record"]["description"], link_indexes=[0, 1]
        )
        ingest(self.job, combined)
        self.assertEqual(CompanyDirectoryEntry.objects.filter(origin="YOUTUBE").count(), 3)
        self.assertTrue(
            original_ids.issubset(
                set(
                    CompanyDirectoryEntry.objects.filter(origin="YOUTUBE").values_list(
                        "pk", flat=True
                    )
                )
            )
        )

    def test_same_name_shared_host_tenants_are_not_merged(self):
        for video_id, path in (("ABCDEFGHIJK", "tenant-a"), ("LMNOPQRSTUV", "tenant-b")):
            body = self.payload(video_id)
            record = body["result"]["record"]
            record["description"] = "브랜드A 홍보 혜택 https://shared.example/" + path
            record["channel_id"] = path
            body["result"]["advertisers"][0]["excerpt"] = record["description"]
            ingest(self.job, body)
        self.assertEqual(CompanyDirectoryEntry.objects.filter(origin="YOUTUBE").count(), 2)

    def test_existing_manual_legal_profile_is_never_merged_by_brand_name(self):
        existing = CompanyDirectoryEntry.objects.create(
            name="브랜드A", website="https://brand.example"
        )
        ingest(self.job, self.payload())
        self.assertEqual(CompanyDirectoryEntry.objects.filter(name="브랜드A").count(), 2)
        self.assertNotEqual(AutomaticBrand.objects.get().company_id, existing.pk)
        existing.refresh_from_db()
        self.assertEqual(existing.origin, "MANUAL")

    def test_brand_prefix_and_shared_link_never_collapse_independent_names(self):
        body = self.payload()
        body["result"]["record"]["description"] = (
            "아정당 유료광고 아정당모바일 홍보 https://shared.example/"
        )
        first = body["result"]["advertisers"][0]
        first.update(name="아정당", excerpt=body["result"]["record"]["description"])
        second = deepcopy(first)
        second["name"] = "아정당모바일"
        body["result"]["advertisers"].append(second)
        ingest(self.job, body)
        self.assertEqual(AutomaticEvidence.objects.count(), 2)
        self.assertEqual(CompanyDirectoryEntry.objects.filter(origin="YOUTUBE").count(), 2)

    def test_explicit_brand_product_is_preserved_under_representative(self):
        body = self.payload()
        excerpt = "브랜드A의 공식 온라인몰 서비스B입니다."
        body["result"]["record"]["description"] += "\n" + excerpt
        body["result"]["advertisers"][0]["aliases"] = [
            {
                "name": "서비스B",
                "kind": "SERVICE_ALIAS",
                "source_field": "description",
                "excerpt": excerpt,
            }
        ]
        ingest(self.job, body)
        self.assertEqual(AutomaticEvidence.objects.get().promoted_names, ["브랜드A", "서비스B"])
        self.assertEqual(CompanyDirectoryEntry.objects.filter(origin="YOUTUBE").count(), 1)

    def test_alias_requires_both_original_names_in_same_grounded_source(self):
        body = self.payload()
        excerpt = "서비스B를 소개합니다."
        body["result"]["record"]["description"] += "\n" + excerpt
        body["result"]["advertisers"][0]["aliases"] = [
            {
                "name": "서비스B",
                "kind": "SERVICE_ALIAS",
                "source_field": "description",
                "excerpt": excerpt,
            }
        ]
        with self.assertRaises(ValidationError):
            ingest(self.job, body)
        self.assertFalse(AutomaticEvidence.objects.exists())

    def test_retailer_affiliate_self_and_unknown_are_observations_not_public_advertisers(self):
        for kind in ("RETAILER", "AFFILIATE", "SELF_PROMO", "UNKNOWN"):
            body = self.payload()
            body["result"]["advertisers"][0]["kind"] = kind
            self.assertEqual(ingest(self.job, body)["held"], 1)
            self.assertEqual(
                AutomaticObservation.objects.get().payload["advertisers"][0]["kind"], kind
            )
        self.assertFalse(AutomaticEvidence.objects.exists())
        self.assertFalse(CompanyDirectoryEntry.objects.filter(origin="YOUTUBE").exists())

    def test_mixed_video_keeps_individual_outcomes_and_partial_reason(self):
        body = self.payload()
        second = deepcopy(body["result"]["advertisers"][0])
        second.update(
            name="판매처B",
            kind="RETAILER",
            excerpt="판매처B에서 구입할 수 있습니다.",
            link_indexes=[],
        )
        body["result"]["record"]["description"] += "\n" + second["excerpt"]
        body["result"]["advertisers"].append(second)
        body["result"]["reason"] = "invalid_advertiser"
        body["result"]["diagnostics"] = {"rejected_count": 1}
        ingest(self.job, body)
        observation = AutomaticObservation.objects.get()
        self.assertEqual(
            (observation.state, observation.reason), ("PARTIAL", "partial_advertisers")
        )
        self.assertEqual(
            [item["state"] for item in observation.payload["advertisers"]], ["VERIFIED", "HELD"]
        )

    def test_claim_upgrades_previous_checkpoint_without_discarding_history(self):
        self.job.options = {"version": 1}
        self.job.checkpoint = {"run_id": str(uuid.uuid4())}
        self.job.save()
        report_capabilities(self.caps())
        current = claim(self.caps())
        self.assertEqual(current["options"]["version"], VERSION)
        self.assertEqual(current["checkpoint"], self.job.checkpoint)

    def test_retired_enrichment_cannot_start_resume_or_claim(self):
        with self.assertRaises(ValidationError):
            start_job(self.operator)
        self.job.active_key = None
        self.job.save()
        old = CollectionJob.objects.create(requested_by=self.operator, kind="enrich")
        self.assertIsNone(claim(self.caps()))
        old.refresh_from_db()
        self.assertEqual(
            (old.status, old.reason, old.active_key, old.lease_token),
            ("STOPPED", "retired_workflow", None, None),
        )
        with self.assertRaises(ValidationError):
            control_job(self.operator, old.pk, "resume")

    def test_new_v1_result_rejected_but_accepted_v1_receipt_can_replay(self):
        body = self.payload()
        body["result"]["version"] = 1
        with self.assertRaises(ValidationError):
            ingest(self.job, body)
        counts = {"completed": 1, "held": 0}
        CollectionBatch.objects.create(
            job=self.job, key=body["key"], digest=fingerprint(body["result"]), counts=counts
        )
        self.assertEqual(ingest(self.job, body), counts)
        body["result"]["reason"] = "changed"
        with self.assertRaises(ValidationError):
            ingest(self.job, body)

    def test_replay_stable_receipt_and_refresh_one_relationship(self):
        body = self.payload()
        ingest(self.job, body)
        ingest(self.job, body)
        ingest(self.job, self.payload())
        self.assertEqual(AutomaticEvidence.objects.count(), 1)
        self.assertEqual(AutomaticDecision.objects.count(), 2)

    def test_hidden_profile_and_human_exclusion_never_republish(self):
        ingest(self.job, self.payload())
        entry = CompanyDirectoryEntry.objects.get(origin="YOUTUBE")
        transition_entries(
            self.operator,
            CompanyDirectoryEntry.objects.filter(pk=entry.pk),
            "hide",
            reason="운영 확인",
        )
        ingest(self.job, self.payload())
        entry.refresh_from_db()
        self.assertEqual(entry.status, "HIDDEN")
        candidate = AdvertisingCandidate.objects.get(video_id="ABCDEFGHIJK")
        candidate.status, candidate.title = "IGNORED", "사람이 편집한 제목"
        candidate.save()
        self.assertEqual(ingest(self.job, self.payload())["held"], 1)
        self.assertFalse(AutomaticEvidence.objects.get().active)
        candidate.refresh_from_db()
        self.assertEqual(candidate.title, "사람이 편집한 제목")

    def test_removed_flag_or_unavailable_video_deactivates_existing_relation(self):
        ingest(self.job, self.payload())
        for change in ({"paid_promotion": False}, {"available": False}):
            body = self.payload()
            body["result"]["record"].update(change)
            body["result"]["advertisers"] = []
            ingest(self.job, body)
            self.assertFalse(AutomaticEvidence.objects.get().active)

    def test_expiry_clears_youtube_links_names_raw_and_preserves_audit(self):
        ingest(self.job, self.payload())
        past = timezone.now() - timedelta(seconds=1)
        AutomaticEvidence.objects.update(expires_at=past)
        AutomaticObservation.objects.update(expires_at=past)
        AutomaticBrand.objects.update(expires_at=past)
        call_command("expire_advertiser_research", stdout=io.StringIO())
        evidence = AutomaticEvidence.objects.get()
        self.assertEqual(
            (evidence.excerpt, evidence.source_links, evidence.promoted_names, evidence.keywords),
            ("", [], [], []),
        )
        self.assertEqual(AutomaticObservation.objects.get().payload, {})
        self.assertEqual(AutomaticDecision.objects.count(), 1)

    def test_unverified_viewer_comment_never_yields_advertiser_or_link(self):
        body = self.payload()
        record = body["result"]["record"]
        source = {
            "kind": "creator_comment",
            "text": record["description"],
            "author_channel_id": "viewer",
            "video_id": record["video_id"],
            "checked_at": timezone.now().isoformat(),
        }
        record["supplemental_sources"] = [source]
        body["result"]["advertisers"][0]["source_field"] = "creator_comment:0"
        with self.assertRaises(ValidationError):
            ingest(self.job, body)
        source["author_channel_id"] = record["channel_id"]
        ingest(self.job, body)
        self.assertEqual(AutomaticEvidence.objects.get().source_field, "creator_comment:0")

    def test_fabricated_excerpt_link_index_or_title_source_rejected_atomically(self):
        for values in (
            {"excerpt": "브랜드A 존재하지 않는 문장"},
            {"link_indexes": [123]},
            {"source_field": "title"},
        ):
            body = self.payload()
            body["result"]["advertisers"][0].update(values)
            with self.assertRaises(ValidationError):
                ingest(self.job, body)
        self.assertFalse(AutomaticObservation.objects.exists())

    def test_database_source_guard_keeps_manual_logo_and_origin_boundary(self):
        with transaction.atomic(), self.assertRaises(IntegrityError):
            CompanyDirectoryEntry.objects.create(
                name="무로고 수동 기업", website="https://manual.example", logo_required=False
            )
        with transaction.atomic(), self.assertRaises(IntegrityError):
            CompanyDirectoryEntry.objects.create(
                name="출처 위장",
                origin="YOUTUBE",
                observed_identity_key="a" * 64,
                website="https://manual.example",
                logo_required=False,
            )
        ingest(self.job, self.payload())
        entry = CompanyDirectoryEntry.objects.get(origin="YOUTUBE")
        with transaction.atomic(), self.assertRaises(IntegrityError):
            CompanyDirectoryEntry.objects.filter(pk=entry.pk).update(origin="MANUAL")

    def test_previous_slot_directory_insert_uses_manual_database_default(self):
        with connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO matching_companydirectoryentry (id,name,website,description,products,contact,internal_note,status,created_at,updated_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                [
                    str(uuid.uuid4()),
                    "이전 슬롯",
                    "https://manual.example",
                    "",
                    "",
                    "",
                    "",
                    "DRAFT",
                    timezone.now(),
                    timezone.now(),
                ],
            )
        self.assertEqual(CompanyDirectoryEntry.objects.get(name="이전 슬롯").origin, "MANUAL")

    def test_video_source_profile_does_not_assert_business_ownership(self):
        ingest(self.job, self.payload())
        entry = CompanyDirectoryEntry.objects.get(origin="YOUTUBE")
        with self.assertRaises(ValidationError):
            validate_link(entry, None)

    @override_settings(ADVERTISER_AUTOMATIC_PUBLISH_ENABLED=False)
    def test_relation_stored_privately_when_automatic_publication_disabled(self):
        ingest(self.job, self.payload())
        self.assertEqual(CompanyDirectoryEntry.objects.get(origin="YOUTUBE").status, "DRAFT")
        self.assertTrue(AutomaticEvidence.objects.get().active)

    def test_schedule_retains_partial_checkpoint_and_requires_new_capability(self):
        self.job.active_key, self.job.status = None, "PARTIAL"
        self.job.checkpoint = {"run_id": str(uuid.uuid4())}
        self.job.save()
        report_capabilities(self.caps())
        with override_settings(ADVERTISER_AUTOMATIC_ACTOR_ID=self.operator.pk):
            schedule_if_due()
            schedule_if_due()
        self.assertEqual(CollectionJob.objects.filter(kind="automatic").count(), 2)
        current = CollectionJob.objects.get(active_key=1)
        self.assertEqual(current.checkpoint, self.job.checkpoint)
        self.assertEqual(current.options["paid_discovery_version"], 1)
        self.assertEqual(current.options["source_collection_version"], 2)
        self.assertNotIn("channel_discovery_version", current.options)


class YouTubeSourceContractTests(TestCase):
    def test_safe_urls_reject_credentials_private_addresses_and_secret_queries(self):
        self.assertEqual(
            safe_source_url("https://brand.example/buy?secret=value#token"),
            "https://brand.example/buy",
        )
        for url in (
            "http://localhost/x",
            "http://127.0.0.1/x",
            "http://[::1]/x",
            "https://user:password@brand.example",
            "javascript:alert(1)",
            "http://10.0.0.1/x",
            "https://brand.internal/x",
            "http://127.1/private",
            "http://0177.0.0.1/private",
            "http://0x7f.0.0.1/private",
        ):
            self.assertIsNone(safe_source_url(url))

    def test_youtube_redirect_and_public_product_parameters_preserve_destination(self):
        self.assertEqual(
            safe_source_url(
                "https://www.youtube.com/redirect?q=https%3A%2F%2Fbrand.example%2Fproduct%3Fid%3D123%26token%3Dprivate&redir_token=private"
            ),
            "https://brand.example/product?id=123",
        )
        self.assertEqual(
            safe_source_url("https://brand.example/product?id=5&token=secret&sku=A_B"),
            "https://brand.example/product?id=5&sku=A_B",
        )

    def test_public_store_product_and_category_numbers_preserve_destination_without_secrets(self):
        self.assertEqual(
            safe_source_url(
                "https://coreup.kr/product/detail.html?product_no=42&cate_no=17&token=private&email=private@example.com"
            ),
            "https://coreup.kr/product/detail.html?product_no=42&cate_no=17",
        )
        self.assertEqual(
            safe_source_url(
                "https://coreup.kr/product/detail.html?product_no=private&cate_no=17-token&session=private"
            ),
            "https://coreup.kr/product/detail.html",
        )

    def test_private_or_viewer_comment_links_are_not_extracted(self):
        record = {
            "description": "https://brand.example/a https://127.0.0.1/private",
            "channel_id": "owner",
            "video_id": "ABCDEFGHIJK",
            "supplemental_sources": [
                {
                    "kind": "creator_comment",
                    "text": "https://viewer.example",
                    "author_channel_id": "viewer",
                    "video_id": "ABCDEFGHIJK",
                    "checked_at": timezone.now().isoformat(),
                }
            ],
        }
        self.assertEqual(
            [item["url"] for item in extract_source_links(record)], ["https://brand.example/a"]
        )

    def test_observed_identity_preserves_name_and_shared_host_path_boundaries(self):
        self.assertNotEqual(
            observed_identity("아정당", [{"url": "https://shared.example/a"}], "owner"),
            observed_identity("아정당모바일", [{"url": "https://shared.example/a"}], "owner"),
        )
        self.assertNotEqual(
            observed_identity("ABC", [{"url": "https://linktr.ee/a"}], "owner"),
            observed_identity("ABC", [{"url": "https://linktr.ee/b"}], "owner"),
        )

    def test_real_shared_shortener_and_store_do_not_merge_independent_names(self):
        for left, right, left_url, right_url in (
            ("아정당", "아정당모바일", "https://ajd.kr/go", "https://ajd.kr/go"),
            (
                "잭필드",
                "MISURA",
                "https://rethinkmall.com/link/21178",
                "https://rethinkmall.com/link/21179",
            ),
        ):
            with self.subTest(left=left, right=right):
                self.assertNotEqual(
                    observed_identity(left, [{"url": left_url}], "owner"),
                    observed_identity(right, [{"url": right_url}], "owner"),
                )

    def test_public_https_8443_link_keeps_original_port_and_blocks_private_targets(self):
        self.assertEqual(
            safe_source_url("https://ictmarket.or.kr:8443/certification?id=5&token=private"),
            "https://ictmarket.or.kr:8443/certification?id=5",
        )
        self.assertIsNone(safe_source_url("https://127.0.0.1:8443/certification"))
        self.assertIsNone(safe_source_url("http://ictmarket.or.kr:8443/certification"))
