from accounts.models import AdvertiserAccount
from seed_enrollment.models import Order
from seed_preparation.models import SeedCohort, SeedPreparation


def lock_order(order_id):
    """트랜잭션 안에서 광고주·준비·경쟁군·주문 순으로 잠근다."""
    identity = Order.objects.values("advertiser_id", "preparation_id").get(pk=order_id)
    AdvertiserAccount.objects.select_for_update().get(pk=identity["advertiser_id"])
    preparation = SeedPreparation.objects.select_for_update(of=("self",)).select_related(
        "current_product_review"
    ).get(pk=identity["preparation_id"])
    if preparation.current_product_review_id and preparation.current_product_review.cohort_id:
        SeedCohort.objects.select_for_update().get(pk=preparation.current_product_review.cohort_id)
    return Order.objects.select_for_update(of=("self",)).select_related(
        "payment_attempt", "contract", "preparation__current_batch",
        "advertiser__owner_user__account_profile",
    ).get(pk=order_id)
