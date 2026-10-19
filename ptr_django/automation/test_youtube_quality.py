"""YOUTUBE 광고주 품질: 구조적 보류·같은 광고주명 기업 통합·기존 데이터 정리 명령."""

import io
import uuid
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.utils import timezone

from accounts.operator_roles import OPERATIONS_MANAGER, sync_operator_roles
from matching.models import CompanyDirectoryEntry

from .automatic_services import ingest
from .models import AutomaticBrand, AutomaticEvidence, CollectionJob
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


class LegacyCleanupGuardTests(TestCase):
    def test_regex_based_cleanup_refuses_apply(self):
        with self.assertRaises(CommandError):
            call_command("clean_unreviewed_ppl", "--actor", "missing", "--apply")
