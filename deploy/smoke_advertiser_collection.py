"""격리 운영 DB에서 수동 작업 종료와 원문 광고주 HTTP 결과·감사를 확인한다."""

import os
import uuid
from datetime import timedelta

from accounts.operator_roles import OPERATIONS_MANAGER
from automation.collection import start_job
from automation.models import (
    AutomaticDecision,
    AutomaticEvidence,
    AutomaticObservation,
    BrandSuggestion,
    CollectionBatch,
    CollectionJob,
    VideoSnapshot,
)
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.utils import timezone
from matching.models import AdvertisingCandidate, CompanyDirectoryEntry, OperationLog

assert os.environ.get("SMOKE_PROJECT", "").startswith("porturun-smoke-")
stage = os.environ["SMOKE_RESEARCH_STAGE"]
if stage == "actor":
    actor = get_user_model().objects.create_user(
        username="smoke-research", is_staff=True
    )
    actor.groups.add(Group.objects.get(name=OPERATIONS_MANAGER))
    print("smoke-automatic-actor=" + str(actor.pk))
elif stage == "seed":
    actor = get_user_model().objects.get(username="smoke-research")
    print("smoke-automatic-actor=" + str(actor.pk))
    try:
        start_job(actor)
    except ValidationError:
        pass
    else:
        raise AssertionError("종료한 수동 수집을 새로 발급할 수 없어야 합니다.")
    # 이전 원문·검수 후보·기업 ID·영수증을 실제 종료 행과 함께 보존 기준으로 둔다.
    company = CompanyDirectoryEntry.objects.create(
        name="자동 스모크A", website="https://manual-smoke.example", created_by=actor
    )
    candidate = AdvertisingCandidate.objects.create(
        video_id="OLDRAWVID01",
        url="https://www.youtube.com/watch?v=OLDRAWVID01",
        imported_by=actor,
    )
    now = timezone.now()
    VideoSnapshot.objects.create(
        candidate=candidate,
        channel_id="legacy-smoke-channel",
        paid_promotion=True,
        fetched_at=now,
        expires_at=now + timedelta(days=30),
        payload={"description": "보존할 과거 원문", "fetched_at": now.isoformat()},
    )
    BrandSuggestion.objects.create(
        candidate=candidate,
        brand="자동 스모크A",
        company=company,
        fetched_at=now,
        proposed={"legacy_receipt": "preserve"},
        review_note="보존할 수동 검수 이력",
    )
    job = CollectionJob.objects.create(
        requested_by=actor,
        kind="research",
        options={"days": 30, "terms": ["식품"], "policy_version": 2},
        checkpoint={"run_id": str(uuid.uuid4())},
        stats={"created": 2},
    )
    CollectionBatch.objects.create(
        job=job, key=uuid.uuid4(), digest="a" * 64, counts={"created": 2}
    )
    OperationLog.objects.create(
        actor=actor, action="수집 스모크 과거 감사", reason=str(job.pk)
    )
else:
    from automation.automatic_services import supply_totals

    assert stage == "assert"
    actor = get_user_model().objects.get(username="smoke-research")
    legacy = CollectionJob.objects.get(requested_by=actor, kind="research")
    assert (legacy.status, legacy.reason, legacy.active_key, legacy.lease_token) == (
        "STOPPED",
        "retired_workflow",
        None,
        None,
    )
    assert legacy.lease_until is None and legacy.stats == {"created": 2}
    assert uuid.UUID(legacy.checkpoint["run_id"])
    receipt = CollectionBatch.objects.get(job=legacy)
    assert receipt.digest == "a" * 64 and receipt.counts == {"created": 2}
    assert OperationLog.objects.filter(
        actor=actor, action="수집 스모크 과거 감사", reason=str(legacy.pk)
    ).exists()
    assert OperationLog.objects.filter(actor=actor, action="수집 작업 종료").exists()
    old = BrandSuggestion.objects.get(candidate__video_id="OLDRAWVID01")
    assert old.review_note == "보존할 수동 검수 이력"
    assert (
        old.proposed == {"legacy_receipt": "preserve"}
        and old.company.origin == "MANUAL"
    )
    assert (
        VideoSnapshot.objects.get(candidate=old.candidate).payload["description"]
        == "보존할 과거 원문"
    )
    job = CollectionJob.objects.get(requested_by=actor, kind="automatic")
    assert job.status == "COMPLETE" and job.active_key is None
    assert job.stats["llm_calls"] == 1 and job.stats["completed"] == 2
    assert job.stats["held"] == 2
    assert job.stats["llm_initial_calls"] == 1 and job.stats["llm_repair_calls"] == 0
    # uploads와 검색이 같은 분석 대기열로 합쳐져 재판정/재공개하지 않는다.
    assert job.stats.get("llm_cache_hits", 0) == 0
    assert supply_totals(CollectionBatch.objects.filter(job=job)) == {
        "newly_public_videos": 1,
        "updated_public_videos": 0,
        "new_relations": 2,
    }
    assert CollectionBatch.objects.filter(job=job).count() == 3
    assert AutomaticDecision.objects.filter(receipt__job=job).count() == 3
    candidate = AdvertisingCandidate.objects.get(video_id="ABCDEFGHIJK")
    relations = list(
        AutomaticEvidence.objects.filter(candidate=candidate).select_related(
            "brand__company"
        )
    )
    assert len(relations) == 2 and all(
        item.active and item.policy_version == 2 for item in relations
    )
    assert {item.brand.brand for item in relations} == {"자동 스모크A", "자동 스모크B"}
    assert all(item.evidence.video_id == candidate.video_id for item in relations)
    assert all(item.brand.company.origin == "YOUTUBE" for item in relations)
    assert all(item.brand.company.status == "PUBLISHED" for item in relations)
    assert all(
        not item.brand.company.website and not item.brand.company.logo_required
        for item in relations
    )
    assert old.company_id not in {item.brand.company_id for item in relations}
    source_by_name = {item.brand.brand: item for item in relations}
    assert source_by_name["자동 스모크A"].source_links == [
        {"url": "https://ictmarket.or.kr:8443/promotion?id=5", "source": "DESCRIPTION"}
    ]
    assert source_by_name["자동 스모크B"].source_links == [
        {"url": "https://ajd.kr/smoke", "source": "CREATOR_COMMENT"}
    ]
    observation = AutomaticObservation.objects.get(candidate=candidate)
    assert observation.state == "VERIFIED" and not observation.reason
    assert [
        (item["name"], item["state"]) for item in observation.payload["advertisers"]
    ] == [
        ("자동 스모크A", "VERIFIED"),
        ("자동 스모크B", "VERIFIED"),
        ("판매처C", "HELD"),
    ]
    assert not CompanyDirectoryEntry.objects.filter(
        origin="YOUTUBE", name="판매처C"
    ).exists()
    assert not AutomaticEvidence.objects.filter(
        candidate__video_id__in=["LMNOPQRSTUV", "ZYXWVUTSRQP"]
    ).exists()
    print(
        "광고주 HTTP 통합: 수동 종료·감사 보존·영상1:광고주2·제작자 댓글·원문 링크·서버 공개 검증 통과"
    )
