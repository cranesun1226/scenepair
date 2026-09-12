import copy
import hashlib

from django.db import transaction
from django.utils import timezone

from accounts.models import AdvertiserAccount
from creative_agent.models import (
    CreativeAsset,
    CreativeDraft,
    CreativeProject,
    CreativeRevision,
)
from creative_agent.services.common import content_hash
from creative_agent.services.storage import delete_bytes, read_bytes, save_bytes
from growth.models import Product

from .models import (
    SeedLegacyLink,
    SeedLegacyObjectMap,
    SeedPreparation,
)

MIGRATION_VERSION = 1
TERMINAL_ORDER_STATUSES = {"refunded", "cancelled", "expired", "payment_failed"}
ACTIVE_RUN_STATUSES = {"queued", "running", "retry"}


class SeedMigrationError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def source_hash(source):
    if isinstance(source, Product):
        payload = {
            "kind": "product",
            "id": str(source.id),
            "advertiser_id": str(source.advertiser_id),
            "name": source.name,
            "description": source.description,
            "url": source.url,
            "status": source.status,
            "updated_at": source.updated_at.isoformat(),
        }
    else:
        payload = {
            "kind": "project",
            "id": str(source.id),
            "advertiser_id": str(source.advertiser_id),
            "product_id": str(source.product_id) if source.product_id else None,
            "source_url": source.source_url,
            "manual_input": source.manual_input,
            "input_version": source.input_version,
            "status": source.status,
            "updated_at": source.updated_at.isoformat(),
        }
    return content_hash(payload)


def _link(advertiser, source, *, preparation=None, status="ready", error_code=""):
    kind = "product" if isinstance(source, Product) else "project"
    link, _ = SeedLegacyLink.objects.update_or_create(
        advertiser=advertiser,
        source_kind=kind,
        source_id=source.id,
        defaults={
            "preparation": preparation,
            "source_product": source if kind == "product" else None,
            "source_project": source if kind == "project" else None,
            "source_hash": source_hash(source),
            "migration_version": MIGRATION_VERSION,
            "status": status,
            "migrated_at": timezone.now() if status == "ready" else None,
            "error_code": error_code,
        },
    )
    return link


def _map(link, kind, source_id, target_id, digest):
    SeedLegacyObjectMap.objects.update_or_create(
        source_kind=kind,
        source_id=source_id,
        migration_version=MIGRATION_VERSION,
        defaults={
            "link": link,
            "target_id": target_id,
            "content_hash": digest,
        },
    )


def _copy_asset(source, target_project, link, copied_keys):
    existing = SeedLegacyObjectMap.objects.filter(
        source_kind="asset",
        source_id=source.id,
        migration_version=MIGRATION_VERSION,
    ).first()
    if existing:
        return CreativeAsset.objects.get(pk=existing.target_id)
    try:
        raw = read_bytes(source.storage_key)
    except (FileNotFoundError, OSError) as exc:
        raise SeedMigrationError("ASSET_MISSING") from exc
    digest = hashlib.sha256(raw).hexdigest()
    if not raw or digest != source.sha256 or len(raw) != source.byte_size:
        raise SeedMigrationError("ASSET_HASH_MISMATCH")
    key = f"seed-import/{target_project.advertiser_id}/{target_project.id}/{source.id}.bin"
    save_bytes(key, raw)
    copied_keys.append(key)
    target = CreativeAsset.objects.create(
        project=target_project,
        kind=source.kind,
        storage_key=key,
        sha256=digest,
        mime_type=source.mime_type,
        byte_size=len(raw),
        width=source.width,
        height=source.height,
        usage=source.usage,
        rights_basis=source.rights_basis,
        status=source.status,
        metadata={"legacy_source_id": str(source.id)},
        expires_at=source.expires_at,
    )
    _map(link, "asset", source.id, target.id, digest)
    return target


def _copy_current_revisions(source_project, preparation, link, copied_keys):
    copied = 0
    drafts = source_project.drafts.select_related(
        "current_revision__background_asset", "current_revision__final_asset"
    ).order_by("slot")[:3]
    for source_draft in drafts:
        source_revision = source_draft.current_revision
        if not source_revision:
            continue
        target_draft = CreativeDraft.objects.create(
            project=preparation.project,
            slot=source_draft.slot,
            concept_type=source_draft.concept_type,
        )
        _map(
            link,
            "draft",
            source_draft.id,
            target_draft.id,
            content_hash({"slot": source_draft.slot, "concept": source_draft.concept_type}),
        )
        background = (
            _copy_asset(source_revision.background_asset, preparation.project, link, copied_keys)
            if source_revision.background_asset_id else None
        )
        final_asset = (
            _copy_asset(source_revision.final_asset, preparation.project, link, copied_keys)
            if source_revision.final_asset_id else None
        )
        payload = copy.deepcopy(source_revision.payload)
        if payload.get("destination"):
            payload["destination"] = {
                "mode": "direct_product",
                "url": preparation.project.source_url,
            }
        revision_hash = content_hash(
            {
                "payload": payload,
                "input_version": preparation.project.input_version,
                "final_asset_sha256": final_asset.sha256 if final_asset else "",
                "legacy_source_id": str(source_revision.id),
            }
        )
        target_revision = CreativeRevision.objects.create(
            draft=target_draft,
            number=1,
            input_version=preparation.project.input_version,
            payload=payload,
            source_ids=[],
            claim_ids=[],
            background_asset=background,
            final_asset=final_asset,
            content_hash=revision_hash,
            validation={"qa": "pending", "legacy_source_id": str(source_revision.id)},
            status=(
                CreativeRevision.Status.READY
                if final_asset and final_asset.status == CreativeAsset.Status.READY
                else CreativeRevision.Status.STALE
            ),
            author_kind=source_revision.author_kind,
            created_by=source_revision.created_by,
        )
        target_draft.current_revision = target_revision
        target_draft.save(update_fields=["current_revision"])
        _map(link, "revision", source_revision.id, target_revision.id, revision_hash)
        copied += 1
    return copied


def _representative(projects):
    active = [item for item in projects if item.status == CreativeProject.Status.ACTIVE]
    candidates = active or projects
    return sorted(candidates, key=lambda item: (item.updated_at, str(item.id)), reverse=True)[0] if candidates else None


def _has_active_order(preparation):
    return bool(
        preparation
        and preparation.seed_orders.exclude(status__in=TERMINAL_ORDER_STATUSES).exists()
    )


def _create_shell(advertiser, source_product, representative):
    manual = copy.deepcopy(representative.manual_input) if representative else {}
    manual.setdefault("product_name", source_product.name if source_product else "")
    manual.setdefault("description", source_product.description if source_product else "")
    url = (
        representative.source_url
        if representative and representative.source_url
        else source_product.url if source_product else ""
    )
    product = Product.objects.create(
        advertiser=advertiser,
        receipt_enabled=False,
        url=url,
        name=manual.get("product_name", ""),
        description=manual.get("description", ""),
    )
    project = CreativeProject.objects.create(
        advertiser=advertiser,
        product=product,
        source_url=url,
        title=manual.get("product_name") or "이전 광고 작업",
        input_mode=(
            CreativeProject.InputMode.MIXED
            if url and manual
            else CreativeProject.InputMode.URL
            if url
            else CreativeProject.InputMode.MANUAL
        ),
        manual_input=manual,
        destination_config={"mode": "direct_product", "url": url} if url else {},
        rights_attested_at=(representative.rights_attested_at if representative else None),
        rights_notice_version=(representative.rights_notice_version if representative else ""),
        created_by=advertiser.owner_user,
    )
    return SeedPreparation.objects.create(
        advertiser=advertiser,
        product=product,
        source_product=source_product,
        project=project,
        workflow_version=SeedPreparation.WorkflowVersion.UNIFIED,
        origin=SeedPreparation.Origin.LEGACY_IMPORT,
        migration_state=SeedPreparation.MigrationState.COPYING,
        status=SeedPreparation.Status.DRAFT,
    )


def migrate_product(product, *, apply=False):
    advertiser = product.advertiser
    existing = advertiser.seed_preparations.filter(source_product=product).exclude(
        status=SeedPreparation.Status.ARCHIVED
    ).first()
    if not existing:
        existing = advertiser.seed_preparations.filter(product=product).exclude(
            status=SeedPreparation.Status.ARCHIVED
        ).first()
    projects = list(
        CreativeProject.objects.filter(advertiser=advertiser, product=product).order_by(
            "updated_at", "id"
        )
    )
    if _has_active_order(existing) or any(
        project.runs.filter(status__in=ACTIVE_RUN_STATUSES).exists() for project in projects
    ):
        if apply:
            _link(advertiser, product, preparation=existing, status="deferred")
            for project in projects:
                _link(advertiser, project, preparation=existing, status="deferred")
        return {"status": "deferred", "copies": 0}
    if not apply:
        return {"status": "ready", "copies": int(existing is None)}

    copied_keys = []
    try:
        with transaction.atomic():
            advertiser = AdvertiserAccount.objects.select_for_update().get(pk=advertiser.pk)
            product = Product.objects.select_for_update().get(pk=product.pk)
            representative = _representative(projects)
            preparation = existing or _create_shell(advertiser, product, representative)
            product_link = _link(advertiser, product, preparation=preparation, status="copying")
            project_links = [
                _link(advertiser, project, preparation=preparation, status="copying")
                for project in projects
            ]
            copied = 0
            if not existing and representative:
                representative_link = project_links[projects.index(representative)]
                copied = _copy_current_revisions(
                    representative, preparation, representative_link, copied_keys
                )
            preparation.status = (
                SeedPreparation.Status.CREATIVE_EDITING
                if copied
                else SeedPreparation.Status.INPUT_REQUIRED
            )
            preparation.migration_state = SeedPreparation.MigrationState.READY
            preparation.save(update_fields=["status", "migration_state", "updated_at"])
            product_link.status = SeedLegacyLink.Status.READY
            product_link.migrated_at = timezone.now()
            product_link.save(update_fields=["status", "migrated_at", "updated_at"])
            for link in project_links:
                link.status = SeedLegacyLink.Status.READY
                link.migrated_at = timezone.now()
                link.save(update_fields=["status", "migrated_at", "updated_at"])
            return {"status": "ready", "copies": copied, "preparation_id": preparation.id}
    except SeedMigrationError as exc:
        for key in copied_keys:
            delete_bytes(key)
        _link(advertiser, product, preparation=existing, status="failed", error_code=exc.code)
        return {"status": "failed", "copies": 0, "error_code": exc.code}


def migrate_project(project, *, apply=False):
    if project.product_id:
        return migrate_product(project.product, apply=apply)
    advertiser = project.advertiser
    existing_link = SeedLegacyLink.objects.filter(
        advertiser=advertiser, source_kind="project", source_id=project.id
    ).select_related("preparation").first()
    existing = existing_link.preparation if existing_link else None
    if project.runs.filter(status__in=ACTIVE_RUN_STATUSES).exists():
        if apply:
            _link(advertiser, project, preparation=existing, status="deferred")
        return {"status": "deferred", "copies": 0}
    if not apply:
        return {"status": "ready", "copies": int(existing is None)}
    copied_keys = []
    try:
        with transaction.atomic():
            advertiser = AdvertiserAccount.objects.select_for_update().get(pk=advertiser.pk)
            project = CreativeProject.objects.select_for_update().get(pk=project.pk)
            preparation = existing or _create_shell(advertiser, None, project)
            link = _link(advertiser, project, preparation=preparation, status="copying")
            copied = 0 if existing else _copy_current_revisions(
                project, preparation, link, copied_keys
            )
            preparation.status = (
                SeedPreparation.Status.CREATIVE_EDITING
                if copied
                else SeedPreparation.Status.INPUT_REQUIRED
            )
            preparation.migration_state = SeedPreparation.MigrationState.READY
            preparation.save(update_fields=["status", "migration_state", "updated_at"])
            link.status = SeedLegacyLink.Status.READY
            link.migrated_at = timezone.now()
            link.save(update_fields=["status", "migrated_at", "updated_at"])
            return {"status": "ready", "copies": copied, "preparation_id": preparation.id}
    except SeedMigrationError as exc:
        for key in copied_keys:
            delete_bytes(key)
        _link(advertiser, project, preparation=existing, status="failed", error_code=exc.code)
        return {"status": "failed", "copies": 0, "error_code": exc.code}


def migrate_seed_workflow(*, apply=False, batch_size=100, resume_after=None):
    summary = {
        "products": 0,
        "productless_projects": 0,
        "ready": 0,
        "deferred": 0,
        "failed": 0,
        "copies": 0,
    }
    products = Product.objects.filter(advertiser__isnull=False).select_related(
        "advertiser"
    ).order_by("id")
    if resume_after:
        products = products.filter(id__gt=resume_after)
    for product in products[:batch_size]:
        if product.seed_preparations.filter(source_product__isnull=True).exists():
            continue
        summary["products"] += 1
        result = migrate_product(product, apply=apply)
        summary[result["status"]] += 1
        summary["copies"] += result["copies"]
    remaining = max(0, batch_size - summary["products"])
    for project in CreativeProject.objects.filter(product__isnull=True).select_related(
        "advertiser"
    ).order_by("id")[:remaining]:
        summary["productless_projects"] += 1
        result = migrate_project(project, apply=apply)
        summary[result["status"]] += 1
        summary["copies"] += result["copies"]
    if apply:
        for advertiser in AdvertiserAccount.objects.all():
            active_count = advertiser.seed_preparations.exclude(
                status=SeedPreparation.Status.ARCHIVED
            ).count()
            limit = max(5, active_count)
            if advertiser.seed_creation_limit != limit:
                advertiser.seed_creation_limit = limit
                advertiser.save(update_fields=["seed_creation_limit"])
    return summary


def verify_seed_migration():
    summary = {"links": 0, "ready": 0, "failed": 0, "errors": {}}
    for link in SeedLegacyLink.objects.select_related(
        "preparation", "source_product", "source_project"
    ):
        summary["links"] += 1
        source = link.source_product or link.source_project
        code = ""
        if not source:
            code = "SOURCE_MISSING"
        elif link.source_hash != source_hash(source):
            code = "SOURCE_CHANGED"
        elif link.status == SeedLegacyLink.Status.READY and not link.preparation_id:
            code = "TARGET_MISSING"
        if not code:
            for mapping in link.object_maps.filter(source_kind="asset"):
                asset = CreativeAsset.objects.filter(
                    pk=mapping.target_id,
                    project__seed_preparation=link.preparation,
                ).first()
                if not asset:
                    code = "ASSET_TARGET_MISSING"
                    break
                try:
                    raw = read_bytes(asset.storage_key)
                except (FileNotFoundError, OSError):
                    code = "ASSET_MISSING"
                    break
                if hashlib.sha256(raw).hexdigest() != asset.sha256:
                    code = "ASSET_HASH_MISMATCH"
                    break
        if code:
            summary["failed"] += 1
            summary["errors"][code] = summary["errors"].get(code, 0) + 1
        else:
            summary["ready"] += 1
    return summary
