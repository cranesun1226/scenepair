import copy
import hashlib
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from billing.models import PaymentAttempt
from creative_agent.services.common import content_hash
from creative_agent.services.storage import delete_bytes, read_bytes, save_bytes
from seed_preparation.basis import SeedBasisError, get_preparation_basis
from seed_preparation.models import SeedCohort, SeedPreparation
from seed_preparation.validity import SeedValidityError, validate_prepared

from ..models import ContractAsset, EnrollmentContract, EnrollmentQuote, Order

NOTICE_VERSION = "seed-enrollment-test-2026-09.v1"
NOTICE_BODY = "테스트 결제, 소재당 10000원, 주문 전체 취소, 최대 7일 대기, 자동 집행 없음, 향후 경쟁군 공개 가능"
NOTICE_HASH = hashlib.sha256(NOTICE_BODY.encode()).hexdigest()
UNIT_AMOUNT = 10_000


class EnrollmentError(Exception):
    def __init__(self, code, details=None):
        super().__init__(code)
        self.code = code
        self.details = details or {}


def _assert_enabled(advertiser):
    if settings.BILLING_MODE != "test" or not advertiser.seed_billing_enabled:
        raise EnrollmentError("BILLING_DISABLED")


def create_quote(advertiser, preparation_id, batch_id):
    _assert_enabled(advertiser)
    with transaction.atomic():
        advertiser = type(advertiser).objects.select_for_update().get(pk=advertiser.pk)
        _assert_enabled(advertiser)
        try:
            preparation = (
                SeedPreparation.objects.select_for_update(of=("self",))
                .select_related("project", "current_batch")
                .get(pk=preparation_id, advertiser=advertiser)
            )
        except SeedPreparation.DoesNotExist as exc:
            raise EnrollmentError("NOT_FOUND") from exc
        try:
            current, verified = validate_prepared(preparation)
        except SeedValidityError as exc:
            raise EnrollmentError(exc.code, exc.details) from exc
        if str(current.current_batch_id) != str(batch_id):
            raise EnrollmentError("QUOTE_STALE")
        batch = current.current_batch
        try:
            basis = get_preparation_basis(current)
        except SeedBasisError as exc:
            raise EnrollmentError(exc.code, exc.details) from exc
        item_count = len(verified)
        snapshot = {
            "schema_version": basis.schema_version,
            "workflow_version": basis.workflow_version,
            "mode": "test",
            "execution_authorized": False,
            "advertiser_id": str(advertiser.id),
            "preparation_id": str(current.id),
            "preparation_lock_version": current.lock_version,
            "input_version": current.project.input_version,
            "batch_id": str(batch.id),
            "batch_hash": batch.snapshot_hash,
            "product_review_id": (
                str(basis.product_basis.id) if basis.schema_version == 1 else None
            ),
            "product_assessment_id": (
                str(basis.product_basis.id) if basis.schema_version == 2 else None
            ),
            "product_assessment_hash": (
                basis.product_basis.subject_hash if basis.schema_version == 2 else None
            ),
            "creative_review_id": (
                str(batch.reviews.get(kind="creative").id)
                if basis.schema_version == 1
                else str(batch.reviews.filter(kind="creative", status="approved").first().id)
                if batch.reviews.filter(kind="creative", status="approved").exists()
                else None
            ),
            "readiness_hash": batch.readiness_hash if basis.schema_version == 2 else None,
            "product": copy.deepcopy(batch.snapshot["product"]),
            "cohort": copy.deepcopy(batch.snapshot["cohort"]),
            "stage": "seed",
            "currency": "KRW",
            "unit_amount": UNIT_AMOUNT,
            "item_count": item_count,
            "total_amount": UNIT_AMOUNT * item_count,
            "service_fee": 0,
            "waiting_limit_seconds": 604_800,
            "cancellation_scope": "whole_order",
            "notice_version": NOTICE_VERSION,
            "items": [
                {
                    "slot": item.slot,
                    "revision_id": snapshot["revision_id"],
                    "revision_hash": snapshot["revision_hash"],
                    "asset_sha256": snapshot["asset_sha256"],
                    "asset_id": snapshot["asset_id"],
                    "assessment_id": (
                        str(item.assessment_id) if basis.schema_version == 2 else None
                    ),
                    "assessment_hash": (
                        item.assessment.subject_hash
                        if basis.schema_version == 2 and item.assessment_id
                        else None
                    ),
                    "amount": UNIT_AMOUNT,
                    "payload": copy.deepcopy(snapshot["payload"]),
                }
                for item, snapshot, _asset in verified
            ],
        }
        quote_hash = content_hash(snapshot)
        now = timezone.now()
        existing = EnrollmentQuote.objects.filter(
            advertiser=advertiser,
            preparation=current,
            batch=batch,
            hash=quote_hash,
            consumed_at__isnull=True,
            expires_at__gt=now,
        ).first()
        if existing:
            return existing, False
        quote = EnrollmentQuote.objects.create(
            advertiser=advertiser,
            preparation=current,
            batch=batch,
            preparation_version=current.lock_version,
            snapshot=snapshot,
            hash=quote_hash,
            expires_at=now + timedelta(minutes=10),
        )
        return quote, True


def create_order(advertiser, user, data):
    _assert_enabled(advertiser)
    copied_keys = []
    try:
        with transaction.atomic():
            advertiser = type(advertiser).objects.select_for_update().get(pk=advertiser.pk)
            _assert_enabled(advertiser)
            try:
                quote = EnrollmentQuote.objects.select_for_update().select_related(
                    "preparation", "batch"
                ).get(pk=data["quote_id"], advertiser=advertiser)
            except EnrollmentQuote.DoesNotExist as exc:
                raise EnrollmentError("NOT_FOUND") from exc
            if hasattr(quote, "contract"):
                contract = quote.contract
                if (
                    quote.hash != data["quote_hash"]
                    or quote.preparation_version != data["preparation_version"]
                    or contract.notice_version != data["notice_version"]
                    or contract.snapshot.get("confirmations") != data["confirmations"]
                ):
                    raise EnrollmentError("IDEMPOTENCY_CONFLICT")
                return quote.contract.order, False
            now = timezone.now()
            if quote.consumed_at or quote.expires_at <= now:
                raise EnrollmentError("QUOTE_EXPIRED")
            if quote.hash != data["quote_hash"] or quote.hash != content_hash(quote.snapshot):
                raise EnrollmentError("QUOTE_STALE")
            if quote.preparation_version != data["preparation_version"]:
                raise EnrollmentError("VERSION_CONFLICT")
            if data["notice_version"] != NOTICE_VERSION or not all(data["confirmations"].values()):
                raise EnrollmentError("NOTICE_STALE")
            preparation = SeedPreparation.objects.select_for_update().get(pk=quote.preparation_id)
            try:
                current, verified = validate_prepared(preparation)
            except SeedValidityError as exc:
                raise EnrollmentError(exc.code, exc.details) from exc
            if current.lock_version != quote.preparation_version or current.current_batch_id != quote.batch_id:
                raise EnrollmentError("QUOTE_STALE")
            try:
                basis = get_preparation_basis(current)
            except SeedBasisError as exc:
                raise EnrollmentError(exc.code, exc.details) from exc
            SeedCohort.objects.select_for_update().get(pk=basis.cohort.pk)
            unresolved_orders = Order.objects.exclude(status__in=["refunded", "cancelled", "expired", "payment_failed"])
            if unresolved_orders.filter(preparation=current).exists():
                raise EnrollmentError("ACTIVE_ENROLLMENT")
            if unresolved_orders.filter(advertiser=advertiser, intake_lock_active=False).exists():
                raise EnrollmentError("ACTIVE_ENROLLMENT")
            unresolved = unresolved_orders.filter(advertiser=advertiser).count()
            if unresolved >= 5:
                raise EnrollmentError("LIMIT_REACHED")
            contract_snapshot = copy.deepcopy(quote.snapshot)
            contract_snapshot["confirmations"] = copy.deepcopy(data["confirmations"])
            contract_snapshot["notice_hash"] = NOTICE_HASH
            contract = EnrollmentContract.objects.create(
                advertiser=advertiser,
                preparation=current,
                batch=quote.batch,
                quote=quote,
                snapshot=contract_snapshot,
                hash=content_hash(contract_snapshot),
                accepted_by=user,
                notice_version=NOTICE_VERSION,
                notice_hash=NOTICE_HASH,
                execution_authorized=False,
            )
            for item, snapshot, verified_asset in verified:
                key = f"contracts/{advertiser.id}/{contract.id}/{item.slot}.png"
                save_bytes(key, verified_asset.raw)
                copied_keys.append(key)
                ContractAsset.objects.create(
                    contract=contract,
                    slot=item.slot,
                    source_asset=item.approval.revision.final_asset,
                    private_storage_key=key,
                    sha256=verified_asset.sha256,
                    mime_type=verified_asset.mime_type,
                    byte_size=len(verified_asset.raw),
                    width=verified_asset.width,
                    height=verified_asset.height,
                )
            order = Order.objects.create(
                advertiser=advertiser,
                preparation=current,
                contract=contract,
                total_amount=contract_snapshot["total_amount"],
                expires_at=now + timedelta(minutes=30),
            )
            PaymentAttempt.objects.create(
                order=order,
                provider=settings.BILLING_PROVIDER,
                provider_order_id=f"seed_test_{order.id.hex}",
            )
            quote.consumed_at = now
            quote.save(update_fields=["consumed_at", "updated_at"])
            return order, True
    except Exception:
        for key in copied_keys:
            delete_bytes(key)
        raise


def verify_contract_assets(contract):
    if contract.hash != content_hash(contract.snapshot):
        raise EnrollmentError("ASSET_INVALID")
    items = {int(item["slot"]): item for item in contract.snapshot.get("items", [])}
    assets = list(contract.assets.all())
    if not 1 <= len(items) <= 3 or len(assets) != len(items) or contract.execution_authorized:
        raise EnrollmentError("ASSET_INVALID")
    for asset in assets:
        try:
            raw = read_bytes(asset.private_storage_key)
        except (FileNotFoundError, OSError) as exc:
            raise EnrollmentError("ASSET_INVALID", {"slot": asset.slot}) from exc
        if hashlib.sha256(raw).hexdigest() != asset.sha256 or asset.sha256 != items[asset.slot]["asset_sha256"] or len(raw) != asset.byte_size:
            raise EnrollmentError("ASSET_INVALID", {"slot": asset.slot})
    return assets
