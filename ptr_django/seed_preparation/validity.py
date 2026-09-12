import hashlib
import io
from dataclasses import dataclass

from django.db.models import Q
from PIL import Image, UnidentifiedImageError

from creative_agent.models import CreativeAsset
from creative_agent.services.common import content_hash
from creative_agent.services.storage import read_bytes

from .basis import SeedBasisError, get_preparation_basis
from .models import SeedAssessment, SeedCohort, SeedPreparation, SeedReview


class SeedValidityError(Exception):
    def __init__(self, code, details=None):
        super().__init__(code)
        self.code = code
        self.details = details or {}


@dataclass(frozen=True)
class VerifiedAsset:
    raw: bytes
    sha256: str
    width: int
    height: int
    mime_type: str


def verify_asset(asset: CreativeAsset, *, expected_sha256=None) -> VerifiedAsset:
    if (
        asset.status != CreativeAsset.Status.READY
        or asset.usage != CreativeAsset.Usage.CREATIVE_ALLOWED
        or asset.rights_basis == CreativeAsset.RightsBasis.UNKNOWN
        or asset.mime_type != "image/png"
    ):
        raise SeedValidityError("ASSET_INVALID", {"asset_id": str(asset.id)})
    try:
        raw = read_bytes(asset.storage_key)
        digest = hashlib.sha256(raw).hexdigest()
        with Image.open(io.BytesIO(raw)) as image:
            image.load()
            width, height = image.size
            image_format = image.format
    except (FileNotFoundError, OSError, UnidentifiedImageError) as exc:
        raise SeedValidityError("ASSET_INVALID", {"asset_id": str(asset.id)}) from exc
    expected = expected_sha256 or asset.sha256
    if (
        not raw
        or digest != asset.sha256
        or digest != expected
        or len(raw) != asset.byte_size
        or (width, height) != (asset.width, asset.height)
        or (width, height) != (1440, 1800)
        or image_format != "PNG"
    ):
        raise SeedValidityError("ASSET_INVALID", {"asset_id": str(asset.id)})
    return VerifiedAsset(raw, digest, width, height, asset.mime_type)


def validate_prepared(preparation: SeedPreparation, *, verify_files=True):
    preparation = (
        SeedPreparation.objects.select_related(
            "project",
            "advertiser__owner_user__account_profile",
            "current_batch__product_review__cohort",
            "current_batch__product_assessment__cohort",
            "current_product_review__cohort",
            "current_product_assessment__cohort",
        )
        .prefetch_related(
            "current_batch__items__approval__revision__draft",
            "current_batch__items__approval__revision__final_asset",
            "current_batch__items__assessment",
        )
        .get(pk=preparation.pk)
    )
    batch = preparation.current_batch
    if (
        preparation.status != SeedPreparation.Status.PREPARED
        or not batch
        or batch.revoked_at
        or batch.input_version != preparation.project.input_version
        or batch.snapshot_hash != content_hash(batch.snapshot)
        or preparation.advertiser.owner_user.account_profile.status != "ACTIVE"
    ):
        raise SeedValidityError("PREPARATION_NOT_READY")
    try:
        basis = get_preparation_basis(preparation)
    except SeedBasisError as exc:
        raise SeedValidityError(exc.code, exc.details) from exc
    cohort = basis.cohort
    cohort_version = basis.cohort_snapshot.get("version")
    if (
        not cohort
        or cohort.status != SeedCohort.Status.ACTIVE
        or cohort.version != cohort_version
        or batch.snapshot.get("cohort", {}).get("version") != cohort.version
    ):
        raise SeedValidityError("COHORT_VERSION_CHANGED")
    if basis.schema_version == 1:
        final_review = batch.reviews.filter(kind=SeedReview.Kind.CREATIVE).first()
        if (
            not final_review
            or final_review.status != SeedReview.Status.APPROVED
            or final_review.subject_hash != batch.snapshot_hash
        ):
            raise SeedValidityError("PREPARATION_NOT_READY")
    elif (
        not batch.notice_version
        or not batch.notice_hash
        or not batch.confirmations
        or not all(batch.confirmations.values())
        or batch.readiness_hash != content_hash(batch.readiness_snapshot)
        or batch.snapshot.get("product_assessment_id") != str(basis.product_basis.id)
    ):
        raise SeedValidityError("PREPARATION_NOT_READY")
    snapshot_items = {int(item["slot"]): item for item in batch.snapshot.get("items", [])}
    batch_items = list(batch.items.all())
    if not 1 <= len(batch_items) <= 3 or len(snapshot_items) != len(batch_items):
        raise SeedValidityError("PREPARATION_NOT_READY")
    verified = []
    for item in batch_items:
        revision = item.approval.revision
        snapshot = snapshot_items.get(item.slot)
        asset = revision.final_asset
        if (
            not snapshot
            or not asset
            or str(revision.id) != snapshot.get("revision_id")
            or revision.content_hash != snapshot.get("revision_hash")
            or str(asset.id) != snapshot.get("asset_id")
            or revision.input_version != preparation.project.input_version
            or revision.draft.current_revision_id != revision.id
            or item.approval.scope != "seed_preparation"
            or item.approval.revoked_at
            or item.approval.snapshot_hash != content_hash(item.approval.snapshot)
        ):
            raise SeedValidityError("ASSET_INVALID", {"slot": item.slot})
        if basis.schema_version == 2:
            assessment = item.assessment
            if (
                not assessment
                or assessment.invalidated_at
                or assessment.stage != SeedAssessment.Stage.CREATIVE
                or assessment.outcome != SeedAssessment.Outcome.PASS
                or assessment.revision_id != revision.id
                or assessment.input_version != preparation.project.input_version
                or assessment.subject_hash != content_hash(assessment.subject_snapshot)
                or assessment.subject_snapshot.get("revision_hash") != revision.content_hash
            ):
                raise SeedValidityError("PREPARATION_NOT_READY", {"slot": item.slot})
        verified_asset = verify_asset(asset, expected_sha256=snapshot.get("asset_sha256")) if verify_files else None
        verified.append((item, snapshot, verified_asset))
    return preparation, verified


def cohort_supply(cohort):
    products, creatives = 0, 0
    for preparation in SeedPreparation.objects.filter(status="prepared").filter(
        Q(current_product_review__cohort=cohort)
        | Q(current_product_assessment__cohort=cohort)
    ):
        try:
            _current, verified = validate_prepared(preparation, verify_files=False)
        except SeedValidityError:
            continue
        products += 1
        creatives += len(verified)
    return products, creatives
