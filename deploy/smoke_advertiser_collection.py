"""격리 운영 DB에서만 실행하는 광고주 수집 HTTP 통합 스모크."""

import os

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError

from accounts.operator_roles import OPERATIONS_MANAGER
from advertiser_research.collection import report_capabilities, start_job
from advertiser_research.models import BrandSuggestion, CollectionBatch, CollectionJob
from advertiser_research.services import review_brand
from matching.models import AdvertisingCandidate, CompanyAdvertisingEvidence, CompanyDirectoryEntry

assert os.environ.get("SMOKE_PROJECT", "").startswith("porturun-smoke-")
if os.environ["SMOKE_RESEARCH_STAGE"] == "actor":
    actor = get_user_model().objects.create_user(username="smoke-research", is_staff=True)
    actor.groups.add(Group.objects.get(name=OPERATIONS_MANAGER))
elif os.environ["SMOKE_RESEARCH_STAGE"] == "seed":
    actor = get_user_model().objects.get(username="smoke-research")
    from compliance.models import ReleaseApproval
    from compliance.content import POLICY_HASH
    from compliance.advertiser_policy import ADVERTISER_SCOPE
    from django.utils import timezone

    ReleaseApproval.objects.update_or_create(kind="YOUTUBE", defaults={
        "decision": "SATISFIED", "policy_hash": POLICY_HASH, "evidence_reference": "synthetic-smoke-only",
        "scope": ADVERTISER_SCOPE, "approved_at": timezone.now(), "reviewed_by": actor,
    })
    report_capabilities({"policy_version": 2, "extraction_approved": False})
    try:
        start_job(actor)
    except ValidationError:
        pass
    else:
        raise AssertionError("미승인 상태에서 수집을 시작하면 안 됩니다")
    report_capabilities({"policy_version": 2, "extraction_approved": True})
    start_job(get_user_model().objects.get(username="smoke-research"), terms=["식품"])
else:
    actor = get_user_model().objects.get(username="smoke-research")
    job = CollectionJob.objects.get(requested_by=actor)
    assert job.status == "COMPLETE" and job.active_key is None
    assert job.stats["created"] == 2
    assert CollectionBatch.objects.filter(job=job).count() == 2
    assert AdvertisingCandidate.objects.count() == 2
    assert not CompanyAdvertisingEvidence.objects.exists()
    paid = BrandSuggestion.objects.get(candidate__video_id="ABCDEFGHIJK")
    gift = BrandSuggestion.objects.get(candidate__video_id="ZYXWVUTSRQP")
    assert not AdvertisingCandidate.objects.filter(video_id="LMNOPQRSTUV").exists()
    assert paid.brand == "브랜드" and gift.brand == ""
    company = CompanyDirectoryEntry.objects.create(
        name="검증용 광고주", website="https://brand.example"
    )
    values = {
        "brand": "검증용 브랜드",
        "company": company,
        "kind": "PAID",
        "status": "CONFIRMED",
        "evidence_excerpt": "브랜드의 유료광고 포함이라는 명시적 고지를 확인",
        "company_verified_source": "https://brand.example/about",
        "company_verified_excerpt": "공식 사업자 고지에서 브랜드 운영 법인을 확인",
    }
    review_brand(actor, paid.pk, {**values, "expected_revision": paid.revision})
    try:
        review_brand(
            actor, gift.pk, {**values, "kind": "PRODUCT_GIFT", "expected_revision": gift.revision}
        )
    except ValidationError:
        pass
    else:
        raise AssertionError("제품 제공을 유료 광고주로 확정할 수 없어야 합니다.")
    review_brand(
        actor,
        gift.pk,
        {
            "status": "IGNORED",
            "review_note": "직접 검수하여 광고주 연결을 제외함",
            "expected_revision": gift.revision,
        },
    )
    company.refresh_from_db()
    assert company.status == "DRAFT"
    assert CompanyAdvertisingEvidence.objects.count() == 1
    assert BrandSuggestion.objects.filter(status="CONFIRMED").count() == 1
    assert BrandSuggestion.objects.filter(status="IGNORED").count() == 1
    print("광고주 HTTP 통합: 요청·자동 등록·기업 확인·유료 관계만 확정·제외·공개 분리 통과")
