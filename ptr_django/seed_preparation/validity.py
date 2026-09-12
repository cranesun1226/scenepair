import hashlib
import io
from dataclasses import dataclass

from PIL import Image, UnidentifiedImageError

from creative_agent.models import CreativeAsset
from creative_agent.services.common import content_hash
from creative_agent.services.storage import read_bytes

from .models import SeedCohort, SeedPreparation, SeedReview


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
            "current_batch__product_review__cohort",
            "current_product_review__cohort",
        )
        .prefetch_related("current_batch__items__approval__revision__final_asset")
        .get(pk=preparation.pk)
    )
    batch = preparation.current_batch
    product_review = preparation.current_product_review
    if (
        preparation.status != SeedPreparation.Status.PREPARED
        or not batch
        or batch.revoked_at
        or batch.input_version != preparation.project.input_version
        or batch.snapshot_hash != content_hash(batch.snapshot)
        or not product_review
        or product_review.status != SeedReview.Status.APPROVED
        or batch.product_review_id != product_review.id
    ):
        raise SeedValidityError("PREPARATION_NOT_READY")
    cohort = product_review.cohort
    cohort_version = product_review.cohort_snapshot.get("version")
    if (
        not cohort
        or cohort.status != SeedCohort.Status.ACTIVE
        or cohort.version != cohort_version
        or batch.snapshot.get("cohort", {}).get("version") != cohort.version
    ):
        raise SeedValidityError("COHORT_VERSION_CHANGED")
    final_review = batch.reviews.filter(kind=SeedReview.Kind.CREATIVE).first()
    if (
        not final_review
        or final_review.status != SeedReview.Status.APPROVED
        or final_review.subject_hash != batch.snapshot_hash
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
        ):
            raise SeedValidityError("ASSET_INVALID", {"slot": item.slot})
        verified_asset = verify_asset(asset, expected_sha256=snapshot.get("asset_sha256")) if verify_files else None
        verified.append((item, snapshot, verified_asset))
    return preparation, verified


def cohort_supply(cohort):
    products, creatives = 0, 0
    for preparation in SeedPreparation.objects.filter(status="prepared", current_product_review__cohort=cohort):
        try:
            _current, verified = validate_prepared(preparation, verify_files=False)
        except SeedValidityError:
            continue
        products += 1
        creatives += len(verified)
    return products, creatives
