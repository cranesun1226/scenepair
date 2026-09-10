import io
import tempfile
import zipfile

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone
from PIL import Image

from accounts.models import AccountProfile, AdvertiserAccount
from creative_agent.models import (
    CreativeApproval,
    CreativeAsset,
    CreativeRegistration,
    CreativeRevision,
    CreativeRun,
)
from creative_agent.services.common import content_hash
from creative_agent.services.deletion import process_next_deletion, purge_for_user
from creative_agent.services.exports import build_export
from creative_agent.services.pipeline import process_next_job
from creative_agent.services.projects import create_project


class FakeProvider:
    def __init__(self, ready=True):
        self.ready = ready
        self.image_calls = 0

    def analyze(self, *, sources, manual_input, asset_ids):
        source_id = sources[0]["source_id"]
        return {
            "schema_version": 1,
            "identity": {
                "brand_name": manual_input.get("brand_name"),
                "product_name": manual_input.get("product_name") if self.ready else None,
                "product_type": "service",
                "description": manual_input.get("description") if self.ready else None,
                "source_ids": [source_id],
            },
            "claims": (
                [
                    {
                        "id": "c001",
                        "kind": "feature",
                        "value": "할 일을 한 화면에서 관리",
                        "source_ids": [source_id],
                        "evidence_text": "할 일을 한 화면에서 관리합니다",
                        "verification": "user_supplied",
                        "confidence": 0.9,
                        "valid_until": None,
                        "limitations": [],
                        "details": None,
                    }
                ]
                if self.ready
                else []
            ),
            "brand": {"tone": ["간결한"], "colors": ["#17332B"], "logo_asset_id": None},
            "audience_hypotheses": (
                [{"description": "할 일을 정리하는 팀", "basis_claim_ids": ["c001"]}]
                if self.ready
                else []
            ),
            "candidate_asset_ids": asset_ids,
            "missing_fields": (
                []
                if self.ready
                else [
                    {
                        "field": "product_name",
                        "reason": "제품을 특정할 수 없음",
                        "required": True,
                        "question": "제품 이름을 알려주세요.",
                    }
                ]
            ),
            "warnings": [],
            "sufficiency": {
                "identity": self.ready,
                "offering": self.ready,
                "benefit": self.ready,
                "ready": self.ready,
            },
        }

    def plan(self, *, analysis, destination, count, base_payload, scope, instruction):
        concepts = ["benefit", "feature", "problem_solution"][:count]
        return [self.payload(concept, destination) for concept in concepts]

    def payload(self, concept, destination):
        return {
            "schema_version": 1,
            "concept_type": concept,
            "concept_title": f"{concept} 관점",
            "key_message": "흩어진 할 일을 한곳에 정리",
            "copy": {
                "primary_text": "흩어진 할 일을 한곳에 모아보세요.",
                "headline": "할 일을 한눈에 정리",
                "description": "제품 기능을 확인하세요",
                "cta": "LEARN_MORE",
            },
            "image_copy": {
                "headline": "할 일을\n한눈에",
                "supporting": "흩어진 작업을 한곳에서 정리하세요",
                "badge": None,
                "cta_label": "자세히 보기",
            },
            "strategy": {
                "audience": "소규모 팀",
                "hook": "작업 정리의 번거로움",
                "benefit": "한 화면 관리",
                "intent": "실제 기능 소개",
                "claim_ids": ["c001"],
            },
            "visual": {
                "template": "service_panel_v1",
                "hero_asset_id": None,
                "logo_asset_id": None,
                "palette": ["#17332B", "#F6F4EC"],
                "focal_point": {"x": 0.5, "y": 0.5},
                "background_prompt": "차분한 추상 배경",
                "negative_constraints": ["글자 생성 금지"],
            },
            "destination": {
                "mode": destination.get("mode", "direct_product"),
                "url": destination.get("url") or None,
            },
            "claim_bindings": [{"field": "copy.primary_text", "claim_ids": ["c001"]}],
            "review_items": [],
        }

    def generate_background(self, payload):
        self.image_calls += 1
        image = Image.new("RGB", (1024, 1536), (86, 111, 101))
        output = io.BytesIO()
        image.save(output, "PNG")
        return output.getvalue()


@override_settings(AI_CREATIVE_ENABLED=True)
class CreativePipelineTests(TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.storage_override = self.settings(CREATIVE_STORAGE_ROOT=self.directory.name)
        self.storage_override.enable()
        self.user = get_user_model().objects.create_user("pipeline-owner")
        AccountProfile.objects.create(
            user=self.user,
            status=AccountProfile.Status.ACTIVE,
            display_name="소유자",
            signup_completed_at=timezone.now(),
        )
        self.advertiser = AdvertiserAccount.objects.create(owner_user=self.user)

    def tearDown(self):
        self.storage_override.disable()
        self.directory.cleanup()

    def project(self, *, complete=True):
        manual = (
            {
                "product_name": "테스트 서비스",
                "description": "할 일을 한 화면에서 관리하는 서비스",
                "benefits": ["업무를 한곳에서 정리"],
                "locale": "ko-KR",
            }
            if complete
            else {"description": "정보가 부족함", "locale": "ko-KR"}
        )
        return create_project(
            self.user,
            self.advertiser,
            {"manual_input": manual, "start": True},
        )

    def drain(self, provider):
        for _ in range(30):
            if not process_next_job(provider=provider):
                return
        self.fail("작업 큐가 제한 횟수 안에 종료되지 않았습니다.")

    def test_manual_input_generates_three_valid_cards(self):
        project, run = self.project()
        provider = FakeProvider()
        self.drain(provider)
        run.refresh_from_db()

        self.assertEqual(run.status, CreativeRun.Status.READY)
        self.assertEqual(provider.image_calls, 3)
        self.assertEqual(project.drafts.count(), 3)
        self.assertEqual(
            CreativeRevision.objects.filter(run=run, status=CreativeRevision.Status.READY).count(),
            3,
        )
        self.assertEqual(
            CreativeAsset.objects.filter(project=project, kind=CreativeAsset.Kind.FINAL_CARD).count(),
            3,
        )
        for asset in CreativeAsset.objects.filter(kind=CreativeAsset.Kind.FINAL_CARD):
            self.assertEqual((asset.width, asset.height, asset.mime_type), (1440, 1800, "image/png"))
            self.assertLessEqual(asset.byte_size, 10 * 1024 * 1024)

    def test_insufficient_input_stops_before_image_generation(self):
        _project, run = self.project(complete=False)
        provider = FakeProvider(ready=False)
        self.drain(provider)
        run.refresh_from_db()
        self.assertEqual(run.status, CreativeRun.Status.NEEDS_INPUT)
        self.assertEqual(run.error_code, "CONTENT_INSUFFICIENT")
        self.assertEqual(provider.image_calls, 0)

    def test_approval_export_uses_the_same_final_image_and_deletion_removes_it(self):
        project, run = self.project()
        self.drain(FakeProvider())
        revision = CreativeRevision.objects.filter(run=run, status="ready").first()
        snapshot = {
            "schema_version": 1,
            "project_id": str(project.id),
            "revision_id": str(revision.id),
            "payload": revision.payload,
            "asset_sha256": revision.final_asset.sha256,
            "destination": {},
        }
        approval = CreativeApproval.objects.create(
            project=project,
            revision=revision,
            snapshot=snapshot,
            snapshot_hash=content_hash(snapshot),
            approved_by=self.user,
        )
        registration_snapshot = {
            "schema_version": 1,
            "approval_hash": approval.snapshot_hash,
            "publish_config": None,
            "destination": {},
        }
        registration = CreativeRegistration.objects.create(
            project=project,
            approval=approval,
            destination_mode="direct_product",
            channel="manual",
            snapshot=registration_snapshot,
            snapshot_hash=content_hash(registration_snapshot),
            dedupe_key=f"test:{approval.id}",
        )
        export_asset, created = build_export(registration)
        self.assertTrue(created)
        with zipfile.ZipFile(io.BytesIO(open_export(export_asset))) as archive:
            self.assertEqual(
                set(archive.namelist()),
                {"creative.png", "thumbnail.png", "copy.json", "campaign-draft.json", "사용안내.md"},
            )
            self.assertEqual(
                content_hash_bytes(archive.read("creative.png")),
                revision.final_asset.sha256,
            )

        self.assertGreater(purge_for_user(self.user), 0)
        project.refresh_from_db()
        self.assertEqual(project.status, "deleting")
        self.assertEqual(project.manual_input, {})
        while process_next_deletion():
            pass
        self.assertFalse(CreativeAsset.objects.exclude(status="deleted").exists())


def open_export(asset):
    from creative_agent.services.storage import read_bytes

    return read_bytes(asset.storage_key)


def content_hash_bytes(value):
    import hashlib

    return hashlib.sha256(value).hexdigest()
