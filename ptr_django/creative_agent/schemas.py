from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, WithJsonSchema, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, populate_by_name=True)


class IdentityV1(StrictModel):
    brand_name: str | None
    product_name: str | None
    product_type: Literal["physical", "service", "digital", "unknown"]
    description: str | None
    source_ids: list[str] = Field(max_length=5)


class ClaimDetailsV1(StrictModel):
    amount: str | None
    currency: str | None
    billing_period: str | None
    tax_note: str | None
    conditions: str | None


class ClaimV1(StrictModel):
    id: str = Field(pattern=r"^c[0-9]{3}$")
    kind: Literal["feature", "usp", "price", "promotion", "cta", "review", "brand", "message", "visual"]
    value: str = Field(max_length=500)
    source_ids: list[str] = Field(min_length=1, max_length=5)
    evidence_text: str = Field(max_length=600)
    verification: Literal["observed", "user_supplied", "inferred", "conflicted"]
    confidence: float = Field(ge=0, le=1)
    valid_until: str | None
    limitations: list[str]
    details: ClaimDetailsV1 | None


class BrandV1(StrictModel):
    tone: list[str]
    colors: list[str]
    logo_asset_id: str | None


class AudienceHypothesisV1(StrictModel):
    description: str = Field(max_length=1000)
    basis_claim_ids: list[str]


class MissingFieldV1(StrictModel):
    field: str
    reason: str
    required: bool
    question: str


class WarningV1(StrictModel):
    code: str
    message: str
    claim_ids: list[str]


class SufficiencyV1(StrictModel):
    identity: bool
    offering: bool
    benefit: bool
    ready: bool


class AnalysisV1(StrictModel):
    schema_version: Literal[1]
    identity: IdentityV1
    claims: list[ClaimV1] = Field(max_length=40)
    brand: BrandV1
    audience_hypotheses: list[AudienceHypothesisV1]
    candidate_asset_ids: list[str]
    missing_fields: list[MissingFieldV1] = Field(max_length=10)
    warnings: list[WarningV1] = Field(max_length=20)
    sufficiency: SufficiencyV1

    @model_validator(mode="after")
    def validate_ready(self):
        if self.sufficiency.ready and (
            not self.identity.product_name
            or not self.identity.description
            or not any(claim.verification != "inferred" for claim in self.claims)
        ):
            raise ValueError("충분성 판정과 필수 제품 근거가 일치하지 않습니다.")
        claim_ids = {claim.id for claim in self.claims}
        for audience in self.audience_hypotheses:
            if not set(audience.basis_claim_ids) <= claim_ids:
                raise ValueError("존재하지 않는 claim ID가 포함되어 있습니다.")
        return self


class CompetitiveProfileV2(StrictModel):
    target_customer: str = Field(max_length=500)
    problem: str = Field(max_length=500)
    purchase_context: str = Field(max_length=500)
    conversion_difficulty: Literal["low", "medium", "high", "unknown"]


class CohortCandidateV2(StrictModel):
    cohort_id: str
    reason: str = Field(max_length=500)
    confidence: float = Field(ge=0, le=1)


class PolicyFlagV2(StrictModel):
    code: str = Field(max_length=64)
    severity: Literal["warning", "block"]
    reason: str = Field(max_length=500)
    source_ids: list[str]


class AnalysisV2(StrictModel):
    schema_version: Literal[2]
    identity: IdentityV1
    provider_name: str | None = Field(max_length=120)
    claims: list[ClaimV1] = Field(max_length=40)
    brand: BrandV1
    audience_hypotheses: list[AudienceHypothesisV1]
    candidate_asset_ids: list[str]
    missing_fields: list[MissingFieldV1] = Field(max_length=10)
    warnings: list[WarningV1] = Field(max_length=20)
    sufficiency: SufficiencyV1
    competitive_profile: CompetitiveProfileV2
    cohort_candidates: list[CohortCandidateV2] = Field(max_length=3)
    policy_flags: list[PolicyFlagV2] = Field(max_length=10)

    @model_validator(mode="after")
    def validate_references(self):
        claim_ids = {claim.id for claim in self.claims}
        for audience in self.audience_hypotheses:
            if not set(audience.basis_claim_ids) <= claim_ids:
                raise ValueError("존재하지 않는 claim ID가 포함되어 있습니다.")
        if len({item.cohort_id for item in self.cohort_candidates}) != len(self.cohort_candidates):
            raise ValueError("경쟁군 후보가 중복되었습니다.")
        return self


class ComparisonEvidenceV3(StrictModel):
    cohort_id: str
    matched_fields: list[str] = Field(max_length=10)
    mismatched_fields: list[str] = Field(max_length=10)
    source_ids: list[str] = Field(max_length=10)


class AnalysisV3(StrictModel):
    schema_version: Literal[3]
    identity: IdentityV1
    provider_name: str | None = Field(max_length=120)
    provider_name_source_ids: list[str] = Field(max_length=5)
    claims: list[ClaimV1] = Field(max_length=40)
    brand: BrandV1
    audience_hypotheses: list[AudienceHypothesisV1]
    candidate_asset_ids: list[str]
    missing_fields: list[MissingFieldV1] = Field(max_length=10)
    warnings: list[WarningV1] = Field(max_length=20)
    sufficiency: SufficiencyV1
    competitive_profile: CompetitiveProfileV2
    cohort_candidates: list[CohortCandidateV2] = Field(max_length=3)
    comparison_evidence: list[ComparisonEvidenceV3] = Field(max_length=3)
    policy_flags: list[PolicyFlagV2] = Field(max_length=10)
    support_evidence: list[str] = Field(max_length=10)

    @model_validator(mode="after")
    def validate_references(self):
        claim_ids = {claim.id for claim in self.claims}
        for audience in self.audience_hypotheses:
            if not set(audience.basis_claim_ids) <= claim_ids:
                raise ValueError("존재하지 않는 claim ID가 포함되어 있습니다.")
        candidate_ids = [item.cohort_id for item in self.cohort_candidates]
        if len(set(candidate_ids)) != len(candidate_ids):
            raise ValueError("경쟁군 후보가 중복되었습니다.")
        if not {item.cohort_id for item in self.comparison_evidence} <= set(candidate_ids):
            raise ValueError("경쟁군 비교 근거가 후보를 벗어났습니다.")
        return self


class CopyV1(StrictModel):
    primary_text: str = Field(max_length=500)
    headline: str = Field(max_length=60)
    description: str = Field(max_length=100)
    cta: Literal["LEARN_MORE", "SHOP_NOW", "SIGN_UP", "CONTACT_US"]


class ImageCopyV1(StrictModel):
    headline: str = Field(max_length=30)
    supporting: str = Field(max_length=60)
    badge: str | None = Field(max_length=12)
    cta_label: str = Field(max_length=12)


class StrategyV1(StrictModel):
    audience: str = Field(max_length=1000)
    hook: str = Field(max_length=1000)
    benefit: str = Field(max_length=1000)
    intent: str = Field(max_length=1000)
    claim_ids: list[str]


class FocalPointV1(StrictModel):
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)


class VisualV1(StrictModel):
    template: Literal["product_focus_v1", "service_panel_v1", "offer_card_v1"]
    hero_asset_id: str | None
    logo_asset_id: str | None
    palette: list[str] = Field(min_length=2, max_length=5)
    focal_point: FocalPointV1
    background_prompt: str = Field(max_length=4000)
    negative_constraints: list[str]


class DestinationV1(StrictModel):
    mode: Literal["direct_product", "porturun_find"]
    # API의 스키마에는 지원되는 문자열 제약만 보내고 내부 URL 검증은 유지한다.
    url: Annotated[HttpUrl, WithJsonSchema({"type": "string", "minLength": 1, "maxLength": 2083})] | None


class ClaimBindingV1(StrictModel):
    field: str
    claim_ids: list[str]


class CreativePayloadV1(StrictModel):
    schema_version: Literal[1]
    concept_type: Literal["feature", "offer", "problem_solution", "benefit", "brand", "social_proof"]
    concept_title: str = Field(max_length=120)
    key_message: str = Field(max_length=500)
    copy_data: CopyV1 = Field(alias="copy", serialization_alias="copy")
    image_copy: ImageCopyV1
    strategy: StrategyV1
    visual: VisualV1
    destination: DestinationV1
    claim_bindings: list[ClaimBindingV1]
    review_items: list[str]

    @model_validator(mode="after")
    def validate_destination_cta(self):
        if self.destination.mode == "porturun_find" and self.copy_data.cta != "LEARN_MORE":
            raise ValueError("포투런 실험 목적지는 LEARN_MORE CTA만 지원합니다.")
        return self


class CreativePlanV1(StrictModel):
    creatives: list[CreativePayloadV1] = Field(min_length=1, max_length=3)
