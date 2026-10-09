import base64
import io
import json
import uuid
from copy import deepcopy
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from PIL import Image

from matching.advertisers import advertiser_data, visible_advertisers
from matching.models import CompanyAdvertisingEvidence, CompanyDirectoryEntry, CompanyDirectoryLogo

from .automatic_services import ingest, schedule_if_due
from .collection import report_capabilities
from .models import (
    AutomaticBrand,
    AutomaticDecision,
    AutomaticEvidence,
    AutomaticObservation,
    AutomaticSchedule,
    CollectionJob,
)
from .tests import ResearchTests


@override_settings(
    ADVERTISER_AUTOMATIC_ENABLED=True,
    ADVERTISER_AUTOMATIC_PUBLISH_ENABLED=True,
    ADVERTISER_RESEARCH_ENABLED=True,
)
class AutomaticTests(TestCase):
    def setUp(self):
        ResearchTests.setUp(self)
        self.job = CollectionJob.objects.create(
            requested_by=self.operator, kind="automatic", options={"version": 1, "min_views": 10000}
        )

    def payload(self, video_id="ABCDEFGHIJK"):
        now = timezone.now().isoformat()
        buffer = io.BytesIO()
        Image.new("RGBA", (30, 20), "blue").save(buffer, "WEBP")
        proof = "브랜드A 운영 법인A"
        result = {
            "version": 1,
            "model": "gpt-6-luna",
            "record": {
                "video_id": video_id,
                "url": "https://www.youtube.com/watch?v=" + video_id,
                "available": True,
                "paid_promotion": True,
                "views": 20000,
                "fetched_at": now,
                "title": "새로운 하루",
                "description": "브랜드A의 유료광고를 포함합니다.",
                "channel_name": "채널A",
                "published_on": "2026-09-01",
            },
            "relations": [
                {
                    "relation": {
                        "brand": "브랜드A",
                        "product": "제품A",
                        "kind": "PAID",
                        "source_field": "description",
                        "excerpt": "브랜드A의 유료광고를 포함합니다.",
                    },
                    "company": {
                        "legal_name": "법인A",
                        "website": "https://brand.example",
                        "source_url": "https://brand.example/about",
                        "brand_excerpt": proof,
                        "legal_excerpt": "법인A",
                        "proof_text": proof,
                        "checked_at": now,
                        "logo": {
                            "url": "https://brand.example/logo.png",
                            "source_url": "https://brand.example",
                        },
                    },
                    "logo_base64": base64.b64encode(buffer.getvalue()).decode(),
                }
            ],
            "reason": "",
        }
        return {"key": str(uuid.uuid4()), "result": result}

    def test_verified_video_link_publishes_company_logo_and_advertising_history(self):
        from automation.video_evidence import retrieve_evidence
        from automation.video_link_contract import checked_link

        self.job.options["video_links_version"] = 1
        self.job.save()
        body = self.payload()
        video = body["result"]["record"]
        video["description"] = "브랜드A의 유료 광고입니다."
        bundle = retrieve_evidence(video)
        source_id = bundle["chunks"][0]["id"]
        quote = video["description"]
        finding = {
            "brand": "브랜드A",
            "source_id": source_id,
            "relation": "ADVERTISEMENT",
            "reason": "직접 광고 고지",
            "target_excerpt": "브랜드A",
            "disclosure_source_id": source_id,
            "disclosure_excerpt": quote,
            "bridge_source_id": source_id,
            "bridge_excerpt": quote,
            "link_basis": "DIRECT",
            "verification": {"verdict": "SUPPORTED", "role": "PROMOTED_TARGET"},
        }
        video["video_links"] = [finding]
        _, excerpt = checked_link(video, 0)
        item = body["result"]["relations"][0]
        item["relation"].update(kind="AD_LINK", source_field="video_link:0", excerpt=excerpt)
        counts = ingest(self.job, body)
        self.assertEqual(counts["completed"], 1)
        company = CompanyDirectoryEntry.objects.get(name="법인A")
        self.assertEqual(company.status, "PUBLISHED")
        self.assertTrue(CompanyDirectoryLogo.objects.filter(entry=company).exists())
        self.assertTrue(AutomaticEvidence.objects.get().active)
        observation = AutomaticObservation.objects.get()
        self.assertEqual(observation.state, "VERIFIED")
        self.assertEqual(observation.reason, "")
        self.assertEqual(observation.payload["record"]["video_links"][0]["brand"], "브랜드A")

    def promotion_payload(self):
        from automation.promotion_contract import BASIS
        from automation.video_link_contract import checked_link

        body = self.payload()
        video = body["result"]["record"]
        quote = "브랜드A 인터넷 가입 혜택을 확인해 보세요!"
        url = "https://brand.example/join"
        video["description"] = quote + "\n" + url
        video["video_links"] = [
            {
                "brand": "브랜드A",
                "relation": "ADVERTISEMENT",
                "link_basis": BASIS,
                "promotion_proof": {
                    "source_field": "description",
                    "link_source_field": "description",
                    "excerpt": quote,
                    "url": url,
                },
                "verification": {"verdict": "SUPPORTED", "role": "PROMOTED_TARGET"},
            }
        ]
        _, excerpt = checked_link(video, 0)
        body["result"]["relations"][0]["relation"].update(
            kind="AD_LINK",
            source_field="video_link:0",
            excerpt=excerpt,
        )
        return body

    def test_paid_flag_promotion_publishes_without_extra_disclosure(self):
        self.job.options["video_links_version"] = 2
        self.job.save()
        counts = ingest(self.job, self.promotion_payload())
        self.assertEqual(counts["completed"], 1)
        company = CompanyDirectoryEntry.objects.get(name="법인A")
        self.assertEqual(company.status, "PUBLISHED")
        self.assertTrue(CompanyDirectoryLogo.objects.filter(entry=company).exists())
        self.assertTrue(AutomaticEvidence.objects.get().active)
        observation = AutomaticObservation.objects.get()
        self.assertEqual(observation.state, "VERIFIED")
        self.assertEqual(observation.reason, "")
        self.assertEqual(observation.payload["relations"][0]["relation"]["kind"], "AD_LINK")
        self.assertEqual(
            observation.payload["relations"][0]["relationship"]["relation"], "ADVERTISEMENT"
        )
        self.assertEqual(
            observation.payload["relations"][0]["relationship"]["compensation"], "UNSPECIFIED"
        )
        self.assertEqual(
            len(advertiser_data(visible_advertisers().get(pk=company.pk))["evidence"]), 1
        )

    @override_settings(ADVERTISER_AUTOMATIC_PUBLISH_ENABLED=False)
    def test_verified_promotion_stays_private_when_publication_disabled(self):
        self.job.options["video_links_version"] = 2
        self.job.save()
        counts = ingest(self.job, self.promotion_payload())
        self.assertEqual(counts["completed"], 1)
        self.assertEqual(CompanyDirectoryEntry.objects.get(name="법인A").status, "DRAFT")
        self.assertTrue(AutomaticEvidence.objects.get().active)
        self.assertFalse(visible_advertisers().filter(name="법인A").exists())

    def test_promotion_company_errors_are_preserved_in_observation_and_audit(self):
        self.job.options["video_links_version"] = 2
        self.job.save()
        for reason in ("company_proof_mismatch", "uncited_company"):
            with self.subTest(reason=reason):
                body = self.promotion_payload()
                body["result"]["relations"][0].pop("company")
                body["result"]["relations"][0].pop("logo_base64")
                body["result"]["reason"] = reason
                self.assertEqual(ingest(self.job, body)["held"], 1)
                self.assertEqual(AutomaticObservation.objects.get().reason, reason)
                self.assertEqual(AutomaticDecision.objects.latest("pk").reason, reason)
                self.assertFalse(CompanyDirectoryEntry.objects.filter(name="법인A").exists())

    def test_promotion_requires_valid_official_company_and_actual_logo(self):
        self.job.options["video_links_version"] = 2
        self.job.save()
        for bad in ("company", "logo"):
            with self.subTest(bad=bad):
                body = self.promotion_payload()
                item = body["result"]["relations"][0]
                if bad == "company":
                    item["company"]["legal_excerpt"] = "다른 법인"
                else:
                    item["logo_base64"] = base64.b64encode(b"not-an-image").decode()
                with self.assertRaises(ValidationError):
                    ingest(self.job, body)
                self.assertFalse(AutomaticEvidence.objects.exists())
                self.assertFalse(CompanyDirectoryEntry.objects.filter(name="법인A").exists())

    def test_promotion_without_company_or_logo_is_held_for_actual_missing_verification(self):
        self.job.options["video_links_version"] = 2
        self.job.save()
        for missing in ("company", "logo_base64"):
            with self.subTest(missing=missing):
                body = self.promotion_payload()
                body["result"]["relations"][0].pop(missing)
                self.assertEqual(ingest(self.job, body)["held"], 1)
                self.assertEqual(
                    AutomaticObservation.objects.get().reason, "company_verification_incomplete"
                )
                self.assertFalse(AutomaticEvidence.objects.exists())

    def test_old_relationship_hold_reason_is_cleared_for_verified_promotion(self):
        self.job.options["video_links_version"] = 2
        self.job.save()
        body = self.promotion_payload()
        body["result"]["reason"] = "relationship_unconfirmed"
        ingest(self.job, body)
        self.assertEqual(AutomaticObservation.objects.get().reason, "")
        self.assertEqual(AutomaticDecision.objects.get().state, "VERIFIED")

    def test_promotion_receipt_replay_and_refresh_preserve_one_company_and_evidence(self):
        self.job.options["video_links_version"] = 2
        self.job.save()
        body = self.promotion_payload()
        ingest(self.job, body)
        ingest(self.job, body)
        ingest(self.job, self.promotion_payload())
        self.assertEqual(AutomaticEvidence.objects.count(), 1)
        self.assertEqual(AutomaticDecision.objects.count(), 2)
        self.assertEqual(CompanyDirectoryEntry.objects.filter(name="법인A").count(), 1)
        self.assertTrue(AutomaticEvidence.objects.get().active)

    def test_promotion_does_not_republish_operator_hidden_company(self):
        self.job.options["video_links_version"] = 2
        self.job.save()
        ingest(self.job, self.promotion_payload())
        CompanyDirectoryEntry.objects.filter(name="법인A").update(status="HIDDEN")
        ingest(self.job, self.promotion_payload())
        self.assertEqual(CompanyDirectoryEntry.objects.get(name="법인A").status, "HIDDEN")
        self.assertFalse(visible_advertisers().filter(name="법인A").exists())

    def test_promotion_requires_video_paid_marker(self):
        self.job.options["video_links_version"] = 2
        self.job.save()
        body = self.promotion_payload()
        body["result"]["record"]["paid_promotion"] = False
        with self.assertRaises(ValidationError):
            ingest(self.job, body)
        self.assertFalse(AutomaticEvidence.objects.exists())

    def test_self_promotion_and_unknown_do_not_activate_or_publish(self):
        for kind in ("SELF_PROMO", "UNKNOWN"):
            with self.subTest(kind=kind):
                body = self.payload()
                body["result"]["relations"][0]["relation"]["kind"] = kind
                self.assertEqual(ingest(self.job, body)["held"], 1)
                self.assertFalse(AutomaticEvidence.objects.exists())
                self.assertFalse(CompanyDirectoryEntry.objects.filter(name="법인A").exists())

    def test_promotion_rejects_self_or_unresolved_link_verification(self):
        self.job.options["video_links_version"] = 2
        self.job.save()
        for verdict in ("SELF_PROMO", "UNRESOLVED"):
            with self.subTest(verdict=verdict):
                body = self.promotion_payload()
                body["result"]["record"]["video_links"][0]["verification"]["verdict"] = verdict
                with self.assertRaises(ValidationError):
                    ingest(self.job, body)
                self.assertFalse(AutomaticEvidence.objects.exists())

    def test_promotion_preserves_pending_official_source_review(self):
        from .models import OfficialSourceCandidate

        self.job.options["video_links_version"] = 2
        self.job.save()
        with override_settings(ADVERTISER_AUTOMATIC_PUBLISH_ENABLED=False):
            ingest(self.job, self.promotion_payload())
        company = CompanyDirectoryEntry.objects.get(name="법인A")
        OfficialSourceCandidate.objects.create(company=company, brand="브랜드A", digest="a" * 64)
        ingest(self.job, self.promotion_payload())
        company.refresh_from_db()
        self.assertEqual(company.status, "DRAFT")
        self.assertTrue(AutomaticEvidence.objects.get().active)
        self.assertFalse(visible_advertisers().filter(pk=company.pk).exists())

    def test_invalid_promotion_hold_reason_rolls_back_publication(self):
        self.job.options["video_links_version"] = 2
        self.job.save()
        body = self.promotion_payload()
        body["result"]["reason"] = []
        with self.assertRaises(ValidationError):
            ingest(self.job, body)
        self.assertFalse(AutomaticEvidence.objects.exists())
        self.assertFalse(CompanyDirectoryEntry.objects.filter(name="법인A").exists())

    def grouped_promotion_payload(self):
        body = self.promotion_payload()
        video = body["result"]["record"]
        quote = "브랜드A의 공식 온라인몰 서비스B입니다."
        video["description"] += "\n" + quote
        finding = video["video_links"][0]
        member = deepcopy(finding)
        member["brand"] = "서비스B"
        member["promotion_proof"]["excerpt"] = quote
        member["identity_to_representative"] = {
            "kind": "SERVICE_ALIAS",
            "evidence": [{"source_field": "description", "excerpt": quote}],
        }
        finding["related_promotions"] = [member]
        body["result"]["relations"][0]["relation"]["product"] = "서비스B"
        return body

    def test_grouped_service_is_one_public_video_with_original_names_and_logo(self):
        self.job.options["video_links_version"] = 2
        self.job.save()
        body = self.grouped_promotion_payload()
        ingest(self.job, body)
        self.assertEqual(AutomaticBrand.objects.count(), 1)
        self.assertEqual(AutomaticEvidence.objects.count(), 1)
        self.assertEqual(AutomaticEvidence.objects.get().product, "서비스B")
        self.assertTrue(AutomaticEvidence.objects.get().active)
        self.assertEqual(CompanyDirectoryLogo.objects.count(), 1)
        self.assertEqual(CompanyDirectoryEntry.objects.get(name="법인A").status, "PUBLISHED")

    def test_forged_group_member_is_rejected_before_company_and_evidence_writes(self):
        self.job.options["video_links_version"] = 2
        self.job.save()
        body = self.grouped_promotion_payload()
        body["result"]["record"]["video_links"][0]["related_promotions"][0]["promotion_proof"][
            "url"
        ] = "https://other.example/buy"
        with self.assertRaises(ValidationError):
            ingest(self.job, body)
        self.assertFalse(AutomaticBrand.objects.exists())
        self.assertFalse(AutomaticEvidence.objects.exists())

    def test_old_job_cannot_accept_new_promotion_contract(self):
        self.job.options["video_links_version"] = 1
        self.job.save()
        with self.assertRaises(ValidationError):
            ingest(self.job, self.promotion_payload())
        self.assertFalse(CompanyDirectoryEntry.objects.filter(name="법인A").exists())

    def test_promotion_candidate_revalidates_original_link_before_writing(self):
        self.job.options["video_links_version"] = 2
        self.job.save()
        body = self.promotion_payload()
        body["result"]["record"]["description"] = "브랜드A 인터넷 가입 혜택을 확인해 보세요!"
        with self.assertRaises(ValidationError):
            ingest(self.job, body)
        self.assertFalse(CompanyDirectoryEntry.objects.filter(name="법인A").exists())

    def test_video_link_cannot_be_smuggled_as_paid(self):
        body = self.payload()
        body["result"]["relations"][0]["relation"]["source_field"] = "video_link:0"
        with self.assertRaises(ValidationError):
            ingest(self.job, body)
        self.assertFalse(CompanyDirectoryEntry.objects.filter(name="법인A").exists())

    def test_two_videos_accumulate_under_one_company_and_logo(self):
        self.assertEqual(ingest(self.job, self.payload())["completed"], 1)
        self.assertEqual(ingest(self.job, self.payload("LMNOPQRSTUV"))["completed"], 1)
        company = CompanyDirectoryEntry.objects.get(name="법인A")
        self.assertEqual(company.status, "PUBLISHED")
        self.assertEqual(company.evidence.count(), 2)
        self.assertEqual(CompanyDirectoryLogo.objects.filter(entry=company).count(), 1)
        detail = advertiser_data(visible_advertisers().get(pk=company.pk))
        self.assertEqual(len(detail["evidence"]), 2)
        self.assertEqual(detail["evidence"][0]["brand"], "브랜드A")
        self.assertEqual(detail["evidence"][0]["product"], "제품A")

    def test_brand_keywords_are_cleaned_and_optional(self):
        body = self.payload()
        body["result"]["relations"][0]["keywords"] = ["선크림", "선 크림", "브랜드A", "x" * 30]
        self.assertEqual(ingest(self.job, body)["completed"], 1)
        self.assertEqual(AutomaticEvidence.objects.get().keywords, ["선크림"])
        company = CompanyDirectoryEntry.objects.get(name="법인A")
        detail = advertiser_data(visible_advertisers().get(pk=company.pk))
        self.assertEqual(detail["evidence"][0]["keywords"], ["선크림"])
        # 키워드를 보내지 않은 재수집(이전 수집기)은 저장된 키워드를 지우지 않는다.
        self.assertEqual(ingest(self.job, self.payload())["completed"], 1)
        self.assertEqual(
            AutomaticEvidence.objects.get(candidate__video_id="ABCDEFGHIJK").keywords, ["선크림"]
        )
        # 형식이 다른 키워드는 비우고 근거 저장은 막지 않는다. 이전 수집기는 키워드를 보내지 않는다.
        for value in ({"bad": 1}, None):
            body = self.payload("LMNOPQRSTUV")
            if value is not None:
                body["result"]["relations"][0]["keywords"] = value
            self.assertEqual(ingest(self.job, body)["completed"], 1)
            evidence = AutomaticEvidence.objects.get(candidate__video_id="LMNOPQRSTUV")
            self.assertEqual(evidence.keywords, [])

    @override_settings(ADVERTISER_RESEARCH_TOKEN="synthetic-auto-token-0123456789abcdef")
    def test_internal_lease_and_result_endpoint(self):
        token = "Bearer synthetic-auto-token-0123456789abcdef"
        response = self.client.post(
            "/internal/advertiser-research/v1/claim/",
            json.dumps(
                {
                    "policy_version": 2,
                    "extraction_approved": True,
                    "automatic_ready": True,
                    "video_links_version": 2,
                    "refresh_feed_version": 1,
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=token,
        )
        self.assertEqual(response.status_code, 200)
        owned = response.json()
        body = {**self.payload(), "job_id": owned["id"], "lease_token": owned["lease_token"]}
        for _ in range(2):
            response = self.client.post(
                "/internal/advertiser-research/v1/automatic-results/",
                json.dumps(body),
                content_type="application/json",
                HTTP_AUTHORIZATION=token,
            )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["completed"], 1)
        self.assertEqual(AutomaticDecision.objects.count(), 1)

    def test_replay_does_not_duplicate_and_changed_receipt_rejected(self):
        body = self.payload()
        ingest(self.job, body)
        ingest(self.job, body)
        self.assertEqual(AutomaticEvidence.objects.count(), 1)
        self.assertEqual(AutomaticDecision.objects.count(), 1)
        body["result"]["reason"] = "changed"
        with self.assertRaises(ValidationError):
            ingest(self.job, body)

    def test_verified_official_logo_is_applied_without_extra_use_basis(self):
        ingest(self.job, self.payload())
        self.assertEqual(CompanyDirectoryEntry.objects.get(name="법인A").status, "PUBLISHED")
        self.assertTrue(CompanyDirectoryLogo.objects.exists())

    def test_fabricated_proof_rejected_atomically(self):
        body = self.payload()
        body["result"]["relations"][0]["company"]["legal_excerpt"] = "다른 법인"
        with self.assertRaises(ValidationError):
            ingest(self.job, body)
        self.assertFalse(AutomaticObservation.objects.exists())
        self.assertFalse(CompanyAdvertisingEvidence.objects.exists())

    def test_removed_paid_marker_deactivates_existing_evidence(self):
        body = self.payload()
        ingest(self.job, body)
        body = self.payload()
        body["result"]["record"]["paid_promotion"] = False
        body["result"]["relations"] = []
        ingest(self.job, body)
        self.assertFalse(AutomaticEvidence.objects.get().active)
        company = visible_advertisers().get(name="법인A")
        self.assertEqual(advertiser_data(company)["evidence"], [])

    def test_expired_machine_evidence_not_displayed(self):
        ingest(self.job, self.payload())
        AutomaticEvidence.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(advertiser_data(visible_advertisers().get(name="법인A"))["evidence"], [])

    def test_disabled_gate_blocks_machine_write(self):
        with override_settings(ADVERTISER_AUTOMATIC_ENABLED=False):
            with self.assertRaises(ValidationError):
                ingest(self.job, self.payload())

    def test_expiry_clears_raw_copies_and_preserves_audit(self):
        ingest(self.job, self.payload())
        past = timezone.now() - timedelta(seconds=1)
        AutomaticEvidence.objects.update(expires_at=past)
        AutomaticObservation.objects.update(expires_at=past)
        AutomaticBrand.objects.update(expires_at=past)
        call_command("expire_advertiser_research", stdout=io.StringIO())
        self.assertEqual(AutomaticObservation.objects.get().payload, {})
        self.assertEqual(AutomaticEvidence.objects.get().excerpt, "")
        self.assertEqual(bytes(AutomaticBrand.objects.get().logo), b"")
        self.assertEqual(AutomaticDecision.objects.count(), 1)

    def test_human_exclusion_and_edited_title_are_preserved(self):
        from matching.models import AdvertisingCandidate

        candidate = AdvertisingCandidate.objects.create(
            video_id="ABCDEFGHIJK",
            url="https://www.youtube.com/watch?v=ABCDEFGHIJK",
            title="사람이 편집한 제목",
            status="IGNORED",
        )
        self.assertEqual(ingest(self.job, self.payload())["held"], 1)
        candidate.refresh_from_db()
        self.assertEqual(candidate.title, "사람이 편집한 제목")
        self.assertEqual(candidate.status, "IGNORED")
        self.assertFalse(AutomaticEvidence.objects.exists())
        self.assertEqual(AutomaticObservation.objects.get().reason, "operator_ignored")

    def spelling_payload(self, video_id="ABCDEFGHIJK", official="VT Cosmetics"):
        payload = self.payload(video_id=video_id)
        record = payload["result"]["record"]
        record["description"] = "VT코스메틱의 유료광고를 포함합니다."
        item = payload["result"]["relations"][0]
        item["relation"].update(brand="VT코스메틱", excerpt=record["description"])
        proof = official + " 운영 법인A"
        item["company"].update(official_brand=official, brand_excerpt=proof, proof_text=proof)
        return payload

    def test_official_spelling_accumulates_videos_on_same_company(self):
        ingest(self.job, self.spelling_payload())
        ingest(self.job, self.spelling_payload(video_id="LMNOPQRSTUV", official="브이티코스메틱"))
        self.assertEqual(CompanyDirectoryEntry.objects.filter(name="법인A").count(), 1)
        self.assertEqual(AutomaticBrand.objects.count(), 1)
        self.assertEqual(AutomaticEvidence.objects.count(), 2)
        self.assertEqual(AutomaticBrand.objects.get().brand, "VT코스메틱")

    def test_wrong_official_spelling_rejected_atomically(self):
        with self.assertRaises(ValidationError):
            ingest(self.job, self.spelling_payload(official="BT Cosmetics"))
        self.assertFalse(AutomaticEvidence.objects.exists())
        self.assertFalse(CompanyDirectoryEntry.objects.filter(name="법인A").exists())

    def test_unquoted_official_spelling_rejected(self):
        payload = self.spelling_payload()
        payload["result"]["relations"][0]["company"]["official_brand"] = "브이티코스메틱"
        with self.assertRaises(ValidationError):
            ingest(self.job, payload)

    def test_same_legal_entity_and_official_host_accumulate_across_website_paths(self):
        ingest(self.job, self.payload())
        body = self.payload(video_id="LMNOPQRSTUV")
        item = body["result"]["relations"][0]
        body["result"]["record"]["description"] = "브랜드B의 유료광고를 포함합니다."
        item["relation"].update(brand="브랜드B", excerpt=body["result"]["record"]["description"])
        item["company"].update(
            website="https://www.brand.example/shop",
            brand_excerpt="브랜드B 운영 법인A",
            proof_text="브랜드B 운영 법인A",
        )
        ingest(self.job, body)
        self.assertEqual(CompanyDirectoryEntry.objects.filter(name="법인A").count(), 1)
        self.assertEqual(AutomaticBrand.objects.count(), 2)
        self.assertEqual(AutomaticEvidence.objects.count(), 2)

    def test_company_not_duplicated_when_cold_worker_changes_corporate_designator(self):
        first = self.payload()
        company = first["result"]["relations"][0]["company"]
        company.update(
            legal_name="(주) 법인A",
            legal_excerpt="(주) 법인A",
            proof_text="브랜드A 운영 (주) 법인A",
            brand_excerpt="브랜드A 운영 (주) 법인A",
        )
        ingest(self.job, first)
        # Simulate an already stored key from before normalization. Preserve its row.
        AutomaticBrand.objects.update(identity_key="a" * 64)
        ingest(self.job, self.payload(video_id="LMNOPQRSTUV"))
        entries = CompanyDirectoryEntry.objects.filter(name="(주) 법인A")
        self.assertEqual(entries.count(), 1)
        self.assertFalse(CompanyDirectoryEntry.objects.filter(name="법인A").exists())
        self.assertEqual(entries.get().evidence.count(), 2)
        self.assertEqual(CompanyDirectoryLogo.objects.filter(entry=entries.get()).count(), 1)
        self.assertEqual(AutomaticBrand.objects.count(), 2)

    def test_same_named_shared_host_tenants_remain_separate(self):
        for video_id, tenant in (("ABCDEFGHIJK", "tenant-a"), ("LMNOPQRSTUV", "tenant-b")):
            body = self.payload(video_id=video_id)
            company = body["result"]["relations"][0]["company"]
            site = "https://shared.example/" + tenant
            company.update(website=site, source_url=site + "/about")
            company["logo"].update(url=site + "/logo.png", source_url=site)
            ingest(self.job, body)
        self.assertEqual(CompanyDirectoryEntry.objects.filter(name="법인A").count(), 2)
        self.assertEqual(AutomaticBrand.objects.count(), 2)

    def test_different_operator_sources_on_same_host_do_not_merge_paths(self):
        ingest(self.job, self.payload())
        body = self.payload(video_id="LMNOPQRSTUV")
        company = body["result"]["relations"][0]["company"]
        company.update(
            website="https://brand.example/another-store",
            source_url="https://brand.example/another-store/legal",
        )
        ingest(self.job, body)
        self.assertEqual(CompanyDirectoryEntry.objects.filter(name="법인A").count(), 2)

    def test_same_legal_name_on_other_official_host_is_not_merged(self):
        ingest(self.job, self.payload())
        body = self.payload(video_id="LMNOPQRSTUV")
        company = body["result"]["relations"][0]["company"]
        company.update(website="https://other.example", source_url="https://other.example/about")
        company["logo"].update(
            url="https://other.example/logo.png", source_url="https://other.example"
        )
        ingest(self.job, body)
        self.assertEqual(CompanyDirectoryEntry.objects.filter(name="법인A").count(), 2)

    def test_schedule_once_per_day_and_resume_partial(self):
        self.job.active_key = None
        self.job.status = "PARTIAL"
        self.job.checkpoint = {"run_id": str(uuid.uuid4())}
        self.job.save()
        report_capabilities(
            {
                "policy_version": 2,
                "extraction_approved": True,
                "automatic_ready": True,
                "video_links_version": 2,
                "refresh_feed_version": 1,
            }
        )
        with override_settings(ADVERTISER_AUTOMATIC_ACTOR_ID=self.operator.pk):
            schedule_if_due()
            schedule_if_due()
        jobs = CollectionJob.objects.filter(kind="automatic")
        self.assertEqual(jobs.count(), 2)
        self.assertEqual(jobs.get(active_key=1).checkpoint, self.job.checkpoint)
        self.assertGreater(AutomaticSchedule.objects.get().next_run_at, timezone.now())

    @override_settings(ADVERTISER_AUTOMATIC_PUBLISH_ENABLED=False)
    def test_logo_saved_while_publication_remains_disabled(self):
        ingest(self.job, self.payload())
        self.assertEqual(CompanyDirectoryEntry.objects.get(name="법인A").status, "DRAFT")
        self.assertTrue(CompanyDirectoryLogo.objects.exists())

    def test_unrelated_brand_paid_disclosure_is_rejected_atomically(self):
        body = self.payload()
        text = "다른브랜드의 유료광고를 포함합니다.\n브랜드A는 개인적으로 구매했습니다."
        body["result"]["record"]["description"] = text
        body["result"]["relations"][0]["relation"]["excerpt"] = text
        with self.assertRaises(ValidationError):
            ingest(self.job, body)
        self.assertFalse(AutomaticEvidence.objects.exists())
        self.assertFalse(CompanyDirectoryLogo.objects.exists())

    def test_creator_comment_proof_requires_current_owner_and_time(self):
        body = self.payload()
        result = body["result"]
        result["record"]["channel_id"] = "owner-channel"
        source = {
            "kind": "creator_comment",
            "text": "브랜드A의 유료광고를 포함합니다.",
            "author_channel_id": "viewer-channel",
            "video_id": "ABCDEFGHIJK",
            "checked_at": timezone.now().isoformat(),
        }
        result["record"]["supplemental_sources"] = [source]
        result["relations"][0]["relation"]["source_field"] = "creator_comment:0"
        with self.assertRaises(ValidationError):
            ingest(self.job, body)
        source["author_channel_id"] = "owner-channel"
        source["checked_at"] = (timezone.now() - timedelta(days=31)).isoformat()
        with self.assertRaises(ValidationError):
            ingest(self.job, body)
        source["checked_at"] = timezone.now().isoformat()
        ingest(self.job, body)
        self.assertEqual(
            AutomaticObservation.objects.get().payload["relations"][0]["relationship"],
            {"relation": "ADVERTISEMENT", "compensation": "UNSPECIFIED"},
        )

    def test_support_is_stored_without_company_promotion(self):
        body = self.payload()
        item = body["result"]["relations"][0]
        item["relation"]["kind"] = "SUPPORT"
        item["relationship"] = {"compensation": "MONEY"}
        ingest(self.job, body)
        self.assertEqual(
            AutomaticObservation.objects.get().payload["relations"][0]["relationship"][
                "compensation"
            ],
            "UNSPECIFIED",
        )
        self.assertFalse(AutomaticEvidence.objects.exists())
