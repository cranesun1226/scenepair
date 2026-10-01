"""Isolated smoke only: official workflow works with API approvals OFF.

No remote sources, real candidate intake, owner permission claim or production run.
"""
import copy
import os

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import override_settings

from advertiser_research.models import OfficialSourceReview
from advertiser_research.official_sources import register_draft, review_candidate, save_candidate
from advertiser_research.test_official_sources import example, image
from matching.directory_services import transition_entries
from matching.logo_candidates import transition_logo_candidates
from matching.models import CompanyAdvertisingEvidence, CompanyDirectoryEntry, CompanyLogoCandidate

assert os.environ["SMOKE_PROJECT"].startswith("porturun-smoke-")
with override_settings(ADVERTISER_RESEARCH_ENABLED=False,
                       YOUTUBE_DERIVED_TERMS_ACCEPTED=False,
                       YOUTUBE_ADVERTISER_DERIVATION_APPROVED=False):
    actor = get_user_model().objects.get(username="smoke-research")
    payload = example(brand="격리 공식 검수 가상 브랜드", operator="격리 합성 법인",
                      website="https://isolated-official.example.com")
    candidate, _ = save_candidate(actor, payload, expected_revision=0, upload=image())
    candidate = review_candidate(actor, candidate.pk, expected_revision=1, approve=True,
                                 reason="격리 합성 자료 검수; 실제 권리자 허락 아님")
    entry, _ = register_draft(actor, candidate.pk, expected_revision=candidate.revision)
    logos = CompanyLogoCandidate.objects.filter(entry=entry)
    transition_logo_candidates(actor, logos, "approve")
    transition_logo_candidates(actor, logos, "apply")
    entries = CompanyDirectoryEntry.objects.filter(pk=entry.pk)
    assert transition_entries(actor, entries, "publish") == 1
    try:
        CompanyAdvertisingEvidence.objects.create(entry=entry, source="YOUTUBE",
            url="https://www.youtube.com/watch?v=ABCDEFGHIJK")
    except ValidationError:
        pass
    else:
        raise AssertionError("API approval OFF must block mixed source")
    assert entry.evidence.count() == 1 and entry.evidence.get().source == "OTHER"
    changed = copy.deepcopy(payload)
    changed["fields"]["description"]["value"] = "격리 공식 출처 수정; 재검수 대기"
    original_snapshot = candidate.approved_review
    candidate, _ = save_candidate(actor, changed, expected_revision=candidate.revision)
    entry.refresh_from_db()
    assert entry.status == "DRAFT" and candidate.status == "HELD"
    assert candidate.approved_review_id is None
    assert OfficialSourceReview.objects.get(pk=original_snapshot.pk).payload == payload
print("공식 검수 격리 smoke: API/수집 OFF에서 순수 공식 흐름, 혼합 쓰기 거부, 변경 시 비공개/승인 무효화 통과")
