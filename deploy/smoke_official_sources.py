"""Isolated smoke only: official workflow works with API approvals OFF.

No remote sources, real candidate intake, owner permission claim or production run.
"""
import copy
import io
import json
import os
import tempfile
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import override_settings

from advertiser_research.models import OfficialSourceReview
from advertiser_research.official_sources import register_draft, review_candidate, save_candidate
from advertiser_research.test_official_sources import example, image
from advertiser_research.test_profile_logos import profile_logo
from advertiser_research.test_text_profiles import profile
from matching.advertisers import advertiser_data, visible_advertisers
from matching.directory_services import transition_entries
from matching.logo_candidates import transition_logo_candidates
from matching.models import (
    CompanyAdvertisingEvidence,
    CompanyDirectoryEntry,
    CompanyDirectoryLogo,
    CompanyLogoCandidate,
    OperationLog,
)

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
    factual = profile("격리 텍스트 사실 브랜드", "격리 텍스트 법인", "https://isolated-text.example.com")
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "profiles.jsonl"
        path.write_text(json.dumps(factual), encoding="utf-8")
        options = {"publish_reviewed_text": True, "actor_id": actor.pk,
                   "review_reason": "격리 합성 사실 검수; 실제 회사 참여나 이미지 권리 주장 없음"}
        output = io.StringIO()
        call_command("official_source_pilot", str(path), stdout=output, **options)
        result = json.loads(output.getvalue())
        assert result["rows"][0]["decision"] == "PUBLISHED"
        text_entry = CompanyDirectoryEntry.objects.get(name="격리 텍스트 사실 브랜드")
        assert not CompanyDirectoryLogo.objects.filter(entry=text_entry).exists()
        assert not CompanyLogoCandidate.objects.filter(entry=text_entry).exists()
        data = advertiser_data(visible_advertisers(summary=True).get(pk=text_entry.pk))
        assert data["logo_url"] is None and not data["account_linked"]
        assert data["evidence"][0]["published_on"] is None
        assert data["evidence"][0]["source_label"] == "공식 기업 정보 · 협업 의사 미확인"
        before = (OfficialSourceReview.objects.count(), OperationLog.objects.count())
        call_command("official_source_pilot", str(path), stdout=io.StringIO(), **options)
        assert before == (OfficialSourceReview.objects.count(), OperationLog.objects.count())
    factual_logo = profile_logo()
    factual_logo["brand"] = "격리 검수 로고 사실 브랜드"
    candidate, _ = save_candidate(actor, factual_logo, expected_revision=0, upload=image())
    candidate = review_candidate(actor, candidate.pk, expected_revision=candidate.revision,
        approve=True, reason="격리 합성 표시 맥락·원본·픽셀 검수; 실제 사용 허락 아님")
    entry, _ = register_draft(actor, candidate.pk, expected_revision=candidate.revision)
    try:
        transition_entries(actor, CompanyDirectoryEntry.objects.filter(pk=entry.pk), "publish")
    except ValidationError:
        pass
    else:
        raise AssertionError("Factual logo requires separate reviewed application")
    logos = CompanyLogoCandidate.objects.filter(entry=entry)
    transition_logo_candidates(actor, logos, "approve")
    transition_logo_candidates(actor, logos, "apply")
    transition_entries(actor, CompanyDirectoryEntry.objects.filter(pk=entry.pk), "publish")
    data = advertiser_data(visible_advertisers(summary=True).get(pk=entry.pk))
    assert data["logo_url"] and not data["account_linked"] and not data["delivery_available"]
    assert data["evidence"][0]["published_on"] is None
    assert data["evidence"][0]["source_label"] == "공식 기업 정보 · 협업 의사 미확인"
    assert candidate.approved_review.payload["logo"]["use_review"] == "CONTEXTUAL_ASSESSMENT"
    changed_use = copy.deepcopy(candidate.payload)
    changed_use["logo"]["source_basis"] = "격리 합성 공식 로고 출처 관계 재검토"
    candidate, _ = save_candidate(actor, changed_use, expected_revision=candidate.revision)
    candidate = review_candidate(actor, candidate.pk, expected_revision=candidate.revision,
        approve=True, reason="격리 합성 사용 범위 갱신; 실제 권리 허락 아님")
    register_draft(actor, candidate.pk, expected_revision=candidate.revision)
    try:
        transition_entries(actor, CompanyDirectoryEntry.objects.filter(pk=entry.pk), "publish")
    except ValidationError:
        pass
    else:
        raise AssertionError("A prior applied logo cannot approve a new official use review")
    pending_ids = list(CompanyLogoCandidate.objects.filter(entry=entry, status="PENDING").values_list("pk", flat=True))
    new_logos = CompanyLogoCandidate.objects.filter(pk__in=pending_ids)
    transition_logo_candidates(actor, new_logos, "approve")
    transition_logo_candidates(actor, new_logos, "apply")
    transition_entries(actor, CompanyDirectoryEntry.objects.filter(pk=entry.pk), "publish")
print("공식 검수 격리 smoke: API/수집 OFF에서 순수 공식 흐름, 혼합 쓰기 거부, 변경 시 비공개/승인 무효화 통과")
