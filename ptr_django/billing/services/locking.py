from accounts.models import AdvertiserAccount
from seed_enrollment.models import Order
from seed_preparation.basis import SeedBasisError, get_preparation_basis
from seed_preparation.models import SeedCohort, SeedPreparation


def lock_order(order_id):
    """트랜잭션 안에서 광고주·준비·경쟁군·주문 순으로 잠근다."""
    identity = Order.objects.values("advertiser_id", "preparation_id").get(pk=order_id)
    AdvertiserAccount.objects.select_for_update().get(pk=identity["advertiser_id"])
    preparation = SeedPreparation.objects.select_for_update(of=("self",)).select_related(
        "current_product_review", "current_product_assessment"
    ).get(pk=identity["preparation_id"])
    try:
        basis = get_preparation_basis(preparation)
    except SeedBasisError:
        basis = None
    if basis and basis.cohort:
        SeedCohort.objects.select_for_update().get(pk=basis.cohort.id)
    return Order.objects.select_for_update(of=("self",)).select_related(
        "payment_attempt", "contract", "preparation__current_batch",
        "advertiser__owner_user__account_profile",
    ).get(pk=order_id)
