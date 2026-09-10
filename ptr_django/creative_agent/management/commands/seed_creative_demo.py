from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from accounts.models import AdvertiserAccount
from creative_agent.models import CreativeDraft, CreativeProject, CreativeRevision, CreativeRun
from creative_agent.services.common import content_hash
from creative_agent.services.render import render_card
from growth.models import Product

DEMO_CARDS = [
    {
        "concept_type": "benefit_led",
        "copy": {
            "primary_text": "흩어진 업무를 한눈에 정리하고 오늘 해야 할 일에 집중하세요.",
            "headline": "작은 팀의 실행을 가볍게",
            "description": "러닝메이트로 더 선명한 하루를 시작하세요.",
            "cta": "LEARN_MORE",
        },
        "image_copy": {
            "headline": "오늘의 실행을\n한곳에서",
            "supporting": "작은 팀을 위한 가벼운 협업 도구",
            "badge": "간편한 시작",
            "cta_label": "자세히 보기",
        },
        "visual": {"palette": ["#17332B", "#F5F8EE"], "template": "service_panel_v1"},
    },
    {
        "concept_type": "audience_led",
        "copy": {
            "primary_text": "혼자 기획하고 운영하는 브랜드도 중요한 일을 놓치지 않도록 도와드려요.",
            "headline": "1인 브랜드의 든든한 러닝메이트",
            "description": "계획부터 실행까지 한 흐름으로 관리하세요.",
            "cta": "LEARN_MORE",
        },
        "image_copy": {
            "headline": "혼자여도\n빈틈없이",
            "supporting": "계획과 실행을 이어주는 러닝메이트",
            "badge": "1인 브랜드",
            "cta_label": "시작하기",
        },
        "visual": {"palette": ["#425C2B", "#F7FCEB"], "template": "service_panel_v1"},
    },
    {
        "concept_type": "problem_solution",
        "copy": {
            "primary_text": "메모, 채팅, 문서에 나뉜 할 일을 하나의 실행 목록으로 바꿔보세요.",
            "headline": "복잡한 업무를 실행으로",
            "description": "팀의 다음 행동이 분명해집니다.",
            "cta": "LEARN_MORE",
        },
        "image_copy": {
            "headline": "정리는 짧게\n실행은 빠르게",
            "supporting": "흩어진 업무가 선명한 다음 행동으로",
            "badge": "업무 정리",
            "cta_label": "둘러보기",
        },
        "visual": {"palette": ["#202A23", "#D4F884"], "template": "service_panel_v1"},
    },
]


class Command(BaseCommand):
    help = "DEBUG 환경에 AI 광고 소재 화면 검증용 데이터와 세션을 만듭니다."

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("AI 광고 소재 데모 데이터는 DEBUG=True에서만 만들 수 있습니다.")
        call_command("seed_meta_demo")
        advertiser = AdvertiserAccount.objects.get(owner_user__username="meta-dashboard-demo")
        product = Product.objects.get(advertiser=advertiser, url="https://example.com/running-mate")
        project, _ = CreativeProject.objects.get_or_create(
            advertiser=advertiser,
            product=product,
            title="러닝메이트 AI 광고",
            defaults={
                "source_url": product.url,
                "input_mode": CreativeProject.InputMode.URL,
                "manual_input": {"product_name": product.name, "description": product.tagline},
                "destination_config": {"mode": "direct_product", "url": product.url},
                "rights_attested_at": timezone.now(),
                "rights_notice_version": "creative-assets-2026-09.v1",
                "created_by": advertiser.owner_user,
            },
        )
        run, _ = CreativeRun.objects.get_or_create(
            project=project,
            sequence=1,
            defaults={
                "kind": CreativeRun.Kind.INITIAL,
                "input_version": project.input_version,
                "input_snapshot": {"product_name": product.name, "source_url": product.url},
                "input_hash": content_hash({"product": str(product.id), "version": project.input_version}),
                "status": CreativeRun.Status.READY,
                "stage": CreativeRun.Stage.FINALIZE,
                "analysis": {"product_name": product.name, "summary": product.tagline},
                "prompt_version": "creative-v1",
                "model_config": {"source": "debug-demo"},
                "budget_limit_usd": Decimal("1.50"),
                "actual_usd": Decimal("0"),
                "deadline_at": timezone.now() + timedelta(minutes=10),
                "started_at": timezone.now(),
                "completed_at": timezone.now(),
            },
        )
        for slot, payload in enumerate(DEMO_CARDS, start=1):
            draft, _ = CreativeDraft.objects.get_or_create(
                project=project,
                slot=slot,
                defaults={"concept_type": payload["concept_type"]},
            )
            if not draft.current_revision_id:
                final_asset, _thumbnail, manifest = render_card(project, payload, run=run)
                revision = CreativeRevision.objects.create(
                    draft=draft,
                    run=run,
                    number=1,
                    input_version=project.input_version,
                    payload=payload,
                    content_hash=content_hash(
                        {"payload": payload, "asset_sha256": final_asset.sha256}
                    ),
                    validation={"render_manifest": manifest, "qa": "passed"},
                    final_asset=final_asset,
                    status=CreativeRevision.Status.READY,
                    author_kind=CreativeRevision.AuthorKind.AI,
                )
                draft.current_revision = revision
                draft.save(update_fields=["current_revision"])
        self.stdout.write(self.style.SUCCESS(f"AI 광고 소재 데모 생성 완료 · project={project.id}"))
