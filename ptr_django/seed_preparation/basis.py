from dataclasses import dataclass

from creative_agent.services.common import content_hash

from .models import SeedAssessment, SeedPreparation, SeedReview


class SeedBasisError(Exception):
    def __init__(self, code, details=None):
        super().__init__(code)
        self.code = code
        self.details = details or {}


@dataclass(frozen=True)
class SeedPreparationBasis:
    schema_version: int
    workflow_version: int
    product_basis: SeedReview | SeedAssessment
    cohort: object
    cohort_snapshot: dict
    batch: object

    @property
    def product_snapshot(self):
        return self.product_basis.subject_snapshot


def get_preparation_basis(preparation: SeedPreparation) -> SeedPreparationBasis:
    preparation = (
        SeedPreparation.objects.select_related(
            "project",
            "current_batch__product_review__cohort",
            "current_batch__product_assessment__cohort",
            "current_product_review__cohort",
            "current_product_assessment__cohort",
        )
        .get(pk=preparation.pk)
    )
    batch = preparation.current_batch
    if not batch or batch.revoked_at:
        raise SeedBasisError("PREPARATION_NOT_READY")

    if preparation.workflow_version == SeedPreparation.WorkflowVersion.LEGACY:
        review = preparation.current_product_review
        if (
            batch.schema_version != 1
            or not review
            or review.status != SeedReview.Status.APPROVED
            or batch.product_review_id != review.id
        ):
            raise SeedBasisError("PREPARATION_NOT_READY")
        return SeedPreparationBasis(
            schema_version=1,
            workflow_version=1,
            product_basis=review,
            cohort=review.cohort,
            cohort_snapshot=review.cohort_snapshot,
            batch=batch,
        )

    assessment = preparation.current_product_assessment
    if (
        batch.schema_version != 2
        or not assessment
        or assessment.invalidated_at
        or assessment.stage != SeedAssessment.Stage.PRODUCT
        or assessment.outcome != SeedAssessment.Outcome.PASS
        or assessment.input_version != preparation.project.input_version
        or assessment.subject_hash != content_hash(assessment.subject_snapshot)
        or batch.product_assessment_id != assessment.id
    ):
        raise SeedBasisError("PREPARATION_NOT_READY")
    return SeedPreparationBasis(
        schema_version=2,
        workflow_version=2,
        product_basis=assessment,
        cohort=assessment.cohort,
        cohort_snapshot=assessment.cohort_snapshot,
        batch=batch,
    )
