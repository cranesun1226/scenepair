"""자체 채널 LLM 재판정 절차: 내보내기, 쓰기 없는 차이 검토, 반영, 원문 없는 근거 보관."""

import io
import json
import tempfile
import uuid
from pathlib import Path

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.utils import timezone

from accounts.operator_roles import OPERATIONS_MANAGER, sync_operator_roles
from matching.models import CompanyDirectoryEntry

from .automatic_services import ingest
from .management.commands.rejudge_youtube_advertisers import (
    apply_review,
    build_review,
    export_payload,
)
from .models import AutomaticEvidence, CollectionJob
from .youtube_advertiser_contract import MODEL, VERSION


def body(video_id, *, name, channel_name, kind="PAID", channel_id=None, links=False):
    text = f"{name}의 유료광고를 포함합니다. {name} 구매 혜택"
    if links:
        text += " https://rejudge-brand.example/buy"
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
        "channel_id": channel_id or "ch-" + video_id,
        "published_on": "2026-09-01",
        "title_source_version": 1,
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


@override_settings(
    ADVERTISER_AUTOMATIC_ENABLED=True,
    ADVERTISER_AUTOMATIC_PUBLISH_ENABLED=True,
    ADVERTISER_RESEARCH_ENABLED=True,
)
class RejudgeTests(TestCase):
    def setUp(self):
        sync_operator_roles()
        self.operator = get_user_model().objects.create_user(
            username="rejudge-operator", email="rejudge@example.test", is_staff=True
        )
        self.operator.groups.add(Group.objects.get(name=OPERATIONS_MANAGER))
        self.job = CollectionJob.objects.create(
            requested_by=self.operator,
            kind="automatic",
            options={"version": VERSION, "min_views": 10000},
        )
        # 채널명이 광고주명을 포함하는 자체 채널 후보(재판정 대상)와 무관한 후보(대상 아님).
        ingest(self.job, body("OVERLAP0001", name="브랜드A", channel_name="브랜드A리뷰"))
        ingest(self.job, body("UNRELATED01", name="브랜드B", channel_name="무관채널"))

    def test_export_selects_only_overlapping_active_relations(self):
        payload = export_payload()
        self.assertEqual(payload["video_ids"], ["OVERLAP0001"])
        self.assertEqual(payload["relations"], 1)

    def test_review_reports_difference_without_writing(self):
        before = list(AutomaticEvidence.objects.values_list("pk", "active"))
        record = body("OVERLAP0001", name="브랜드A", channel_name="브랜드A리뷰")["result"]["record"]
        results = [
            {
                "video_id": "OVERLAP0001",
                "status": "ok",
                "record": record,
                "advertisers": [
                    {
                        "name": "브랜드A",
                        "product": "",
                        "kind": "SELF_PROMO",
                        "source_field": "description",
                        "excerpt": record["description"],
                        "link_indexes": [],
                        "aliases": [],
                        "keywords": [],
                    }
                ],
                "diagnostics": {},
            }
        ]
        review = build_review(results, self.operator)
        self.assertEqual(review.removed["브랜드A"], 1)
        self.assertEqual(sum(review.added.values()), 0)
        self.assertEqual(list(AutomaticEvidence.objects.values_list("pk", "active")), before)

    def test_apply_removes_model_self_promo_and_archives_missing_source(self):
        record = body("OVERLAP0001", name="브랜드A", channel_name="브랜드A리뷰")["result"]["record"]
        results = [
            {
                "video_id": "OVERLAP0001",
                "status": "ok",
                "record": record,
                "advertisers": [
                    {
                        "name": "브랜드A",
                        "product": "",
                        "kind": "SELF_PROMO",
                        "source_field": "description",
                        "excerpt": record["description"],
                        "link_indexes": [],
                        "aliases": [],
                        "keywords": [],
                    }
                ],
                "diagnostics": {},
            },
            {"video_id": "GONE0000001", "status": "no_record"},
        ]
        counts = apply_review(results, self.operator)
        self.assertEqual(counts["applied"], 1)
        self.assertFalse(
            AutomaticEvidence.objects.filter(
                candidate__video_id="OVERLAP0001", active=True
            ).exists()
        )
        unrelated = AutomaticEvidence.objects.get(candidate__video_id="UNRELATED01")
        self.assertTrue(unrelated.active)

    def test_archive_keeps_rows_for_videos_without_raw_text(self):
        results = [{"video_id": "OVERLAP0001", "status": "no_record"}]
        counts = apply_review(results, self.operator)
        self.assertEqual(counts["archived_relations"], 1)
        row = AutomaticEvidence.objects.get(candidate__video_id="OVERLAP0001")
        self.assertFalse(row.active)
        self.assertTrue(AutomaticEvidence.objects.filter(pk=row.pk).exists())
        self.assertTrue(CompanyDirectoryEntry.objects.filter(pk=row.brand.company_id).exists())

    def test_command_requires_manager_to_apply(self):
        viewer = get_user_model().objects.create_user(username="plain", email="plain@example.test")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "results.json"
            path.write_text(
                json.dumps({"model": MODEL, "version": VERSION, "results": []}), encoding="utf-8"
            )
            with self.assertRaises((PermissionDenied, CommandError)):
                call_command(
                    "rejudge_youtube_advertisers",
                    "--judgments",
                    str(path),
                    "--apply",
                    "--actor-email",
                    viewer.email,
                    stdout=io.StringIO(),
                )

    def test_export_command_prints_json(self):
        out = io.StringIO()
        call_command("rejudge_youtube_advertisers", "--export", stdout=out)
        self.assertEqual(json.loads(out.getvalue())["video_ids"], ["OVERLAP0001"])

    def test_preview_includes_no_record_archives_and_rolls_back_audit_job(self):
        results = [{"video_id": "OVERLAP0001", "status": "no_record"}]
        jobs_before = CollectionJob.objects.count()
        review = build_review(results, self.operator)
        self.assertEqual(review.removed["브랜드A"], 1)
        self.assertTrue(AutomaticEvidence.objects.get(candidate__video_id="OVERLAP0001").active)
        self.assertEqual(CollectionJob.objects.count(), jobs_before)
        self.assertEqual(apply_review(results, self.operator)["archived_relations"], 1)

    def test_preview_respects_newer_snapshot_and_server_rejections(self):
        result = body("OVERLAP0001", name="브랜드A", channel_name="브랜드A리뷰", kind="SELF_PROMO")[
            "result"
        ]
        result.update(status="ok", video_id="OVERLAP0001")
        result["record"]["fetched_at"] = "2020-01-01T00:00:00+00:00"
        review = build_review([result], self.operator)
        self.assertEqual(review.summary["rejected_by_server"], 1)
        self.assertEqual(sum(review.removed.values()), 0)

    def test_mismatched_and_duplicate_ids_fail_before_any_changes(self):
        result = body("OVERLAP0001", name="브랜드A", channel_name="브랜드A리뷰")["result"]
        result.update(status="ok", video_id="UNRELATED01")
        jobs_before = CollectionJob.objects.count()
        for results in ([result], [{"video_id": "OVERLAP0001", "status": "no_record"}] * 2, [None]):
            with self.assertRaises(CommandError):
                apply_review(results, self.operator)
        self.assertEqual(CollectionJob.objects.count(), jobs_before)
        self.assertEqual(AutomaticEvidence.objects.filter(active=True).count(), 2)
