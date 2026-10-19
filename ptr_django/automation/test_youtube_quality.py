"""YOUTUBE 광고주 품질: 구조적 보류·같은 광고주명 기업 통합·기존 데이터 정리 명령."""

import io
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from time import monotonic, sleep
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import close_old_connections, connection, transaction
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from accounts.operator_roles import OPERATIONS_MANAGER, sync_operator_roles
from matching.models import CompanyAdvertisingEvidence, CompanyDirectoryEntry

from .automatic_services import ingest, lock_youtube_names, public_relation_ids, schedule_if_due
from .management.commands.rejudge_youtube_advertisers import apply_review
from .management.commands.remediate_youtube_advertisers import apply_plan, build_plan
from .models import (
    AutomaticBrand,
    AutomaticEvidence,
    AutomaticSchedule,
    CollectionJob,
    CollectorState,
    EvidenceContext,
)
from .youtube_advertiser_contract import (
    VERSION,
    invalid_brand_name,
    name_key,
    relation_hold_reason,
    same_channel_name,
)


class IdentityRuleTests(TestCase):
    def test_same_channel_name_is_structural_and_ignores_case_and_spaces(self):
        self.assertTrue(same_channel_name("temu", "Temu"))
        self.assertTrue(same_channel_name("스킨 1004", "스킨1004"))
        self.assertFalse(same_channel_name("브랜드A", "브랜드A공식"))
        self.assertFalse(same_channel_name("", ""))

    def test_invalid_brand_name_only_flags_structure(self):
        for name in ("1", "--", "a", " "):
            self.assertTrue(invalid_brand_name(name), name)
        for name in ("올리브영", "GS25", "dji"):
            self.assertFalse(invalid_brand_name(name), name)

    def test_hold_reason_is_limited_to_structural_facts(self):
        record = {"channel_name": "브랜드A"}
        self.assertEqual(relation_hold_reason(record, {"name": "브랜드A"}), "self_channel")
        self.assertEqual(relation_hold_reason(record, {"name": "A"}), "invalid_name")
        # 채널명 접미·자체 운영 문구 같은 의미 판정은 서버 규칙이 아니라 모델 SELF_PROMO가 맡는다.
        self.assertIsNone(
            relation_hold_reason({"channel_name": "브랜드A리뷰TV"}, {"name": "브랜드A"})
        )
        self.assertEqual(name_key("Temu 1 "), "temu1")


@override_settings(
    ADVERTISER_AUTOMATIC_ENABLED=True,
    ADVERTISER_AUTOMATIC_PUBLISH_ENABLED=True,
    ADVERTISER_RESEARCH_ENABLED=True,
)
class YouTubeQualityTests(TestCase):
    def setUp(self):
        sync_operator_roles()
        self.operator = get_user_model().objects.create_user(
            username="quality-operator", email="ops@example.test", is_staff=True
        )
        self.operator.groups.add(Group.objects.get(name=OPERATIONS_MANAGER))
        self.job = CollectionJob.objects.create(
            requested_by=self.operator,
            kind="automatic",
            options={"version": VERSION, "min_views": 10000},
        )

    def body(self, video_id, *, name, channel_id, channel_name, kind="PAID", links=True):
        text = f"{name}의 유료광고를 포함합니다. {name} 구매 혜택"
        if links:
            text += " https://brand-q.example/buy"
        record = {
            "video_id": video_id,
            "url": "https://www.youtube.com/watch?v=" + video_id,
            "available": True,
            "paid_promotion": True,
            "views": 20000,
            "fetched_at": timezone.now().isoformat(),
            "title": "새로운 하루",
            "description": text,
            "channel_name": channel_name,
            "channel_id": channel_id,
            "published_on": "2026-09-01",
        }
        item = {
            "name": name,
            "product": "",
            "kind": kind,
            "source_field": "description",
            "excerpt": text,
            "link_indexes": [0] if links else [],
            "aliases": [],
            "keywords": ["구매 혜택"],
        }
        return {
            "key": str(uuid.uuid4()),
            "result": {
                "version": VERSION,
                "model": "gpt-6-luna",
                "record": record,
                "advertisers": [item],
                "reason": "",
            },
        }

    def test_receipt_visibility_keeps_legacy_hidden_expired_and_empty_policies(self):
        names = ["공개브랜드", "숨김브랜드", "이전브랜드", "만료브랜드"]
        parts = [
            self.body(
                "AAAAAAAAAAA",
                name=name,
                channel_id="creator-main",
                channel_name="제작자",
                links=False,
            )
            for name in names
        ]
        body = parts[0]
        body["result"]["record"]["description"] = "\n".join(
            part["result"]["record"]["description"] for part in parts
        )
        body["result"]["advertisers"] = [part["result"]["advertisers"][0] for part in parts]
        ingest(self.job, body)
        edges = {
            edge.brand.brand: edge
            for edge in AutomaticEvidence.objects.filter(
                candidate__video_id="AAAAAAAAAAA"
            ).select_related("brand", "candidate")
        }
        # Company eligibility may come from another video's current evidence.
        ingest(
            self.job,
            self.body(
                "BBBBBBBBBBB",
                name="이전브랜드",
                channel_id="creator-other",
                channel_name="다른제작자",
                links=False,
            ),
        )
        AutomaticEvidence.objects.filter(pk=edges["이전브랜드"].pk).update(policy_version=1)
        CompanyDirectoryEntry.objects.filter(pk=edges["숨김브랜드"].brand.company_id).update(
            status="HIDDEN"
        )
        AutomaticEvidence.objects.filter(pk=edges["만료브랜드"].pk).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )
        ingest(
            self.job,
            self.body(
                "CCCCCCCCCCC",
                name="무관한공개브랜드",
                channel_id="unrelated",
                channel_name="다른채널",
                links=False,
            ),
        )
        candidate = edges["공개브랜드"].candidate
        self.assertEqual(
            public_relation_ids(candidate),
            {
                edges["공개브랜드"].brand.company_id,
                edges["이전브랜드"].brand.company_id,
            },
        )
        empty = self.body(
            "DDDDDDDDDDD",
            name="미식별브랜드",
            channel_id="empty",
            channel_name="새채널",
            links=False,
        )
        empty["result"]["advertisers"] = []
        ingest(self.job, empty)
        from matching.models import AdvertisingCandidate

        self.assertEqual(
            public_relation_ids(AdvertisingCandidate.objects.get(video_id="DDDDDDDDDDD")), set()
        )

    def test_same_name_as_creator_channel_is_held_without_evidence(self):
        counts = ingest(
            self.job,
            self.body("ABCDEFGHIJK", name="브랜드A", channel_id="ch-a", channel_name="브랜드A"),
        )
        self.assertEqual(counts["completed"], 0)
        self.assertFalse(AutomaticEvidence.objects.exists())

    def test_model_self_promo_kind_is_not_published(self):
        counts = ingest(
            self.job,
            self.body(
                "ABCDEFGHIJK",
                name="브랜드A",
                channel_id="ch-a",
                channel_name="채널A",
                kind="SELF_PROMO",
            ),
        )
        self.assertEqual(counts["completed"], 0)
        self.assertFalse(AutomaticEvidence.objects.exists())

    def test_same_name_across_channels_is_one_advertiser(self):
        ingest(
            self.job,
            self.body(
                "ABCDEFGHIJK", name="브랜드C", channel_id="ch-1", channel_name="채널1", links=False
            ),
        )
        ingest(
            self.job,
            self.body(
                "LMNOPQRSTUV", name="브랜드C", channel_id="ch-2", channel_name="채널2", links=False
            ),
        )
        ingest(
            self.job,
            self.body("WXYZabcdefg", name="브랜드C", channel_id="ch-3", channel_name="채널3"),
        )
        self.assertEqual(CompanyDirectoryEntry.objects.filter(origin="YOUTUBE").count(), 1)
        self.assertEqual(AutomaticBrand.objects.count(), 1)
        self.assertEqual(AutomaticEvidence.objects.filter(active=True).count(), 3)

    def _legacy_duplicates(self):
        """옛 규칙(채널별 분리)으로 만든 상태를 재현한다. 기준 선택 함수만 None으로 바꾼다."""
        with patch("automation.automatic_services.youtube_canonical_company", return_value=None):
            ingest(
                self.job,
                self.body(
                    "ABCDEFGHIJK",
                    name="브랜드C",
                    channel_id="ch-1",
                    channel_name="채널1",
                    links=False,
                ),
            )
            ingest(
                self.job,
                self.body(
                    "LMNOPQRSTUV",
                    name="브랜드C",
                    channel_id="ch-2",
                    channel_name="채널2",
                    links=False,
                ),
            )
        with (
            patch("automation.automatic_services.relation_hold_reason", return_value=None),
            patch("automation.automatic_services.youtube_canonical_company", return_value=None),
        ):
            ingest(
                self.job,
                self.body(
                    "QWERTYUIOPA",
                    name="브랜드D",
                    channel_id="ch-d",
                    channel_name="브랜드D",
                    links=False,
                ),
            )
        ingest_e = self.body(
            "ZXCVBNMASDF", name="브랜드E", channel_id="ch-e", channel_name="채널E", links=False
        )
        ingest(self.job, ingest_e)
        AutomaticEvidence.objects.filter(brand__brand="브랜드E").update(active=False)

    def test_cleanup_dry_run_changes_nothing(self):
        self._legacy_duplicates()
        before = list(
            CompanyDirectoryEntry.objects.filter(origin="YOUTUBE").values_list("pk", "status")
        )
        active_before = AutomaticEvidence.objects.filter(active=True).count()
        out = io.StringIO()
        call_command("remediate_youtube_advertisers", stdout=out)
        self.assertIn("계획(저장 안 함)", out.getvalue())
        self.assertEqual(
            before,
            list(
                CompanyDirectoryEntry.objects.filter(origin="YOUTUBE").values_list("pk", "status")
            ),
        )
        self.assertEqual(AutomaticEvidence.objects.filter(active=True).count(), active_before)

    def test_cleanup_apply_merges_holds_and_hides_without_evidence(self):
        self._legacy_duplicates()
        brand_c = CompanyDirectoryEntry.objects.filter(name="브랜드C").order_by("created_at", "pk")
        canonical, duplicate = brand_c[0], brand_c[1]
        self.assertEqual(brand_c.count(), 2)
        out = io.StringIO()
        call_command(
            "remediate_youtube_advertisers",
            "--apply",
            "--actor-email",
            "ops@example.test",
            stdout=out,
        )
        canonical.refresh_from_db()
        duplicate.refresh_from_db()
        self.assertEqual(canonical.status, "PUBLISHED")
        self.assertEqual(duplicate.status, "HIDDEN")
        canonical_brand = AutomaticBrand.objects.get(
            company=canonical, identity_key=canonical.observed_identity_key
        )
        self.assertEqual(
            AutomaticEvidence.objects.filter(brand=canonical_brand, active=True).count(), 2
        )
        self.assertFalse(
            AutomaticEvidence.objects.filter(brand__company=duplicate, active=True).exists()
        )
        held = CompanyDirectoryEntry.objects.filter(name="브랜드D").first()
        self.assertEqual(held.status, "HIDDEN")
        zombie = CompanyDirectoryEntry.objects.filter(name="브랜드E").first()
        self.assertEqual(zombie.status, "HIDDEN")

        second = io.StringIO()
        call_command(
            "remediate_youtube_advertisers",
            "--apply",
            "--actor-email",
            "ops@example.test",
            stdout=second,
        )
        self.assertIn("숨길 중복 기업: 0", second.getvalue())

    def test_refresh_after_merge_keeps_evidence_on_canonical_company(self):
        self._legacy_duplicates()
        call_command(
            "remediate_youtube_advertisers",
            "--apply",
            "--actor-email",
            self.operator.email,
            stdout=io.StringIO(),
        )
        canonical = CompanyDirectoryEntry.objects.get(name="브랜드C", status="PUBLISHED")
        for partial in (False, True):
            payload = self.body(
                "LMNOPQRSTUV", name="브랜드C", channel_id="ch-2", channel_name="채널2", links=False
            )
            if partial:
                payload["result"]["diagnostics"] = {"comments": {"scope": "deferred"}}
            ingest(self.job, payload)
            row = AutomaticEvidence.objects.get(candidate__video_id="LMNOPQRSTUV", active=True)
            self.assertEqual(row.brand.company_id, canonical.pk)
            self.assertEqual(row.evidence.entry_id, canonical.pk)

    def test_cleanup_keeps_disjoint_advertisers_in_same_video(self):
        payload = self.body(
            "ABCDEFGHIJK", name="브랜드C", channel_id="ch-1", channel_name="채널1", links=False
        )
        first = "브랜드C 서울 매장 할인 https://seoul.example/offer"
        second = "브랜드C 부산 매장 예약 https://busan.example/offer"
        payload["result"]["record"]["description"] = first + "\n" + second
        item = payload["result"]["advertisers"][0]
        payload["result"]["advertisers"] = [
            {**item, "excerpt": first, "link_indexes": [0]},
            {**item, "excerpt": second, "link_indexes": [1]},
        ]
        ingest(self.job, payload)
        before = set(AutomaticEvidence.objects.filter(active=True).values_list("pk", "brand_id"))
        call_command(
            "remediate_youtube_advertisers",
            "--apply",
            "--actor-email",
            self.operator.email,
            stdout=io.StringIO(),
        )
        self.assertEqual(
            set(AutomaticEvidence.objects.filter(active=True).values_list("pk", "brand_id")), before
        )
        self.assertEqual(CompanyDirectoryEntry.objects.filter(status="PUBLISHED").count(), 2)

    def test_cleanup_keeps_manual_and_human_reviewed_evidence(self):
        self._legacy_duplicates()
        reviewed = AutomaticEvidence.objects.get(brand__brand="브랜드D")
        EvidenceContext.objects.create(
            evidence=reviewed.evidence,
            candidate=reviewed.candidate,
            company=reviewed.brand.company,
            reviewed_at=timezone.now(),
            reviewed_by=self.operator,
        )
        manual_company = CompanyDirectoryEntry.objects.get(name="브랜드E")
        CompanyAdvertisingEvidence.objects.create(
            entry=manual_company,
            source="OTHER",
            url="https://manual.example/review",
            checked_on=timezone.now().date(),
        )
        call_command(
            "remediate_youtube_advertisers",
            "--apply",
            "--actor-email",
            self.operator.email,
            stdout=io.StringIO(),
        )
        reviewed.refresh_from_db()
        manual_company.refresh_from_db()
        self.assertTrue(reviewed.active)
        self.assertEqual(manual_company.status, "PUBLISHED")

    def test_database_and_python_normalization_match(self):
        for index, name in enumerate(("Ｔｅｍｕ", "스킨\u00a01004", "가\x85나", "Straße")):
            first = self.body(
                f"NORM{index:07d}",
                name=name,
                channel_id=f"channel-{index}",
                channel_name="채널",
                links=False,
            )
            ingest(self.job, first)
            second = self.body(
                f"NORM{index + 10:07d}",
                name=name_key(name),
                channel_id=f"other-{index}",
                channel_name="다른채널",
                links=False,
            )
            ingest(self.job, second)
        self.assertEqual(CompanyDirectoryEntry.objects.filter(origin="YOUTUBE").count(), 4)

    def test_stale_cleanup_plan_cannot_partially_apply(self):
        self._legacy_duplicates()
        plan = build_plan()
        CompanyDirectoryEntry.objects.filter(name="브랜드C").update(status="HIDDEN")
        with self.assertRaises(CommandError):
            apply_plan(plan, self.operator)
        self.assertTrue(AutomaticEvidence.objects.get(brand__brand="브랜드D").active)

    def test_failed_cleanup_rolls_back_holds_and_moves(self):
        self._legacy_duplicates()
        before = list(
            AutomaticEvidence.objects.order_by("pk").values_list("pk", "brand_id", "active")
        )
        with patch(
            "automation.management.commands.remediate_youtube_advertisers.transition_entries",
            side_effect=RuntimeError("isolated failure"),
        ):
            with self.assertRaises(RuntimeError):
                apply_plan(build_plan(), self.operator)
        self.assertEqual(
            list(AutomaticEvidence.objects.order_by("pk").values_list("pk", "brand_id", "active")),
            before,
        )


class LegacyCleanupGuardTests(TestCase):
    def test_regex_based_cleanup_refuses_apply(self):
        with self.assertRaises(CommandError):
            call_command("clean_unreviewed_ppl", "--actor", "missing", "--apply")


@skipUnless(connection.vendor == "postgresql", "Requires PostgreSQL advisory locks")
@override_settings(
    ADVERTISER_AUTOMATIC_ENABLED=True,
    ADVERTISER_AUTOMATIC_PUBLISH_ENABLED=True,
    ADVERTISER_RESEARCH_ENABLED=True,
)
class YouTubeIdentityRaceTests(TransactionTestCase):
    setUp = YouTubeQualityTests.setUp
    body = YouTubeQualityTests.body

    def test_catalog_sized_name_set_does_not_exhaust_postgres_lock_table(self):
        with transaction.atomic():
            lock_youtube_names(f"광고주 {index}" for index in range(20000))
            # 잠금을 유지한 상태에서도 일반 DB 작업이 정상적으로 이어져야 한다.
            self.assertEqual(CollectionJob.objects.filter(active_key=1).count(), 1)

    def test_scheduling_owns_transaction_and_preserves_checkpoint(self):
        self.job.active_key = None
        self.job.status = "PARTIAL"
        self.job.checkpoint = {"resume": "preserved"}
        self.job.save()
        apply_review([], self.operator)
        CollectorState.objects.create(pk=1, automatic_ready=True, seen_at=timezone.now())
        with override_settings(ADVERTISER_AUTOMATIC_ACTOR_ID=self.operator.pk):
            schedule_if_due()
            schedule_if_due()
        scheduled = CollectionJob.objects.get(active_key=1)
        self.assertEqual(scheduled.checkpoint, {"resume": "preserved"})
        self.assertEqual(scheduled.options["version"], VERSION)
        scheduled.active_key, scheduled.status = None, "STOPPED"
        scheduled.save()
        apply_review([], self.operator)
        AutomaticSchedule.objects.update(next_run_at=timezone.now())
        with override_settings(ADVERTISER_AUTOMATIC_ACTOR_ID=self.operator.pk):
            schedule_if_due()
        self.assertFalse(CollectionJob.objects.filter(active_key=1).exists())

    def test_parallel_first_observations_wait_and_create_one_company(self):
        first = self.body(
            "ABCDEFGHIJK", name="브랜드C", channel_id="first", channel_name="채널1", links=False
        )
        second = self.body(
            "LMNOPQRSTUV", name="브랜드C", channel_id="second", channel_name="채널2", links=False
        )

        def collect():
            close_old_connections()
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET application_name = 'youtube-identity-race'")
                return ingest(CollectionJob.objects.get(pk=self.job.pk), second)
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=1) as pool:
            with transaction.atomic():
                ingest(self.job, first)
                future = pool.submit(collect)
                waited = False
                deadline = monotonic() + 10
                while monotonic() < deadline:
                    with connection.cursor() as cursor:
                        cursor.execute("SELECT pg_stat_clear_snapshot()")
                        cursor.execute(
                            "SELECT EXISTS(SELECT 1 FROM pg_stat_activity WHERE application_name='youtube-identity-race' AND wait_event='advisory')"
                        )
                        waited = cursor.fetchone()[0]
                    if waited:
                        break
                    sleep(0.02)
                self.assertTrue(waited)
            self.assertEqual(future.result(timeout=10)["completed"], 1)
        self.assertEqual(CompanyDirectoryEntry.objects.filter(origin="YOUTUBE").count(), 1)
        self.assertEqual(AutomaticEvidence.objects.filter(active=True).count(), 2)
