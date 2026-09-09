import uuid

from django.db import transaction
from django.utils import timezone

from accounts.models import AuditEvent, OwnershipClaim
from growth.models import Product


class OwnershipError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


@transaction.atomic
def request_claim(product_id, claimant):
    product = Product.objects.select_for_update().get(pk=product_id)
    if product.advertiser_id or not product.receipt_enabled:
        raise OwnershipError("CLAIM_UNAVAILABLE")
    existing = OwnershipClaim.objects.filter(
        product=product, status=OwnershipClaim.Status.PENDING
    ).first()
    if existing:
        if existing.claimant_id != claimant.id:
            raise OwnershipError("CLAIM_UNAVAILABLE")
        return existing
    return OwnershipClaim.objects.create(product=product, claimant=claimant)


@transaction.atomic
def approve_claim(claim_id, actor):
    claim = OwnershipClaim.objects.select_for_update().select_related("claimant").get(pk=claim_id)
    product = Product.objects.select_for_update().get(pk=claim.product_id)
    if claim.status != OwnershipClaim.Status.PENDING or product.advertiser_id:
        raise OwnershipError("CLAIM_UNAVAILABLE")
    product.advertiser = claim.claimant
    product.receipt_enabled = False
    product.receipt_disabled_at = timezone.now()
    product.receipt_token = uuid.uuid4()
    product.save(
        update_fields=["advertiser", "receipt_enabled", "receipt_disabled_at", "receipt_token", "updated_at"]
    )
    claim.status = OwnershipClaim.Status.APPROVED
    claim.decided_by = actor
    claim.decided_at = timezone.now()
    claim.save(update_fields=["status", "decided_by", "decided_at"])
    AuditEvent.objects.create(
        actor_user=actor,
        target=claim.id,
        action="ownership_claim_approved",
        result_code="approved",
    )
    return claim
