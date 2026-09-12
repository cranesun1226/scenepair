import copy

from django.utils import timezone

from creative_agent.models import CreativeRevision
from creative_agent.services.common import content_hash

from .models import SeedAssessment, SeedCohort, SeedReview
from .validity import SeedValidityError, verify_asset

POLICY_VERSION = "seed-assessment-2026-09.v1"
REQUIRED_PRODUCT_FIELDS = {
    "name": "product_name",
    "provider_name": "provider_name",
    "description": "description",
    "target_audience": "target_audience",
    "benefits": "benefits",
}
REVIEW_POLICY_CODES = {
    "CLAIM_CONFLICT",
    "RIGHTS_RISK",
    "UNSUPPORTED_CATEGORY_SUSPECTED",
}


def _source_evidence(run, analysis):
    available = {str(value) for value in run.sources.values_list("id", flat=True)}
    evidence = []
    invalid = False
    for claim in analysis.get("claims", []):
        source_ids = set(claim.get("source_ids", []))
        if not source_ids or not source_ids <= available:
            invalid = True
        evidence.append(
            {
                "claim_id": claim.get("id"),
                "source_ids": sorted(source_ids),
                "verification": claim.get("verification"),
            }
        )
    declared = set(analysis.get("provider_name_source_ids", [])) | set(
        analysis.get("support_evidence", [])
    )
    for comparison in analysis.get("comparison_evidence", []):
        declared.update(comparison.get("source_ids", []))
    if declared and not declared <= available:
        invalid = True
    evidence.append({"declared_source_ids": sorted(declared)})
    return evidence, invalid


def decide_product_assessment(preparation, run, product, analysis):
    """모델 결과를 신뢰하지 않고 서버의 결정 규칙으로 제품 판정을 만든다."""
    requested_fields = [
        field for key, field in REQUIRED_PRODUCT_FIELDS.items() if not product.get(key)
    ]
    reason_codes = []
    evidence, invalid_evidence = _source_evidence(run, analysis)
    source_statuses = list(run.sources.values_list("status", "error_code"))
    if any(status == "blocked" for status, _code in source_statuses):
        reason_codes.append("UNSAFE_URL")
    if invalid_evidence:
        reason_codes.append("CLAIM_CONFLICT")
    if not analysis.get("sufficiency", {}).get("ready") or requested_fields:
        reason_codes.append("CONTENT_INSUFFICIENT")
        requested_fields.extend(
            item.get("field")
            for item in analysis.get("missing_fields", [])
            if item.get("required") and item.get("field")
        )
    if not preparation.project.rights_attested_at:
        reason_codes.append("RIGHTS_REQUIRED")
        requested_fields.append("rights_attested")
    for flag in analysis.get("policy_flags", []):
        code = str(flag.get("code", "")).upper()
        if code:
            reason_codes.append(
                code if code in REVIEW_POLICY_CODES else "UNSUPPORTED_CATEGORY_SUSPECTED"
            )

    cohort = None
    cohort_snapshot = {}
    candidates = [
        item for item in analysis.get("cohort_candidates", [])
        if item.get("confidence", 0) >= 0.90
    ]
    if not reason_codes and len(candidates) == 1:
        cohort = SeedCohort.objects.filter(
            pk=candidates[0].get("cohort_id"),
            status=SeedCohort.Status.ACTIVE,
            conversion_difficulty=analysis.get("competitive_profile", {}).get(
                "conversion_difficulty"
            ),
        ).first()
        input_cohort = next(
            (
                item for item in run.input_snapshot.get("active_cohorts", [])
                if str(item.get("id")) == str(getattr(cohort, "id", ""))
            ),
            None,
        )
        if not input_cohort or input_cohort.get("version") != cohort.version:
            cohort = None
    if not reason_codes and not cohort:
        reason_codes.append("COHORT_UNRESOLVED")

    if "UNSAFE_URL" in reason_codes:
        outcome = SeedAssessment.Outcome.BLOCK
    elif set(reason_codes) & REVIEW_POLICY_CODES or "COHORT_UNRESOLVED" in reason_codes:
        outcome = SeedAssessment.Outcome.REVIEW_REQUIRED
    elif reason_codes:
        outcome = SeedAssessment.Outcome.INPUT_REQUIRED
    else:
        outcome = SeedAssessment.Outcome.PASS
        cohort_snapshot = copy.deepcopy(input_cohort)
        cohort_snapshot["selection_reason"] = candidates[0].get("reason", "")

    subject = {
        "input_version": run.input_version,
        "input_snapshot": run.input_snapshot,
        "analysis_run_id": str(run.id),
        "analysis": analysis,
        "resolved_product": product,
        "cohort_snapshot": cohort_snapshot,
    }
    assessment, _ = SeedAssessment.objects.get_or_create(
        preparation=preparation,
        stage=SeedAssessment.Stage.PRODUCT,
        origin=SeedAssessment.Origin.AUTOMATIC,
        subject_hash=content_hash(subject),
        policy_version=POLICY_VERSION,
        decision_key="automatic",
        defaults={
            "outcome": outcome,
            "input_version": run.input_version,
            "analysis_run": run,
            "subject_snapshot": subject,
            "schema_version": 1,
            "reason_codes": list(dict.fromkeys(reason_codes)),
            "evidence": evidence,
            "requested_fields": list(dict.fromkeys(requested_fields)),
            "cohort": cohort,
            "cohort_snapshot": cohort_snapshot,
        },
    )
    return assessment


def assess_creative_revision(
    preparation, revision: CreativeRevision, *, asset_already_verified=False
):
    payload = revision.payload
    reason_codes = []
    destination = payload.get("destination", {})
    copy_payload = payload.get("copy", {})
    if (
        revision.input_version != preparation.project.input_version
        or (
            revision.status != CreativeRevision.Status.READY
            and not asset_already_verified
        )
        or destination.get("mode") != "direct_product"
        or destination.get("url") != preparation.project.source_url
        or copy_payload.get("cta") != "LEARN_MORE"
    ):
        reason_codes.append("DESTINATION_MISMATCH")
    if payload.get("risk_flags") or revision.validation.get("risk_flags"):
        reason_codes.append("UNSUPPORTED_CLAIM")
    if not asset_already_verified:
        try:
            if not revision.final_asset:
                raise SeedValidityError("ASSET_INVALID")
            verify_asset(revision.final_asset)
        except SeedValidityError:
            reason_codes.append("ASSET_INVALID")
    outcome = (
        SeedAssessment.Outcome.REVIEW_REQUIRED
        if "UNSUPPORTED_CLAIM" in reason_codes
        else SeedAssessment.Outcome.BLOCK
        if reason_codes
        else SeedAssessment.Outcome.PASS
    )
    subject = {
        "input_version": revision.input_version,
        "revision_id": str(revision.id),
        "revision_hash": revision.content_hash,
        "final_asset_sha256": revision.final_asset.sha256 if revision.final_asset else "",
        "policy_version": POLICY_VERSION,
    }
    assessment, _ = SeedAssessment.objects.get_or_create(
        preparation=preparation,
        stage=SeedAssessment.Stage.CREATIVE,
        origin=SeedAssessment.Origin.AUTOMATIC,
        subject_hash=content_hash(subject),
        policy_version=POLICY_VERSION,
        decision_key="automatic",
        defaults={
            "outcome": outcome,
            "input_version": revision.input_version,
            "revision": revision,
            "subject_snapshot": subject,
            "reason_codes": reason_codes,
            "evidence": [
                {
                    "revision_id": str(revision.id),
                    "asset_id": str(revision.final_asset_id) if revision.final_asset_id else None,
                }
            ],
        },
    )
    return assessment


def invalidate_assessments(preparation, reason):
    preparation.assessments.filter(invalidated_at__isnull=True).update(
        invalidated_at=timezone.now(), invalidation_reason=reason[:64]
    )


def create_exception_review(preparation, assessment):
    kind = (
        SeedReview.Kind.PRODUCT
        if assessment.stage == SeedAssessment.Stage.PRODUCT
        else SeedReview.Kind.CREATIVE
    )
    review, _ = SeedReview.objects.get_or_create(
        preparation=preparation,
        status=SeedReview.Status.PENDING,
        defaults={
            "kind": kind,
            "input_version": assessment.input_version,
            "analysis_run": assessment.analysis_run,
            "assessment": assessment,
            "subject_snapshot": assessment.subject_snapshot,
            "subject_hash": assessment.subject_hash,
            "reason_code": assessment.reason_codes[0] if assessment.reason_codes else "",
            "reason_codes": assessment.reason_codes,
            "requested_fields": assessment.requested_fields,
        },
    )
    if review.assessment_id != assessment.id:
        raise ValueError("다른 대상의 검토가 이미 진행 중입니다.")
    return review
