from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib.auth import BACKEND_SESSION_KEY, HASH_SESSION_KEY, SESSION_KEY, get_user_model
from django.contrib.sessions.backends.db import SessionStore
from django.core.management.base import BaseCommand, CommandError
from django.test import override_settings
from django.utils import timezone

from accounts.models import AccountProfile, AdvertiserAccount, ConsentAcceptance, ConsentDocument
from creative_agent.management.commands.seed_creative_demo import DEMO_CARDS
from creative_agent.models import CreativeDraft, CreativeRevision, CreativeRun
from creative_agent.services.common import content_hash
from creative_agent.services.render import render_card
from seed_preparation.models import SeedCohort, SeedPreparation, SeedReview
from seed_preparation.services import approve_revisions, create_preparation, decide_review


class Command(BaseCommand):
    help = "DEBUG 환경에 Seed 준비 주요 상태와 결정적 소재 3개를 만듭니다."

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("Seed 준비 데모 데이터는 DEBUG=True에서만 만들 수 있습니다.")
        with override_settings(SEED_PREPARATION_ENABLED=True):
            user, _ = get_user_model().objects.get_or_create(username="seed-preparation-demo")
            user.is_active = True
            user.save(update_fields=["is_active"])
            profile, _ = AccountProfile.objects.update_or_create(
                user=user,
                defaults={
                    "status": AccountProfile.Status.ACTIVE,
                    "display_name": "Seed 데모 광고주",
                    "signup_completed_at": timezone.now(),
                },
            )
            advertiser, _ = AdvertiserAccount.objects.update_or_create(
                owner_user=user, defaults={"seed_preparation_enabled": True}
            )
            for document in ConsentDocument.objects.all():
                ConsentAcceptance.objects.get_or_create(
                    user=user, document=document,
                    defaults={"source": ConsentAcceptance.Source.SIGNUP},
                )
            reviewer, _ = get_user_model().objects.get_or_create(username="seed-preparation-reviewer")
            reviewer.is_staff = True
            reviewer.save(update_fields=["is_staff"])
            cohort, _ = SeedCohort.objects.get_or_create(
                slug="solo-content-demo",
                defaults={
                    "name": "1인 사업자의 반복 콘텐츠 제작",
                    "target_customer": "1인 사업자",
                    "problem": "콘텐츠 제작 시간 부족",
                    "purchase_context": "홍보 문구와 소재 준비",
                    "conversion_difficulty": "medium",
                    "include_examples": "콘텐츠 초안 자동화, 홍보 소재 제작",
                    "exclude_examples": "의료 효능, 금융 상품",
                    "status": "active",
                },
            )
            prepared = advertiser.seed_preparations.filter(product__url="https://example.com/seed-ready").first()
            if not prepared:
                prepared = create_preparation(
                    user,
                    advertiser,
                    self.payload("ready", "콘텐츠메이트"),
                )
                review = self.product_review(prepared)
                prepared.status = SeedPreparation.Status.PRODUCT_REVIEW_PENDING
                prepared.current_product_review = review
                prepared.save()
                review, prepared = decide_review(
                    review.id,
                    actor=reviewer,
                    expected_lock_version=prepared.lock_version,
                    subject_hash=review.subject_hash,
                    decision="approve",
                    checklist={"landing": True, "category": True, "evidence": True, "comparability": True},
                    cohort=cohort,
                    cohort_version=cohort.version,
                    public_reason="고객과 해결 문제가 같아 비교 가능한 Seed 경쟁군입니다.",
                )
                revisions = self.create_cards(prepared)
                prepared, batch = approve_revisions(
                    prepared,
                    {
                        "expected_input_version": prepared.project.input_version,
                        "revision_ids": [revisions[0].id, revisions[2].id],
                        "product_review_id": review.id,
                        "notice_version": "seed-preparation-2026-09.v1",
                        "confirmations": {
                            "facts": True,
                            "rights": True,
                            "future_visibility_notice": True,
                            "preparation_only": True,
                        },
                    },
                    user,
                )
                creative_review = batch.reviews.get()
                decide_review(
                    creative_review.id,
                    actor=reviewer,
                    expected_lock_version=prepared.lock_version,
                    subject_hash=batch.snapshot_hash,
                    decision="approve",
                    checklist={
                        str(item.id): {
                            "facts": True, "rights": True,
                            "destination": True, "provider_identity": True,
                        }
                        for item in (revisions[0], revisions[2])
                    },
                    public_reason="승인한 소재의 사실과 권리, 목적지와 제공자 표시를 확인했습니다.",
                )
            self.ensure_state(advertiser, user, "draft", "초안 제품", SeedPreparation.Status.DRAFT)
            self.ensure_state(advertiser, user, "input", "보완 필요 제품", SeedPreparation.Status.INPUT_REQUIRED)
            self.ensure_state(advertiser, user, "review", "검토 대기 제품", SeedPreparation.Status.PRODUCT_REVIEW_PENDING, with_review=True)
            self.ensure_state(advertiser, user, "creative", "소재 편집 제품", SeedPreparation.Status.CREATIVE_EDITING, with_review=True, cohort=cohort, reviewer=reviewer)
            session = SessionStore()
            session[SESSION_KEY] = str(user.pk)
            session[BACKEND_SESSION_KEY] = settings.AUTHENTICATION_BACKENDS[0]
            session[HASH_SESSION_KEY] = user.get_session_auth_hash()
            session["auth_version"] = profile.auth_version
            session["authenticated_at"] = timezone.now().isoformat()
            session["last_seen_at"] = timezone.now().isoformat()
            session.set_expiry(60 * 60 * 8)
            session.save()
            prepared.refresh_from_db()
            self.stdout.write(self.style.SUCCESS(f"Seed 준비 데모 생성 완료 · preparation={prepared.id}"))
            self.stdout.write(f"advertiser_id={advertiser.id}")
            self.stdout.write(f"{settings.SESSION_COOKIE_NAME}={session.session_key}")

    def payload(self, slug, name):
        return {
            "url": f"https://example.com/seed-{slug}",
            "manual_input": {
                "product_name": name,
                "provider_name": "예시 디지털 스튜디오",
                "description": "혼자 일하는 사람의 반복 콘텐츠 제작을 정리하는 예시 서비스입니다.",
                "target_audience": "반복적으로 홍보 콘텐츠를 만드는 1인 사업자",
                "benefits": ["홍보 문구 초안을 한곳에서 정리합니다."],
                "price_text": "무료 체험 후 구독",
            },
            "rights_attested": True,
            "rights_notice_version": "creative-assets-2026-09.v1",
        }

    def product_review(self, preparation):
        if preparation.workflow_version != SeedPreparation.WorkflowVersion.LEGACY:
            preparation.workflow_version = SeedPreparation.WorkflowVersion.LEGACY
            preparation.save(update_fields=["workflow_version", "updated_at"])
        input_snapshot = {
            "source_url": preparation.project.source_url,
            "manual_input": preparation.project.manual_input,
        }
        run = CreativeRun.objects.create(
            project=preparation.project,
            sequence=1,
            kind=CreativeRun.Kind.ANALYZE_ONLY,
            input_version=preparation.project.input_version,
            input_snapshot=input_snapshot,
            input_hash=content_hash(input_snapshot),
            status=CreativeRun.Status.READY,
            stage=CreativeRun.Stage.FINALIZE,
            analysis={"schema_version": 2, "policy_flags": [], "warnings": []},
            prompt_version="seed-demo-v1",
            model_config={"source": "deterministic-demo"},
            budget_limit_usd=Decimal("1.50"),
            actual_usd=Decimal("0"),
            deadline_at=timezone.now() + timedelta(minutes=10),
            started_at=timezone.now(),
            completed_at=timezone.now(),
        )
        subject = {
            "input_version": preparation.project.input_version,
            "input_snapshot": input_snapshot,
            "analysis_run_id": str(run.id),
            "analysis": run.analysis,
            "resolved_product": {
                "name": preparation.project.manual_input["product_name"],
                "provider_name": preparation.project.manual_input["provider_name"],
                "url": preparation.project.source_url,
                "description": preparation.project.manual_input["description"],
                "target_audience": preparation.project.manual_input["target_audience"],
                "benefits": preparation.project.manual_input["benefits"],
                "price_text": preparation.project.manual_input["price_text"],
            },
        }
        return SeedReview.objects.create(
            preparation=preparation,
            kind=SeedReview.Kind.PRODUCT,
            input_version=preparation.project.input_version,
            analysis_run=run,
            subject_snapshot=subject,
            subject_hash=content_hash(subject),
        )

    def create_cards(self, preparation):
        run = preparation.current_product_review.analysis_run
        revisions = []
        for slot, payload in enumerate(DEMO_CARDS, start=1):
            payload = {
                **payload,
                "concept_title": ["시간 절약", "혼자서도 선명하게", "정리에서 실행까지"][slot - 1],
                "key_message": payload["copy"]["headline"],
                "strategy": {"audience": "1인 사업자", "hook": "반복 업무", "benefit": "시간 절약", "intent": "제품 확인", "claim_ids": []},
                "destination": {"mode": "direct_product", "url": preparation.project.source_url},
                "claim_bindings": [],
                "review_items": [],
            }
            final_asset, _thumbnail, manifest = render_card(preparation.project, payload, run=run)
            draft = CreativeDraft.objects.create(project=preparation.project, slot=slot, concept_type=payload["concept_type"])
            revision = CreativeRevision.objects.create(
                draft=draft, run=run, number=1, input_version=preparation.project.input_version,
                payload=payload, content_hash=content_hash({"payload": payload, "asset": final_asset.sha256}),
                validation={"qa": "passed", "render_manifest": manifest}, final_asset=final_asset,
                status=CreativeRevision.Status.READY, author_kind=CreativeRevision.AuthorKind.AI,
            )
            draft.current_revision = revision
            draft.save(update_fields=["current_revision"])
            revisions.append(revision)
        return revisions

    def ensure_state(self, advertiser, user, slug, name, status, *, with_review=False, cohort=None, reviewer=None):
        if advertiser.seed_preparations.filter(product__url=f"https://example.com/seed-{slug}").exists():
            return
        preparation = create_preparation(user, advertiser, self.payload(slug, name))
        if with_review:
            review = self.product_review(preparation)
            preparation.status = SeedPreparation.Status.PRODUCT_REVIEW_PENDING
            preparation.current_product_review = review
            preparation.save()
            if status == SeedPreparation.Status.CREATIVE_EDITING:
                _, preparation = decide_review(
                    review.id, actor=reviewer, expected_lock_version=preparation.lock_version,
                    subject_hash=review.subject_hash, decision="approve",
                    checklist={"landing": True, "category": True, "evidence": True, "comparability": True},
                    cohort=cohort, cohort_version=cohort.version,
                    public_reason="데모 경쟁군과 고객 및 해결 문제가 같습니다.",
                )
                self.create_cards(preparation)
        elif status != SeedPreparation.Status.DRAFT:
            preparation.status = status
            preparation.last_error_code = "CONTENT_INSUFFICIENT"
            preparation.save()
