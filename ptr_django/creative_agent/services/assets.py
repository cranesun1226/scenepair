import hashlib
import io
import uuid
from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from PIL import Image, ImageOps, UnidentifiedImageError

from creative_agent.models import CreativeAsset, CreativeProject

from .storage import delete_bytes, save_bytes


class AssetError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_TOTAL_BYTES = 30 * 1024 * 1024
MAX_PIXELS = 25_000_000
MAX_SIDE = 8192
ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}


def sanitize_image(raw):
    if not raw or len(raw) > MAX_FILE_BYTES:
        raise AssetError("FILE_TOO_LARGE")
    try:
        with Image.open(io.BytesIO(raw)) as source:
            if source.format not in ALLOWED_FORMATS:
                raise AssetError("UNSUPPORTED_MEDIA_TYPE")
            source.load()
            if source.width * source.height > MAX_PIXELS or max(source.size) > MAX_SIDE:
                raise AssetError("ASSET_INVALID")
            image = ImageOps.exif_transpose(source).convert("RGBA")
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise AssetError("ASSET_INVALID") from exc
    output = io.BytesIO()
    image.save(output, format="PNG", optimize=True)
    data = output.getvalue()
    if len(data) > MAX_FILE_BYTES:
        raise AssetError("FILE_TOO_LARGE")
    return data, image.width, image.height


def store_asset(
    project,
    data,
    *,
    kind,
    run=None,
    usage=CreativeAsset.Usage.ANALYSIS_ONLY,
    rights_basis=CreativeAsset.RightsBasis.UNKNOWN,
    parent_asset=None,
    width=None,
    height=None,
    mime_type="image/png",
    expires_at=None,
    metadata=None,
):
    asset_id = uuid.uuid4()
    extension = ".zip" if mime_type == "application/zip" else ".png"
    storage_key = f"{project.advertiser_id}/{project.id}/{asset_id}{extension}"
    digest = hashlib.sha256(data).hexdigest()
    save_bytes(storage_key, data)
    try:
        return CreativeAsset.objects.create(
            id=asset_id,
            project=project,
            run=run,
            kind=kind,
            parent_asset=parent_asset,
            storage_key=storage_key,
            sha256=digest,
            mime_type=mime_type,
            byte_size=len(data),
            width=width,
            height=height,
            usage=usage,
            rights_basis=rights_basis,
            status=CreativeAsset.Status.READY,
            expires_at=expires_at,
            metadata=metadata or {},
        )
    except Exception:
        delete_bytes(storage_key)
        raise


def store_upload(project, uploaded, *, usage, rights_attested, rights_notice_version):
    raw = uploaded.read(MAX_FILE_BYTES + 1)
    data, width, height = sanitize_image(raw)
    digest = hashlib.sha256(data).hexdigest()
    with transaction.atomic():
        project = CreativeProject.objects.select_for_update().get(pk=project.pk)
        active_uploads = project.assets.filter(
            kind=CreativeAsset.Kind.UPLOAD,
            status__in=[CreativeAsset.Status.PENDING, CreativeAsset.Status.READY],
        )
        seed_preparation = getattr(project, "seed_preparation", None)
        max_uploads = 3 if seed_preparation else 5
        if seed_preparation and seed_preparation.status not in {"draft", "input_required", "product_changes_requested"}:
            raise AssetError("USE_SEED_WORKFLOW")
        existing = active_uploads.filter(sha256=digest).first()
        if existing:
            return existing, project
        original_total = sum(
            int(item.metadata.get("original_byte_size", item.byte_size))
            for item in active_uploads
        )
        if active_uploads.count() >= max_uploads or original_total + len(raw) > MAX_TOTAL_BYTES:
            raise AssetError("ASSET_QUOTA_EXCEEDED")
        if usage == CreativeAsset.Usage.CREATIVE_ALLOWED and (
            not rights_attested or not rights_notice_version
        ):
            raise AssetError("ASSET_RIGHTS_REQUIRED")
        asset = store_asset(
            project,
            data,
            kind=CreativeAsset.Kind.UPLOAD,
            usage=usage,
            rights_basis=CreativeAsset.RightsBasis.USER_UPLOAD,
            width=width,
            height=height,
            expires_at=timezone.now() + timedelta(days=90),
            metadata={
                "rights_notice_version": rights_notice_version,
                "original_byte_size": len(raw),
            },
        )
        project.input_version += 1
        project.lock_version += 1
        if rights_attested:
            project.rights_attested_at = timezone.now()
            project.rights_notice_version = rights_notice_version
        project.save(
            update_fields=[
                "input_version",
                "lock_version",
                "rights_attested_at",
                "rights_notice_version",
                "updated_at",
            ]
        )
        if seed_preparation:
            from seed_preparation.services import invalidate_product_state

            invalidate_product_state(seed_preparation)
            seed_preparation.status = "draft"
            seed_preparation.lock_version += 1
            seed_preparation.save()
    return asset, project


def remove_asset(asset):
    with transaction.atomic():
        project = CreativeProject.objects.select_for_update().get(pk=asset.project_id)
        asset = CreativeAsset.objects.select_for_update().get(pk=asset.pk)
        seed_preparation = getattr(project, "seed_preparation", None)
        if seed_preparation and seed_preparation.status not in {"draft", "input_required", "product_changes_requested"}:
            raise AssetError("USE_SEED_WORKFLOW")
        if asset.final_revisions.exists() or asset.background_revisions.exists() or asset.variants.exists():
            raise AssetError("ASSET_IN_USE")
        asset.status = CreativeAsset.Status.DELETED
        asset.save(update_fields=["status"])
        project.input_version += 1
        project.lock_version += 1
        project.rights_attested_at = None
        project.rights_notice_version = ""
        project.save(update_fields=[
            "input_version", "lock_version", "rights_attested_at",
            "rights_notice_version", "updated_at",
        ])
        project.runs.filter(status__in=["queued", "running", "retry"]).update(
            status="cancelled", completed_at=timezone.now(), error_code="INPUT_CHANGED"
        )
        if seed_preparation:
            from seed_preparation.services import invalidate_product_state

            invalidate_product_state(seed_preparation)
            seed_preparation.status = "draft"
            seed_preparation.lock_version += 1
            seed_preparation.save()
    delete_bytes(asset.storage_key)
